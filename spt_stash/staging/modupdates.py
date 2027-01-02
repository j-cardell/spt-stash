#!/usr/bin/env python3
"""SPT Stash — which installed mods have a newer release on the Forge (offline: compares against the cached catalog)."""

import re

from ..catalog.forgecompat import mod_id_from_link
from ..catalog.matching import catalog_entry, find_best_catalog_match_global
from ..version import is_version_newer, spt_compatible
from .metadata import load_mod_meta
from .versions import detect_version


def find_mod_updates(mods, installed_spt=None):
    """Return {"updates": {name: info}, "skipped": {name: info}, "unknown": [names], "pinned": n, "bundled": n,
    "needs_other_spt": [names], "hidden": {name: info}, "installed": {Forge mod id: version}}.

    Skipped on purpose: pinned mods (never looked up), bundled parts (they update with their bundle), mods whose
    installed version can't be read (can't compare). A release the user chose to skip (meta skip_version, and
    skip_latest = the catalog's latest when they skipped) is held back in "skipped", not dropped: once the Forge names
    the release that really fits, that one is judged on its own.
    A newer release that doesn't fit `installed_spt` is not offered; its mod is listed in "needs_other_spt", with its
    details in "hidden": the Forge may still have an older release that fits and is newer than what is installed.
    """
    updates, skipped, hidden, unknown, pinned, bundled, installed = {}, {}, {}, [], 0, 0, {}
    for mod in mods:
        if not mod.get("track_updates", True):
            pinned += 1
            continue
        if mod.get("bundled_in"):
            bundled += 1
            continue
        staged = mod.get("staged_path")
        meta = (load_mod_meta(staged) if staged else None) or {}
        matched = catalog_entry(meta.get("link")) or find_best_catalog_match_global(mod["name"])
        latest = matched.get("version") if matched else None
        if not latest:
            continue
        recorded = meta.get("version")  # an exact Forge string; a version read from a file may carry '-3f2a1b' or '-dev'
        current = recorded or detect_version(staged or "", mod["name"])
        if not current:
            unknown.append(mod["name"])
            continue
        core = None if recorded else re.match(r"v?\d+(?:\.\d+)+(?=[-+])", str(current).strip())  # '1.4.0' of '1.4.0-dev'
        compare = core.group(0) if core else current
        mod_id = mod_id_from_link(matched.get("link"))
        if mod_id is not None:
            installed[mod_id] = compare
        if is_version_newer(latest, compare):
            is_skipped = latest in (meta.get("skip_version"), meta.get("skip_latest"))
            fits = spt_compatible(installed_spt, matched.get("spt_version"))
            info = {
                "current": current,
                "compare_current": compare,
                "latest": latest,
                "title": matched.get("title", mod["name"]),
                "download_url": matched.get("download_url", ""),
                "link": matched.get("link", ""),
                "skip_version": meta.get("skip_version"),
            }
            (skipped if is_skipped else updates if fits else hidden)[mod["name"]] = info
    return {"updates": updates, "skipped": skipped, "unknown": unknown, "pinned": pinned, "bundled": bundled, "needs_other_spt": list(hidden), "hidden": hidden, "installed": installed}
