#!/usr/bin/env python3
"""SPT Stash — the Forge's exact answer to "which mods / releases work with this SPT version" (public JSON API).

Nothing here raises: every function returns None when the Forge could not be asked or answered something unreadable,
and callers then fall back to the offline badge rule (spt_stash.version.spt_compatible). Only the SPT version and mod
ids ever go into a URL. Call these from a worker thread (they block on the network); `stop` is the usual callable that
turns true when the thread is asked to finish.
"""

import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse

from .. import paths
from ..version import spt_versions_matching, version_key
from .http import urlopen_retry

API = "https://sp-mod.com/api/v0"
IDS_TTL = 6 * 3600  # the compatible-mods set changes a few times a day at most
RELEASES_TTL = 2 * 3600  # the Forge sends the same answer for up to this long
STALE_TTL = 24 * 3600  # an expired answer is still shown while it refreshes, but not for longer than this
BATCH = 100  # installed mods per update request (63 went through in one)
MAX_PAGES = 100  # runaway guard; the Forge caps a page at 50 mods (981 for 4.1.6 is 20 pages)

_mem = {}  # ("ids", "4.1.6") / ("rel", 2530, "4.1.6") -> (time stored, value)
_ids_locks = {}  # one per SPT version: concurrent callers wait for the first fetch instead of repeating it
_ids_locks_guard = threading.Lock()


def forge_version(installed):
    """'SPT 4.1.6' -> '4.1.6' (the form the Forge filter takes); None when there is no full version to ask about."""
    m = re.search(r"(?<![0-9.])[0-9]+\.[0-9]+\.[0-9]+(?![0-9.])", str(installed or ""))
    return m.group(0) if m else None


def mod_id_from_link(link):
    """https://sp-mod.com/mod/2530/vertical-hideout (or its /mod/download/ form) -> 2530; None when it has no id."""
    m = re.search(r"/mod/(?:download/)?(\d+)(?:/|$)", str(link or ""))
    return int(m.group(1)) if m else None


def _fresh(key, ttl):
    hit = _mem.get(key)
    return hit[1] if hit and 0 <= time.time() - hit[0] < ttl else None


def clear_cache():
    _mem.clear()


def iter_pages(url, stop, timeout=4, delay=0, on_wait=None):
    """Each page of a paginated API list, as (items, total). Raises on a failed request, an unexpected shape (no integer
    last_page) or fewer items than the answer's own meta.total says, so a truncated list is never taken for the whole one."""
    n_items, page, last, total = 0, 1, 1, None
    while page <= last and page <= MAX_PAGES:
        if stop and stop():
            raise InterruptedError("stopped")
        res = urlopen_retry(f"{url}{'&' if '?' in url else '?'}page={page}", timeout=timeout, tries=3, on_wait=on_wait, stop=stop)
        try:
            body = json.loads(res.read().decode("utf-8"))
        finally:
            getattr(res, "close", lambda: None)()
        meta = body.get("meta") if isinstance(body, dict) else None
        if body.get("success") is not True or not isinstance(body.get("data"), list) or not isinstance(meta, dict):
            raise ValueError("unexpected answer from the Forge")
        last, total = meta.get("last_page"), meta.get("total")
        if type(last) is not int or last < 1 or (total is not None and type(total) is not int):
            raise ValueError("unexpected paging from the Forge")
        n_items += len(body["data"])
        page += 1
        yield body["data"], total
        if page <= last:
            time.sleep(delay)
    if page <= last or (total is not None and n_items < total):
        raise ValueError("incomplete answer from the Forge")


def source_and_license(mod):
    """{"source_code", "source_links" (when there are several), "license"} of a mod of the API, without what it doesn't say."""
    links = [s["url"] for s in mod.get("source_code_links") or [] if str(s.get("url")).startswith(("https://", "http://"))]
    found = {"source_code": links[0] if links else None, "source_links": links if len(links) > 1 else None, "license": (mod.get("license") or {}).get("name")}
    return {k: v for k, v in found.items() if v}


def api_get(path, timeout=8, tries=1):
    """The `data` of one API answer that is not a list in pages. Raises when it failed or is not what the API sends."""
    body = json.loads(urlopen_retry(f"{API}{path}", timeout=timeout, tries=tries).read().decode("utf-8"))
    if not isinstance(body, dict) or body.get("success") is not True:
        raise ValueError("unexpected answer from the Forge")
    return body["data"]


def _pages(url, stop):
    return [item for items, _ in iter_pages(url, stop) for item in items]


