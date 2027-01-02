#!/usr/bin/env python3
"""SPT Stash — what a mod needs and whether that is installed, plus its details, from the Forge's API."""

import re
import time
import urllib.parse

from .. import paths
from ..paths import find_spt_root
from ..staging.links import SPT_CORE_PLUGINS
from ..staging.metadata import load_mod_meta
from .authorhtml import clean_author_html
from .forgecompat import BATCH, api_get, mod_id_from_link
from .matching import catalog_entry

_INDEX_TTL = 2.0  # the UI asks this per painted row; a few seconds stale is fine
_index_cache = (0.0, {})


def _installed_by_forge_id():
    """{forge mod id: [(staged path, live path)]} from the metadata of every mod in the stash."""
    global _index_cache
    if time.monotonic() - _index_cache[0] < _INDEX_TTL:
        return _index_cache[1]
    index = {}
    for staged_root, live_dir in ((paths.STAGED_CLIENT, paths.CLIENT_MODS_DIR), (paths.STAGED_SERVER, paths.SERVER_MODS_DIR)):
        if not staged_root.is_dir():
            continue
        for p in staged_root.iterdir():
            m = re.search(r"/mod/(\d+)/", (load_mod_meta(p) or {}).get("link", "")) if not p.name.startswith(".") else None
            if m:
                index.setdefault(m.group(1), []).append((p, live_dir / p.name))
    _index_cache = (time.monotonic(), index)
    return index


def _is_other_mod(path, dep_id):
    """True if this installed mod was recorded with a different Forge mod id: it is not the one we are looking for, even if
    its folder name sits inside the title ("SAIN" inside "[SAIN] Twitch Players")."""
    if not dep_id:
        return False
    meta = load_mod_meta(path.resolve()) or {}
    m = re.search(r"/mod/(\d+)/", meta.get("link", ""))
    return bool(m and m.group(1) != dep_id)


def check_dep_status(dep_title, dep_link=None):
    """Return (status, path) where status ∈ {ENABLED, STAGED_DISABLED, MISSING}.

    A dependency's Forge link is exact: if an installed mod was recorded with the same Forge mod id it IS that
    mod, whatever its folder is called ("WTT - CommonLib" is installed as WTT-ClientCommonLib + WTT-ServerCommonLib).
    The folder-name guess below only runs when there is no link or nothing installed carries it.
    """
    dep_id = None
    if dep_link:
        m = re.search(r"/mod/(\d+)/", dep_link)
        dep_id = m.group(1) if m else None
        hits = _installed_by_forge_id().get(dep_id) if dep_id else None
        if hits:
            for _staged, live in hits:
                if live.is_symlink() or live.exists():
                    return "ENABLED", live
            return "STAGED_DISABLED", hits[0][0]

    spt_root = find_spt_root()
    staged_dir = paths.STAGED_DIR

    clean_title = re.sub(r"(\.dll|\.Server|ServerMod|Server|\.Client|Client)$", "", dep_title, flags=re.I).strip()
    target_alphanumeric = re.sub(r"[^a-z0-9]", "", clean_title.lower())

    # 1. ENABLED = present in active game dirs
    game_dirs = [
        spt_root / "BepInEx" / "plugins",
        spt_root / "SPT_Runtime" / "user" / "mods",
        spt_root / "user" / "mods",
    ]
    for d in game_dirs:
        if d.exists():
            for p in d.iterdir():
                if p.name.startswith("."):
                    continue
                p_clean = re.sub(r"[^a-z0-9]", "", p.name.lower())
                if not p_clean or p.name.lower() in SPT_CORE_PLUGINS:  # never match SPT's own core plugin folder
                    continue
                if not target_alphanumeric or not (target_alphanumeric in p_clean or p_clean in target_alphanumeric):
                    continue
                if not _is_other_mod(p, dep_id):  # last: it opens a file, and this runs for every painted row
                    return "ENABLED", p

    # 2. STAGED_DISABLED = in the stash, symlinked out
    staged_dirs = [staged_dir / "client", staged_dir / "server"]
    for d in staged_dirs:
        if d.exists():
            for p in d.iterdir():
                if p.name.startswith("."):
                    continue
                p_clean = re.sub(r"[^a-z0-9]", "", p.name.lower())
                if not target_alphanumeric or not (target_alphanumeric in p_clean or p_clean in target_alphanumeric):
                    continue
                if not _is_other_mod(p, dep_id):
                    return "STAGED_DISABLED", p

    return "MISSING", None


def is_dependency_installed(dep_title, dep_link=None):
    status, _ = check_dep_status(dep_title, dep_link)
    return status == "ENABLED"


def _dependency(node):
    """One dependency the API names, with whether it is installed here."""
    link = node.get("detail_url") or f"https://sp-mod.com/mod/{int(node['id'])}/{node.get('slug') or 'mod'}"
    status, path = check_dep_status(node["name"], link)
    return {"title": node["name"], "link": link, "status": status, "path": path, "installed": status == "ENABLED"}


