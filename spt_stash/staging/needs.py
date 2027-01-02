"""Keep what each mod needs in the stash itself, so it is still known, and exported, once the Forge is gone."""

import re

from ..catalog.dependencies import fetch_dependencies_of, saved_dependencies
from ..catalog.forgecompat import BATCH
from ..catalog.matching import catalog_entry
from .filecheck import stash_by_release
from .metadata import load_mod_meta, save_mod_meta


def unknown_needs(releases=None):
    """{(mod id, version): [staged part, ...]} of the mods whose dependencies aren't saved yet."""
    out = {}
    for key, parts in (stash_by_release() if releases is None else releases).items():
        if re.fullmatch(r"[0-9A-Za-z][\w.+-]*", key[1]) and all(saved_dependencies(load_mod_meta(p)) is None for p in parts):
            out[key] = parts
    return out


def fetch_needs(releases, spt, stop=lambda: False):
    """{(mod id, version): [dependency, ...]}, in one request for every BATCH mods. A version the Forge doesn't have gets what
    the mod's newest one needs. Raises when the Forge can't be asked."""
    found = {}

    def ask(pairs):
        for n in range(0, len(pairs), BATCH):
            if stop():
                raise InterruptedError
            found.update(fetch_dependencies_of(pairs[n : n + BATCH], spt, tries=2))

    ask(list(releases))
    newest = {}
    for key, parts in releases.items():
        if key not in found:
            metas = [load_mod_meta(p) or {} for p in parts]
            entry = catalog_entry(next((m["link"] for m in metas if m.get("link") and not m.get("bundled_in")), None))
            if entry and entry.get("version") and entry["version"] != key[1]:
                newest[key] = (key[0], entry["version"])
    if newest:
        ask(list(dict.fromkeys(newest.values())))
    return {key: found[newest.get(key, key)] for key in releases if newest.get(key, key) in found}


def save_needs(releases, needs):
    """Write the answers next to the mods they are about, with the Forge's entry of each."""
    for key, deps in needs.items():
        for part in releases.get(key, ()):
            meta = load_mod_meta(part)  # read again: it may have been updated while the Forge was asked
            if not meta or str((meta.get("bundled_in") or meta).get("version")) != key[1]:
                continue
            meta["forge"] = {
                **(meta.get("forge") or {}),
                **(catalog_entry((meta.get("bundled_in") or meta).get("link")) or {}),
                "dependencies": [{"title": d["title"], "link": d["link"]} for d in deps],
            }
            save_mod_meta(part, meta)