def _ids_file(version):
    return paths.CACHE_DIR / f"forge_compat_{version}.json"


def compatible_mod_ids(spt_version, stop=None):
    """Set of Forge mod ids listed as compatible with this SPT version, or None. Cached in memory and on disk (6 h).

    An empty answer is not trusted (a hiccup, or a version nothing is listed for yet) and is never cached: None."""
    ver = forge_version(spt_version)
    if not ver:
        return None
    ids = _fresh(("ids", ver), IDS_TTL)
    if ids is not None:
        return ids
    with _ids_locks_guard:
        lock = _ids_locks.setdefault(ver, threading.Lock())
    while not lock.acquire(timeout=0.2):
        if stop and stop():
            return None
    try:
        ids = _fresh(("ids", ver), IDS_TTL)  # another caller may have filled it while we waited
        if ids is not None:
            return ids
        try:
            saved = json.loads(_ids_file(ver).read_text(encoding="utf-8"))
            if 0 <= time.time() - float(saved["time"]) < IDS_TTL and saved["version"] == ver:
                ids = {int(i) for i in saved["ids"]}
        except Exception:  # missing, unreadable or corrupt: ask the Forge
            ids = None
        if not ids:
            try:
                ids = {int(m["id"]) for m in _pages(f"{API}/mods?filter[spt_version]={ver}&per_page=100&fields=name", stop)}
            except Exception:
                return None
            if not ids:
                return None
            try:
                tmp = _ids_file(ver).with_name(f"{_ids_file(ver).name}.{os.getpid()}.{threading.get_ident()}.tmp")
                tmp.write_text(json.dumps({"version": ver, "time": time.time(), "ids": sorted(ids)}), encoding="utf-8")
                os.replace(tmp, _ids_file(ver))
            except OSError:
                pass  # the cache is only a speed-up
        _mem[("ids", ver)] = (time.time(), ids)
        return ids
    finally:
        lock.release()


def cached_releases(mod_id, spt_version):
    """compatible_releases() answer if one is already in memory and fresh, else None (no network)."""
    return _fresh(("rel", mod_id, forge_version(spt_version)), RELEASES_TTL)


def last_releases(mod_id, spt_version):
    """The last answer even if it has expired (for showing something right while a refresh runs), else None.

    Not older than STALE_TTL: after that the offline result is better than a day-old claim."""
    return _fresh(("rel", mod_id, forge_version(spt_version)), STALE_TTL)


def check_updates(installed, spt_version, stop=None):
    """Ask the Forge about every installed mod ({mod id: version}) in one request. The ids it answered about, or None when it failed.

    Read the answers with update_answer(). A mod the Forge left out (it doesn't know that release) has none.
    shortcut: above BATCH mods the Forge can't see that an update breaks a mod in another batch; raise it if that matters."""
    ver = forge_version(spt_version)
    mods = [(i, v) for i, v in sorted(installed.items()) if re.fullmatch(r"[0-9A-Za-z][\w.+-]*", str(v))]  # a ',' or ':' would spoil the rest
    if not ver or not mods:
        return None
    answered = set()
    for n in range(0, len(mods), BATCH):
        batch = dict(mods[n : n + BATCH])
        query = urllib.parse.urlencode({"mods": ",".join(f"{i}:{v}" for i, v in batch.items()), "spt_version": ver})
        found = {}
        try:
            body = json.loads(urlopen_retry(f"{API}/mods/updates?{query}", timeout=15, tries=3, stop=stop).read().decode("utf-8"))
            if body.get("success") is not True:
                return None
            data = body["data"]
            for u in data["updates"]:
                new = u["recommended_version"]
                if str(new.get("link", "")).startswith("https://sp-mod.com/"):  # handed to the downloader: only ever the Forge's own
                    found[u["current_version"]["mod_id"]] = [{"version": str(new["version"]).strip(), "link": new["link"]}]
            for u in data["blocked_updates"]:
                by = [{"id": b["mod_id"], "name": str(b["mod_name"]), "version": b["current_version"]} for b in u.get("blocking_mods") or ()]
                found[u["current_version"]["mod_id"]] = [{"version": str(u["latest_version"]["version"]).strip(), "link": "", "blocked_by": by}]
            for m in data["up_to_date"]:
                found[m["mod_id"]] = [{"version": str(m["version"]).strip(), "link": ""}]
            for m in data["incompatible_with_spt"]:
                found[m["mod_id"]] = []
        except Exception:
            return None
        for i in found.keys() & batch.keys():
            _mem[("upd", i, ver, batch[i])] = (time.time(), found[i])
            answered.add(i)
    return answered


