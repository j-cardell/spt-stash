"""Keep what each mod needs, and where its source code is, in the stash itself, so it is still known, and exported, once the Forge is gone."""

import re

from ..catalog.dependencies import fetch_dependencies_of, saved_dependencies
from ..catalog.forgecompat import BATCH, mod_id_from_link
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


def save_sources():
    """Keep each mod's source code link and license with it, from the saved catalog: a mod that leaves the Forge leaves that too."""
    for parts in stash_by_release().values():
        for part in parts:
            meta = load_mod_meta(part)
            entry = catalog_entry((meta.get("bundled_in") or meta).get("link")) or {}
            known = {k: entry[k] for k in ("source_code", "source_links", "license") if entry.get(k)}
            forge = meta.get("forge") or {}
            if any(forge.get(k) != v for k, v in known.items()):
                meta["forge"] = {**entry, **forge, **known}
                save_mod_meta(part, meta)


def without_description(releases):
    """Those of {(mod id, version): [staged part, ...]} whose author's own, full description isn't saved yet."""
    return {k: parts for k, parts in releases.items() if not any("about" in ((load_mod_meta(p) or {}).get("forge") or {}) for p in parts)}


def save_description(key, parts, found):
    """Keep what fetch_about() said about the mod `key` with its parts. One the author left empty is saved as empty."""
    for part in parts:
        meta = load_mod_meta(part) or {}  # read again: it may have been updated or deleted while the Forge was asked
        came_as = meta.get("bundled_in") or meta
        if (mod_id_from_link(came_as.get("link")), str(came_as.get("version"))) == key:
            meta["forge"] = {**(catalog_entry(came_as["link"]) or {"link": came_as["link"]}), **(meta.get("forge") or {}), "about": "", **found}
            save_mod_meta(part, meta)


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
