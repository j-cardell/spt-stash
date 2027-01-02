#!/usr/bin/env python3
"""SPT Stash — background QThread workers for catalog fetch & dependency scrape."""

import html
import json
import os
import re
import time
import urllib.parse

from PySide6.QtCore import QThread, Signal

from .. import paths
from ..staging.metadata import load_mod_meta
from ..version import parse_version_tuple, spt_badge, spt_versions_matching, version_key
from .forgecompat import API, iter_pages, mod_id_from_link, source_and_license
from .http import this_thread
from .matching import _names, _targets, author_url, find_exact_catalog_match

LIST_URL = f"{API}/mods?per_page=50&sort=-updated_at&include=versions,category,license,source_code_links"  # 50 is the most the Forge sends
PAGE_DELAY = 2.0  # seconds between pages, so a long load leaves room for other requests (see http.PER_MINUTE)
FULL_REFRESH_DAYS = 14  # background full re-fetch interval (catches deleted mods and refreshed counts)
VERSIONS_TTL = 24 * 3600
MAX_SEARCHES = 20  # names looked up on the Forge per run; the rest have their turn the next time
ENTRY_FORMAT = 4  # raised when entries hold something new: lists saved before that are loaded in full once
ALL = "all"  # the scope that holds every SPT version


def _read_json(path, default):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def _write_json(path, data):
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def _scopes_file():
    return paths.CATALOG_CACHE_FILE.with_name("catalog_scopes.json")


def _versions_file():
    return paths.CATALOG_CACHE_FILE.with_name("spt_versions.json")


def spt_versions():
    """The SPT versions the Forge knows, newest first, as last saved ([] = never asked)."""
    return _read_json(_versions_file(), [])


def _releases_file():
    return paths.CATALOG_CACHE_FILE.with_name("spt_releases.json")


def spt_release_url(version):
    """The release page of an SPT version, as the Forge links it, else the page with every release."""
    link = str(_read_json(_releases_file(), {}).get(version) or "")
    return link if link.startswith("https://github.com/") else "https://github.com/SP-Tushonka/build/releases"


def scope_ids(scope):
    """The mod ids the Forge lists for an SPT version (or ALL), or None when that list was never fully loaded."""
    saved = _read_json(_scopes_file(), {}).get(scope)
    return set(saved["ids"]) if saved and paths.CATALOG_CACHE_FILE.exists() else None


def has_links(scope):
    """Whether a list that covers this SPT version was fully loaded since lists have the mods' source links."""
    saved = _read_json(_scopes_file(), {})
    return any((saved.get(s) or {}).get("format") == ENTRY_FORMAT for s in (scope, ALL))


def near_ids(scope):
    """The mod ids listed for another patch of the same SPT line (5.0.0 when `scope` is 5.0.1), but not for `scope`."""
    return set((_read_json(_scopes_file(), {}).get(scope) or {}).get("near") or ())


def _listed_for(release, known):
    listed = str(release.get("spt_version_constraint") or "")
    # the Forge's own version list has gaps (4.1.5): then what the author wrote is all there is
    return spt_versions_matching(listed, known) or spt_versions_matching(listed, set(re.findall(r"\d+\.\d+\.\d+", listed)))


def api_entry(mod, known):
    """A catalog entry from one mod of the API, or None when it has no release or no usable link."""
    link, releases = str(mod.get("detail_url") or ""), mod.get("versions") or []
    if not releases or not link.startswith("https://sp-mod.com/mod/") or mod_id_from_link(link) is None:
        return None
    newest = releases[0]
    fits = _listed_for(newest, known)
    download = str(newest.get("link") or "")
    return {
        "title": str(mod.get("name") or "").strip(),
        "link": link,
        "download_url": download if download.startswith("https://sp-mod.com/") else "",  # handed to the downloader
        "creator": (mod.get("owner") or {}).get("name") or "Community",
        "version": str(newest.get("version") or "").strip(),
        "spt_version": spt_badge(fits),
        "spt_versions": fits,
        "spt_all": sorted({v for r in releases for v in _listed_for(r, known)}, key=version_key),  # older releases too
        "author_url": author_url(mod.get("owner")),
        **({"builds": newest["builds"]} if len(newest.get("builds") or []) > 1 else {}),
        "fika_status": {"compatible": "Compatible", "incompatible": "Incompatible"}.get(newest.get("fika_compatibility"), "Unknown"),
        "downloads": mod.get("downloads") or 0,
        "favorites": mod.get("favourites_count") or 0,
        "endorsements": mod.get("endorsements_count") or 0,
        "category": (mod.get("category") or {}).get("title") or "Other",
        "description": f"<p>{html.escape(str(mod.get('teaser') or ''))}</p>",
        "date": mod.get("published_at") or "",
        "updated": mod.get("updated_at") or "",
        **source_and_license(mod),
    }


