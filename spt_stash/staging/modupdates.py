#!/usr/bin/env python3
"""SPT Stash — which installed mods have a newer release on the Forge (offline: compares against the cached catalog)."""

from ..catalog.matching import find_best_catalog_match_global
from ..version import is_version_newer, spt_compatible
from .metadata import load_mod_meta
from .versions import detect_version


def find_mod_updates(mods, installed_spt=None):
    """Return {"updates": {mod name: info}, "unknown": [names], "pinned": n, "bundled": n, "needs_other_spt": [names]}.

    Skipped on purpose: pinned mods (never looked up), bundled parts (they update with their bundle), mods whose
    installed version can't be read (can't compare), and a release the user chose to skip (meta skip_version).
    A newer release that doesn't fit `installed_spt` is not offered; its mod is listed in "needs_other_spt".
    """
    updates, unknown, pinned, bundled, other_spt = {}, [], 0, 0, []
    for mod in mods:
        if not mod.get("track_updates", True):
            pinned += 1
            continue
        if mod.get("bundled_in"):
            bundled += 1
            continue
        staged = mod.get("staged_path")
        meta = (load_mod_meta(staged) if staged else None) or {}
        matched = find_best_catalog_match_global(mod["name"])
        latest = matched.get("version") if matched else None
        if not latest:
            continue
        current = meta.get("version") or detect_version(staged or "", mod["name"])
        if not current:
            unknown.append(mod["name"])
            continue
        if meta.get("skip_version") == latest:
            continue
        if is_version_newer(latest, current):
            if not spt_compatible(installed_spt, matched.get("spt_version")):
                other_spt.append(mod["name"])
                continue
            updates[mod["name"]] = {
                "current": current,
                "latest": latest,
                "title": matched.get("title", mod["name"]),
                "download_url": matched.get("download_url", ""),
                "link": matched.get("link", ""),
            }
    return {"updates": updates, "unknown": unknown, "pinned": pinned, "bundled": bundled, "needs_other_spt": other_spt}