def update_answer(mod_id, current, spt_version, installed, fresh=False):
    """What check_updates() learned about a mod at version `current`, in the shape of compatible_releases(), or None.

    A blocked update is forgotten once a mod that blocked it was updated or removed. `fresh`: not an expired answer."""
    rels = _fresh(("upd", mod_id, forge_version(spt_version), current), RELEASES_TTL if fresh else STALE_TTL)
    if rels and any(version_key(installed.get(b["id"])) != version_key(b["version"]) for b in rels[0].get("blocked_by") or ()):
        return None
    return rels


def build_for(release, spt):
    """The download link of a release for this SPT: one version can have a build for 4.1 and another for 5.0."""
    for b in release.get("builds") or []:
        if spt and spt_versions_matching(b.get("spt_version_constraint"), {spt}) and str(b.get("link", "")).startswith("https://sp-mod.com/"):
            return b["link"]
    return release.get("link") or ""


def find_releases(wanted, spt, stop=None):
    """{(mod id, version): {"id", "link", "size"}} for the (mod id, version) pairs the Forge still has. One request for
    every 50 mods, and one more for each version that is not among its mod's latest. Raises when the Forge can't be asked."""
    wanted, found, listed = list(dict.fromkeys(wanted)), {}, set()

    def take(mod_id, releases):
        for r in releases or []:
            key = (mod_id, str(r.get("version") or "").strip())
            link = build_for(r, spt)
            if key in wanted and link.startswith("https://sp-mod.com/"):
                found.setdefault(key, {"id": int(r["id"]), "link": link, "size": r.get("content_length") or 0})

    ids = list(dict.fromkeys(i for i, _ in wanted))
    for n in range(0, len(ids), 50):
        if stop and stop():
            raise InterruptedError
        for mod in api_get(f"/mods?filter[id]={','.join(map(str, ids[n : n + 50]))}&include=versions&per_page=50", timeout=20, tries=3):
            listed.add(mod["id"])
            take(mod["id"], mod.get("versions"))
    for mod_id, ver in wanted:
        if mod_id in listed and (mod_id, ver) not in found and re.fullmatch(r"[0-9A-Za-z][\w.+-]*", ver):
            if stop and stop():
                raise InterruptedError
            try:
                take(mod_id, api_get(f"/mod/{mod_id}/versions?filter[version]={urllib.parse.quote(ver, safe='')}", timeout=20, tries=3))
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise  # 404: removed since, but still in the Forge's cached list. Go on with the others
    return found


def file_list(mod_id, version_id):
    """Every file in a release's download, [] when the Forge has no list of it. Kept for good: a release doesn't change."""
    saved_in = paths.CACHE_DIR / "file_lists.json"
    try:
        saved = json.loads(saved_in.read_text(encoding="utf-8"))
        saved = saved if isinstance(saved, dict) else {}
    except (OSError, ValueError):
        saved = {}
    if str(version_id) in saved:
        return saved[str(version_id)]
    try:
        files = [str(f) for f in api_get(f"/mod/{int(mod_id)}/versions/{int(version_id)}/file-tree", timeout=20, tries=3)["files"]]
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        return []  # not checked by the Forge yet, so ask again another time
    saved[str(version_id)] = files
    try:
        saved_in.parent.mkdir(parents=True, exist_ok=True)
        saved_in.write_text(json.dumps(saved), encoding="utf-8")
    except OSError:
        pass
    return files


def compatible_releases(mod_id, spt_version, stop=None):
    """[{"version", "link"}] of the mod's releases that work with this SPT, newest first ([] = none do), or None."""
    ver = forge_version(spt_version)
    if not ver or mod_id is None:
        return None
    hit = cached_releases(mod_id, ver)
    if hit is not None:
        return hit
    try:
        found = _pages(f"{API}/mod/{int(mod_id)}/versions?filter[spt_version]={ver}", stop)
        rels = [
            {"version": str(r["version"]).strip(), "link": build_for(r, ver)}
            for r in found
            if str(r.get("version", "")).strip() and str(r.get("link", "")).startswith("https://sp-mod.com/")
        ]  # links are handed to the downloader: only ever the Forge's own
    except Exception:
        return None
    rels.sort(key=lambda r: version_key(r["version"]), reverse=True)  # stable: equal versions keep the Forge's order
    _mem[("rel", mod_id, ver)] = (time.time(), rels)
    return rels
