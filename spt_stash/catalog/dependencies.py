#!/usr/bin/env python3
"""SPT Stash — fetch & parse dependency lists + metadata cards from sp-mod.com mod pages."""

import html
import re
import time

from .. import paths
from ..catalog.http import urlopen_retry
from ..catalog.matching import (
    find_best_catalog_match_global,  # noqa: F401  (re-exported)
)
from ..paths import find_spt_root
from ..staging.metadata import load_mod_meta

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
                if not p_clean or p.name.lower() == "spt":  # never match SPT's own core plugin folder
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


def _enrich_mod_info(mod_info, raw_html):
    """Pull GUID/license/source/virustotal/fika/AI tags off the mod page HTML."""
    if not isinstance(mod_info, dict):
        return
    patterns = [
        ("guid", r"GUID</h3>[\s\S]{1,200}?<span[^>]*font-mono[^>]*>\s*([^\s<]+)", lambda m: m.group(1).strip()),
        ("license", r"License</h3>[\s\S]{1,200}?<a[^>]*>\s*([^<\n]+)", lambda m: html.unescape(m.group(1).strip())),
        ("source_code", r"Source Code</h3>[\s\S]{1,300}?<a[^>]+href=[\"']([^\"']+)[\"']", lambda m: m.group(1).strip()),
        (
            "virustotal",
            r"VirusTotal[^<]*</h3>[\s\S]{1,300}?<a[^>]+href=[\"']([^\"']+)[\"']",
            lambda m: m.group(1).strip(),
        ),
        (
            "fika_status",
            r"(Fika\s+(?:Compatible[^\n<]*|Incompatible|Compatibility[^\n<]*))",
            lambda m: m.group(1).strip(),
        ),
    ]
    for key, pat, fmt in patterns:
        if key not in mod_info:
            m = re.search(pat, raw_html, re.I)
            if m:
                mod_info[key] = fmt(m)
    mod_info.setdefault("has_ai", bool(re.search(r"Includes AI Generated Content", raw_html, re.I)))


def fetch_mod_dependencies_sync(mod_info, errors=None, tries=1, timeout=10):
    """Scrape a mod page and return [{"title","link","status","path","installed"}, ...].

    A page that can't be fetched yields [], so pass a list as `errors` to learn which ones failed (otherwise "no
    dependencies" and "the Forge said 429" look identical). tries>1 backs off on rate limits; the UI-thread callers
    keep tries=1 so a busy Forge never freezes the window.
    """
    deps = []
    seen = set()
    url = mod_info.get("link") if isinstance(mod_info, dict) else str(mod_info)
    if not url:
        return deps

    try:
        raw_html = urlopen_retry(url, timeout=timeout, tries=tries).read().decode("utf-8")

        _enrich_mod_info(mod_info, raw_html)

        for m in re.finditer(
            r"<a[^>]+href=[\"'](https://sp-mod\.com/mod/\d+/[^\"']+)[\"'][^>]*>(.*?)</a>",
            raw_html,
            re.DOTALL,
        ):
            link = m.group(1)
            inner = m.group(2)
            if link not in seen and link != url:
                title_m = re.search(
                    r"class=[\"'][^\"']*truncate[^\"']*[\"'][^>]*>\s*(.*?)\s*</p>", inner, re.DOTALL
                ) or re.search(r"alt=[\"']([^\"']+)[\"']", inner)
                if title_m:
                    # The match runs on to the next </p>, past the name into the card's other markup; the name is the
                    # text before the first tag.
                    clean_title = " ".join(html.unescape(title_m.group(1).split("<", 1)[0]).split())
                    seen.add(link)
                    status, path = check_dep_status(clean_title, link)
                    deps.append(
                        {
                            "title": clean_title,
                            "link": link,
                            "status": status,
                            "path": path,
                            "installed": (status == "ENABLED"),
                        }
                    )
    except Exception as e:
        print(f"Sync dep fetch error for {url}: {e}")
        if errors is not None:
            errors.append(url)
    return deps
