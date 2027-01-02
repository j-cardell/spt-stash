#!/usr/bin/env python3
"""SPT Stash — catalog matching & author profile resolution (offline, reads disk cache)."""

import json
import re
import urllib.parse

from .. import paths
from ..staging.metadata import load_mod_meta
from .aliases import ALIASES
from .forgecompat import api_get, mod_id_from_link

_catalog_cache = (None, [], {})


def _squash(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _names(mods):
    """[(squashed title, squashed slug, title with dashes, link, mod)]: worked out once, not for every name looked up."""
    return [
        (_squash(m["title"]), _squash(m["link"].split("/")[-1]), re.sub(r"[^a-z0-9]", "-", m["title"].lower()), m["link"].lower(), m)
        for m in mods
    ]


def _catalog():
    """(names, {mod id: entry}) of the saved catalog, parsed again only when the file changed. Callers get copies of its
    entries (they add to them)."""
    global _catalog_cache
    try:
        st = paths.CATALOG_CACHE_FILE.stat()
        key = (paths.CATALOG_CACHE_FILE, st.st_mtime_ns, st.st_size)
        if _catalog_cache[0] != key:
            with open(paths.CATALOG_CACHE_FILE, encoding="utf-8") as f:
                mods = json.load(f)
            _catalog_cache = (key, _names(mods), {mod_id_from_link(m["link"]): m for m in reversed(mods)})
        return _catalog_cache[1:]
    except Exception:
        return [], {}


def catalog_entry(link):
    """The saved catalog's entry for a Forge link, by mod id (the name in the link changes with a rename), or None."""
    entry = _catalog()[1].get(mod_id_from_link(link)) if link else None
    return dict(entry) if entry else None


def installed_entry(meta, name):
    """The saved catalog's entry for an installed mod. Its name is only a guess, so it counts only when no link was recorded."""
    meta = meta or {}
    return catalog_entry(meta["link"]) if meta.get("link") else find_best_catalog_match_global(name)


def original_entry(meta):
    """The entry a mod was installed from, when its record was since given to another mod, else None.

    Up to 1.8.0 a folder name that looked like another mod's ('QuartermasterProgression' has 'aster' in it) replaced the link.
    The description stayed: it is the original mod's, and older ones have its link in them."""
    text, linked = meta.get("description") or "", catalog_entry(meta.get("link"))
    if not linked or meta.get("bundled_in") or linked.get("description") == text:
        return None
    old = re.search(r"https://sp-mod\.com/mod/\d+", text)
    found = [catalog_entry(old.group(0))] if old else [m for *_, m in _catalog()[0] if len(text) > 12 and m.get("description") == text]
    if len(found) != 1 or not found[0] or mod_id_from_link(found[0]["link"]) == mod_id_from_link(linked["link"]):
        return None
    return dict(found[0]) if old or found[0].get("version") == meta.get("version") or linked.get("version") != meta.get("version") else None


def source_link(*entries):
    """Where a mod's source code is, from the first of these entries that says so, or ""."""
    links = (str((e or {}).get("source_code") or "") for e in entries)
    return next((u for u in links if u.startswith(("https://", "http://"))), "")


def find_best_catalog_match_global(name):
    names = _catalog()[0]
    if not names:
        return None

    name_clean = _squash(name)
    for alias_k, alias_v in ALIASES.items():
        if alias_k in name_clean:
            for _, _, dashed, link, m in names:
                if alias_v in link or alias_v in dashed:
                    return dict(m)

    target, target_stripped = _targets(name)
    for title, slug, _, _, m in names:
        if target in (title, slug) or target_stripped in (title, slug):
            return dict(m)

    if len(target_stripped) >= 4:
        for title, slug, _, _, m in names:
            if target_stripped in title or (title in target_stripped and len(title) * 2 >= len(target_stripped)) or target_stripped in slug:
                return dict(m)

    return None


def _targets(name):
    """'Tyfon.UIFixes.dll' -> ('tyfonuifixes', 'uifixes'): the whole name, and without what is in front of the first separator."""
    clean = re.sub(r"([a-z])([A-Z])", r"\1 \2", re.sub(r"\.dll$", "", name, flags=re.I))
    return _squash(clean), _squash(re.sub(r"^[a-z0-9]+[\.\-_]", "", clean, flags=re.I))


def find_exact_catalog_match(name, mods=None):
    """Catalog entry whose title or slug equals `name` once normalized, or None. No fuzzy/substring guessing.
    Looks in `mods` when given, else in the saved catalog."""
    wanted = {t for t in _targets(name) if len(t) >= 4}
    for title, slug, _, _, m in _catalog()[0] if mods is None else _names(mods):
        if wanted & {title, slug}:
            return dict(m)
    return None


def author_url(owner):
    """The Forge page of a mod's owner ({"id", "name"} from the API), or "". The id decides; a wrong name part redirects."""
    if not isinstance(owner, dict) or type(owner.get("id")) is not int:
        return ""
    slug = re.sub(r"[^a-z0-9]+", "-", str(owner.get("name") or "").lower()).strip("-")
    return f"https://sp-mod.com/user/{owner['id']}/{slug or 'author'}"


def resolve_author_profile_url(mod_dict):
    staged_p = mod_dict.get("staged_path")
    meta = (load_mod_meta(staged_p) or {}) if staged_p else {}
    matched = installed_entry(meta, mod_dict["name"]) or {}
    if matched.get("author_url"):
        return matched["author_url"]
    mod_id = mod_id_from_link(meta.get("link") or matched.get("link"))
    if mod_id:
        try:
            url = author_url(api_get(f"/mod/{mod_id}", timeout=6).get("owner"))
            if url:
                return url
        except Exception:
            pass
    return f"https://sp-mod.com/mods?query={urllib.parse.quote(meta.get('author') or matched.get('creator') or 'Community')}"
