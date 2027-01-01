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

from .. import paths
from ..version import version_key
from .http import urlopen_retry

API = "https://sp-mod.com/api/v0"
IDS_TTL = 6 * 3600  # the compatible-mods set changes a few times a day at most
RELEASES_TTL = 2 * 3600  # the Forge sends the same answer for up to this long
STALE_TTL = 24 * 3600  # an expired answer is still shown while it refreshes, but not for longer than this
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
            {"version": str(r["version"]).strip(), "link": r["link"]}
            for r in found
            if str(r.get("version", "")).strip() and str(r.get("link", "")).startswith("https://sp-mod.com/")
        ]  # links are handed to the downloader: only ever the Forge's own
    except Exception:
        return None
    rels.sort(key=lambda r: version_key(r["version"]), reverse=True)  # stable: equal versions keep the Forge's order
    _mem[("rel", mod_id, ver)] = (time.time(), rels)
    return rels