def merge_catalog(cache, fresh):
    """One entry per mod id (the slug in the link changes when a mod is renamed), `fresh` ones winning, highest id first."""
    by_id = {}
    for m in (*fresh, *cache):
        by_id.setdefault(mod_id_from_link(m["link"]) or 0, m)
    return [by_id[i] for i in sorted(by_id, reverse=True)]


class CatalogThread(QThread):
    """Load the Forge's mods for one SPT version (`scope`; ALL for every one, None for the newest the Forge knows).

    The saved catalog is shown first. A version loaded before only asks for what was updated since; one that was not is
    loaded page by page, and saved only once it is complete. The installed mods are looked up too, whatever the version."""

    fetched = Signal(list)  # the whole catalog: from the cache, then once more if the Forge had something new
    page = Signal(list, object, int)  # while a list loads: the catalog so far, (ids, near ids) so far, how many there are
    waiting = Signal(int)  # the Forge asked for a pause of this many seconds
    error = Signal(str)

    def __init__(self, scope=None, parent=None):
        super().__init__(parent)
        self.scope = scope
        self.force_refresh = False
        self.show_cache = True
        self.after = None  # an earlier load that was told to stop: two must not write the files at once

    def _pages(self, url, delay=PAGE_DELAY):
        # A stop hook and a short timeout: closing the window asks this thread to finish (requestInterruption) and
        # waits for it. terminate() on a thread that is mid-Python can deadlock the whole process.
        return iter_pages(url, self.isInterruptionRequested, timeout=8, delay=delay, on_wait=lambda s: self.waiting.emit(int(s)))

    def _known_versions(self):
        saved, f = spt_versions(), _versions_file()
        if saved and 0 <= time.time() - f.stat().st_mtime < VERSIONS_TTL:
            return saved
        found = [v for items, _ in self._pages(f"{API}/spt/versions?per_page=50") for v in items]
        names = {v["version"] for v in found if v.get("mod_count") and re.fullmatch(r"\d+\.\d+\.\d+", str(v.get("version")))}
        if not names:
            raise ValueError("the Forge sent no SPT versions")
        saved = sorted(names, key=version_key, reverse=True)
        _write_json(_releases_file(), {v["version"]: v.get("link") for v in found if v.get("version") in names})
        _write_json(f, saved)
        return saved

    def _look_up_installed(self, catalog, have, searched):
        """Entries for the installed mods that `have` does not cover: by Forge id, or by name for one added by hand.

        `searched` remembers the names the Forge had nothing for, so they are not asked again on every start."""
        ids, names = set(), []
        for folder in (paths.STAGED_CLIENT, paths.STAGED_SERVER):
            for item in folder.iterdir() if folder.is_dir() else ():
                if item.name.startswith("."):
                    continue
                meta = load_mod_meta(item) or {}
                if meta.get("check_updates") is False or meta.get("bundled_in"):  # pinned, or updates with its bundle
                    continue
                mod_id = mod_id_from_link(meta.get("link"))
                if mod_id:
                    ids.add(mod_id)
                else:
                    names.append(item.name)
        found, titles = [], {t for title, slug, *_ in _names(catalog) for t in (title, slug)}
        ids = sorted(ids - have)
        for i in range(0, len(ids), 50):
            url = f"{LIST_URL}&filter[id]={','.join(map(str, ids[i:i + 50]))}"
            found += [m for items, _ in self._pages(url) for m in items]
        asked = 0
        for name in names:
            if asked == MAX_SEARCHES:
                break
            if time.time() - searched.get(name, 0) < FULL_REFRESH_DAYS * 86400 or titles & set(_targets(name)):
                continue
            words = re.sub(r"([a-z])([A-Z])", r"\1 \2", re.sub(r"^[A-Za-z0-9]+[.\-_]|\.dll$", "", name))
            time.sleep(PAGE_DELAY)
            items, _ = next(self._pages(f"{LIST_URL.replace('per_page=50', 'per_page=10')}&query={urllib.parse.quote(words)}"))
            asked += 1
            searched[name] = time.time()
            hit = find_exact_catalog_match(name, [{"title": str(m.get("name")), "link": str(m.get("detail_url")), "mod": m} for m in items])
            if hit:
                found.append(hit["mod"])
        return found

    def run(self):
        this_thread.stop = self.isInterruptionRequested
        try:
            if self.after:
                self.after.wait()
            cache = [m for m in _read_json(paths.CATALOG_CACHE_FILE, []) if m.get("link")]
            if cache and self.show_cache:
                self.fetched.emit(merge_catalog(cache, []))  # show the saved list immediately
            self._load(cache)
        except InterruptedError:
            pass
        except Exception as e:
            if not self.isInterruptionRequested():
                self.error.emit(str(e))

    def _load(self, cache):
        known = self._known_versions()
        self.scope = self.scope or known[0]
        scopes = _read_json(_scopes_file(), {}) if cache else {}
        saved = scopes.get(self.scope) or {}
        full = self.force_refresh or saved.get("format") != ENTRY_FORMAT or time.time() - saved["full"] > FULL_REFRESH_DAYS * 86400
        ids, near = (set(), set()) if full else (set(saved["ids"]), set(saved["near"]))
        newest, fresh = "", []
        # The whole line (every 5.0.x) in one list, sorted here into what is listed for this version and what is not.
        # shortcut: the Forge sends a mod's latest 6 releases, so one whose only fitting release is older counts as near
        # until its page is opened, which asks for exactly this version.
        url = LIST_URL if self.scope == ALL else f"{LIST_URL}&filter[spt_version]=~{'.'.join(map(str, parse_version_tuple(self.scope)[:2]))}.0"
        for items, total in self._pages(url):
            entries = [e for e in (api_entry(m, known) for m in items) if e]
            fresh += entries
            page_ids = {mod_id_from_link(e["link"]) for e in entries}
            ids |= page_ids if self.scope == ALL else {m["id"] for m in items if any(_listed_for(r, [self.scope]) == [self.scope] for r in m.get("versions") or ())} & page_ids
            near = (near | page_ids) - ids
            newest = max([newest, *(m.get("updated_at") or "" for m in items)])
            if full:
                self.page.emit(merge_catalog(cache, fresh), (set(ids), set(near)), total or 0)
            elif not items or (items[-1].get("updated_at") or "") < saved["newest"]:
                break  # the rest was not updated since the last time
        if not ids and not near:
            raise ValueError("the Forge sent an empty list")  # a hiccup: never saved as the answer
        searched = scopes.setdefault("searched", {})
        merged = merge_catalog(cache, fresh)
        try:
            extra = self._look_up_installed(merged, ids | near, searched)
        except InterruptedError:
            raise
        except Exception:  # the list itself is complete: keep it, and ask about these the next time
            extra = []
        merged = merge_catalog(merged, [e for e in (api_entry(m, known) for m in extra) if e])
        if self.isInterruptionRequested():
            return
        scopes[self.scope] = {"ids": sorted(ids), "near": sorted(near), "newest": newest or saved.get("newest", ""), "full": time.time() if full else saved["full"], "format": ENTRY_FORMAT}
        if merged != cache:
            _write_json(paths.CATALOG_CACHE_FILE, merged)
        _write_json(_scopes_file(), scopes)
        self.fetched.emit(merged)


class ForgeQueryThread(QThread):
    """Run `fn(stop)` (a forgecompat call) off the UI thread and emit its result; None if it failed or was stopped."""

    done = Signal(object)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        this_thread.stop = self.isInterruptionRequested
        try:
            result = self.fn(self.isInterruptionRequested)
        except Exception:
            result = None
        if not self.isInterruptionRequested():  # the window is closing: nobody is listening
            self.done.emit(result)