def saved_dependencies(meta):
    """What a mod needs according to the .zip it was restored from, for when the Forge can't say. None when that isn't known."""
    saved = ((meta or {}).get("forge") or {}).get("dependencies")
    if not isinstance(saved, list):
        return None
    out = []
    for d in saved:
        mod_id = mod_id_from_link(d.get("link")) if isinstance(d, dict) and isinstance(d.get("link"), str) else None
        if mod_id is not None and d["link"].startswith("https://sp-mod.com/mod/"):
            out.append(_dependency({"id": mod_id, "name": str(d.get("title") or "Unknown mod"), "detail_url": d["link"]}))
    return out


def fetch_about(link, tries=1, timeout=10):
    """{"about", "guid", "license", "source_code"} of a mod: the author's own description (cleaned) and what is known about it."""
    data = api_get(f"/mod/{mod_id_from_link(link)}?include=license,source_code_links", timeout=timeout, tries=tries)
    sources = [s["url"] for s in data.get("source_code_links") or [] if str(s.get("url")).startswith(("https://", "http://"))]
    found = {
        "about": clean_author_html(data.get("description")),
        "guid": data.get("guid"),
        "license": (data.get("license") or {}).get("name"),
        "source_code": sources[0] if sources else None,
    }
    return {k: v for k, v in found.items() if v}


def _release(link, version, tries, timeout):
    """The API's entry for one release of a mod, with its dependencies; the catalog's newest one when it has no `version`."""
    newest = (catalog_entry(link) or {}).get("version")
    for ver in dict.fromkeys(v for v in (version, newest) if v):
        found = api_get(
            f"/mod/{mod_id_from_link(link)}/versions?include=dependencies,virus_total_links&filter[version]={urllib.parse.quote(ver, safe='')}",
            timeout=timeout, tries=tries,
        )
        if found:
            return found[0]
    return {}


def fetch_mod_dependencies_sync(mod_info, errors=None, tries=1, timeout=10):
    """[{"title","link","status","path","installed"}, ...] that a mod's release ("version", or its newest) needs.

    A catalog entry (it has a "title") also gets the mod's description, license and so on filled in. An answer that can't
    be fetched yields [], so pass a list as `errors` to learn which ones failed (otherwise "no dependencies" and "the
    Forge said 429" look identical)."""
    link = mod_info.get("link")
    if mod_id_from_link(link) is None:
        return []
    try:
        release = _release(link, mod_info.get("version"), tries, timeout)
        if "title" in mod_info and "about" not in mod_info:
            mod_info.update({"about": "", **fetch_about(link, tries, timeout)})
            scans = [s["url"] for s in release.get("virus_total_links") or [] if str(s.get("url")).startswith("https://")]
            if scans:
                mod_info["virustotal"] = scans[0]
        return [_dependency(d) for d in release.get("dependencies") or []]
    except Exception as e:
        print(f"Sync dep fetch error for {link}: {e}")
        if errors is not None:
            errors.append(link)
        return []


def fetch_needed_by(mods, spt, tries=3, timeout=20):
    """Everything many mods need, nested dependencies too: {mod id: {"title", "link", "status", "path", ...}} for `mods`, a
    list of (mod id, version). One the Forge has a fitting release for also gets its "version" and "download_url", and is
    marked "resolved". Raises when the Forge can't be asked."""
    needed = {}

    def add(nodes):
        for node in nodes:
            best = node.get("latest_compatible_version") or {}
            dep = _dependency(node)
            if str(best.get("link")).startswith("https://sp-mod.com/"):
                dep.update(version=str(best.get("version") or ""), download_url=best["link"], resolved=True)
            needed.setdefault(int(node["id"]), dep)
            add(node.get("dependencies") or [])

    pairs = [f"{i}:{v}" for i, v in mods if re.fullmatch(r"[0-9A-Za-z][\w.+-]*", str(v))]  # a ',' or ':' would spoil the rest
    for n in range(0, len(pairs), BATCH):
        query = urllib.parse.urlencode({"mods": ",".join(pairs[n : n + BATCH]), "spt_version": spt})
        for nodes in (api_get(f"/mods/dependencies?{query}", timeout=timeout, tries=tries) or {}).values():
            add(nodes)
    return needed


def fetch_dependencies_of(mods, spt, tries=4, timeout=15):
    """The dependencies of many installed mods in one request: {(mod id, version): [dependency, ...]} for `mods`, a list of
    those pairs. A pair the Forge has no release for is left out. Raises when the Forge can't be asked."""
    pairs = {f"{mod_id}:{ver}": (mod_id, ver) for mod_id, ver in mods}
    asked = ",".join(urllib.parse.quote(p, safe=":") for p in pairs)
    data = api_get(f"/mods/dependencies?mods={asked}&spt_version={spt}", timeout=timeout, tries=tries)
    return {pairs[p]: [_dependency(d) for d in deps] for p, deps in (data or {}).items() if p in pairs}
