#!/usr/bin/env python3
"""SPT Stash — background QThread workers for catalog fetch & dependency scrape."""

import html
import json
import re
import time

from PySide6.QtCore import QThread, Signal

from .. import paths
from ..version import is_version_newer
from .dependencies import fetch_mod_dependencies_sync
from .forgecompat import mod_id_from_link
from .http import urlopen_retry, urlopen_with_certs

LISTING_URL = "https://sp-mod.com/mods?perPage=50&page={page}"
PAGE_DELAY = 0.4  # seconds between pages of a full fetch, so a big catalog doesn't trip sp-mod.com's rate limit
SYNC_SAFETY_PAGES = 300  # runaway guard only; the sync normally stops after a page or two
FULL_REFRESH_DAYS = 14  # background full re-fetch interval (catches deleted mods and refreshed counts)


def parse_listing(raw_html):
    """Catalog entries from one sp-mod.com /mods page, newest-first as the site lists them."""
    entries, seen = [], set()
    for b in raw_html.split('href="https://sp-mod.com/mod/')[1:]:
        m_link = re.search(r"^(\d+/[a-zA-Z0-9\-_]+)", b)
        if not m_link or m_link.group(1) in seen:
            continue
        seen.add(m_link.group(1))
        full_link = f"https://sp-mod.com/mod/{m_link.group(1)}"

        m_title = re.search(r'<span class="group-hover:underline">\s*(.*?)\s*</span>', b, re.DOTALL)
        title = (
            html.unescape(m_title.group(1).strip())
            if m_title
            else m_link.group(1).split("/")[-1].replace("-", " ").title()
        )
        m_ver = re.search(r'<span class="text-nowrap font-light text-gray-400">\s*(.*?)\s*</span>', b, re.DOTALL)
        ver = m_ver.group(1).strip() if m_ver else ""
        m_creator = re.search(r"Created by\s+([^<\n]+)", b)
        creator = m_creator.group(1).strip() if m_creator else "Community"
        m_spt = re.search(r"badge-version[^>]*>\s*(SPT[^<\n]+)\s*</p>", b)
        spt_ver = m_spt.group(1).strip() if m_spt else ""
        m_desc = re.search(r'<p class="@lg:block hidden text-gray-300">\s*(.*?)\s*</p>', b, re.DOTALL)
        desc = html.unescape(m_desc.group(1).strip()) if m_desc else ""
        m_img = re.search(r"<img[^>]+src=[\"'](https://files\.sp-mod\.com/mods/[^\"']+)[\"']", b)
        img_url = m_img.group(1) if m_img else ""
        img_html = (
            f"<div style='margin-bottom:12px;'><img src='{img_url}' style='max-width:240px; border-radius:8px;'/></div>"
            if img_url
            else ""
        )
        m_dl = re.search(r"title=[\"']([0-9,]+)\s+Downloads[\"']", b, re.I)
        m_end = re.search(r"title=[\"']([0-9,]+)\s+Endorsements[\"']", b, re.I)
        dl_url = f"https://sp-mod.com/mod/download/{m_link.group(1)}" + (f"/{ver}" if ver else "")

        entries.append(
            {
                "title": title,
                "link": full_link,
                "download_url": dl_url,
                "creator": creator,
                "version": ver,
                "spt_version": spt_ver,
                "image_url": img_url,
                "downloads": int(m_dl.group(1).replace(",", "")) if m_dl else 0,
                "endorsements": int(m_end.group(1).replace(",", "")) if m_end else 0,
                "category": "Other",
                "description": (
                    f"{img_html}<h2>{title} <span style='font-size:14px; color:#89b4fa;'>v{ver}</span></h2>"
                    f"<p><b>Created by:</b> {creator} | <b>Target:</b> {spt_ver}</p><hr/><p>{desc}</p>"
                    f"<p><a href='{full_link}'>Click here to open mod download page on sp-mod.com</a></p>"
                ),
                "date": "",
            }
        )
    return entries


def _mod_key(link):
    """What makes two catalog entries the same mod: the Forge's mod id (the slug after it changes when a mod is renamed)."""
    return mod_id_from_link(link) or link


def dedupe_catalog(mods):
    """One entry per mod id. A rename leaves the old entry beside the new one in a catalog keyed by link; keep the one
    with the newest version, and the earlier one in the list on a tie (new entries are put first)."""
    best = {}
    for i, m in enumerate(mods):
        k = _mod_key(m["link"])
        if k not in best or is_version_newer(m.get("version", ""), mods[best[k]].get("version", "")):
            best[k] = i
    keep = set(best.values())
    return [m for i, m in enumerate(mods) if i in keep]


def merge_catalog(cache, fresh):
    """Merge fresh listing entries into the cache: new mods go first, changed ones (version, SPT, or a renamed page)
    replace in place.

    Returns (merged_list, number_new, number_changed).
    """
    index = {_mod_key(m["link"]): i for i, m in enumerate(cache)}
    merged, new, changed = list(cache), [], 0
    for entry in fresh:
        i = index.get(_mod_key(entry["link"]))
        if i is None:
            new.append(entry)
        elif any(merged[i].get(f) != entry.get(f) for f in ("version", "spt_version", "link", "title")):
            merged[i] = entry
            changed += 1
    return new + merged, len(new), changed


class RSSFetcherThread(QThread):
    """Load the sp-mod.com catalog: cache first, then a cheap incremental sync; a full fetch only when needed."""

    fetched = Signal(list)
    progress = Signal(str)
    error = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.force_refresh = False

    def _page(self, url):
        # Short timeout and a stop hook: closing the window asks this thread to finish (requestInterruption) and
        # waits for it. terminate() on a thread that is mid-Python can deadlock the whole process.
        return urlopen_retry(url, timeout=5, stop=self.isInterruptionRequested).read().decode("utf-8")

    def _full_fetch(self):
        """Every page, with a pause between them. Returns the list, or None if it could not finish."""
        mods, seen = [], set()
        for page in range(1, 400):  # safety cap only; the loop ends on the first short/empty page
            if self.isInterruptionRequested():
                return None
            try:
                entries = parse_listing(self._page(LISTING_URL.format(page=page)))
            except Exception as e:
                self.error.emit(f"Catalog fetch failed on page {page}: {e}")
                return None
            if not entries:
                return mods
            mods += [e for e in entries if e["link"] not in seen]
            seen.update(e["link"] for e in entries)
            self.progress.emit(f"Updating online catalog... ({len(mods)} mods found)")
            if len(entries) < 50:
                return mods
            time.sleep(PAGE_DELAY)
        return mods

    def _sync(self, cache):
        """Bring a cached catalog up to date. Returns (merged, changed), or None -> do a full fetch.

        New mods: walk the newest-first listing until a page contains a mod we already have, so a few days
        stale costs ~2 requests and weeks stale costs a few more, never more than a full fetch. Version bumps:
        walk ?order=updated until two clean pages in a row (a page of description-only edits can precede a bump).
        Returns None only if the site's ordering looks wrong, so we never silently miss mods.
        """
        known = {_mod_key(m["link"]) for m in cache}
        merged, changed_any = list(cache), False
        for page in range(1, SYNC_SAFETY_PAGES + 1):
            if self.isInterruptionRequested():
                return merged, changed_any
            entries = parse_listing(self._page(LISTING_URL.format(page=page)))
            if not entries:
                break  # ran off the end of the catalog
            ids = [int(re.search(r"/mod/(\d+)/", e["link"]).group(1)) for e in entries]
            if ids != sorted(ids, reverse=True):
                return None
            merged, n_new, n_changed = merge_catalog(merged, entries)
            changed_any |= bool(n_new or n_changed)
            if any(_mod_key(e["link"]) in known for e in entries):
                break  # reached mods we already have; everything older is cached
            time.sleep(PAGE_DELAY)
        clean = 0
        for page in range(1, SYNC_SAFETY_PAGES + 1):
            if self.isInterruptionRequested():
                return merged, changed_any
            time.sleep(PAGE_DELAY)
            entries = parse_listing(self._page(LISTING_URL.format(page=page) + "&order=updated"))
            if not entries:
                break
            merged, n_new, n_changed = merge_catalog(merged, entries)
            changed_any |= bool(n_new or n_changed)
            clean = 0 if (n_new or n_changed) else clean + 1
            if clean == 2:
                break
        return merged, changed_any

    def _full_refresh_due(self):
        stamp = paths.CATALOG_CACHE_FILE.with_suffix(".full")
        return not stamp.exists() or time.time() - stamp.stat().st_mtime > FULL_REFRESH_DAYS * 86400

    def run(self):
        try:
            cache = None
            if not self.force_refresh and paths.CATALOG_CACHE_FILE.exists():
                with open(paths.CATALOG_CACHE_FILE, encoding="utf-8") as f:
                    cache = json.load(f)
                if cache and len(dedupe_catalog(cache)) != len(cache):  # a catalog saved before renames were told apart
                    cache = dedupe_catalog(cache)
                    self._save(cache)

            if cache:
                self.progress.emit("Catalog loaded from cache, checking for new mods...")
                self.fetched.emit(cache)  # show the cached list immediately
                try:
                    result = self._sync(cache)
                except Exception:
                    result = None
                if self.isInterruptionRequested():
                    return
                if result is not None:
                    merged, changed = result
                    if changed:
                        self._save(merged)
                        self.fetched.emit(merged)
                    if not self._full_refresh_due():
                        return
                    self.progress.emit("Refreshing the full catalog in the background...")
                else:
                    self.progress.emit("Catalog changed too much since last time, doing a full refresh...")

            mods = self._full_fetch()
            if mods:  # never cache a truncated catalog
                self._save(mods)
                paths.CATALOG_CACHE_FILE.with_suffix(".full").touch()
                self.fetched.emit(mods)
        except Exception as e:
            self.error.emit(str(e))

    def _save(self, mods):
        with open(paths.CATALOG_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(mods, f, indent=2)


class ForgeQueryThread(QThread):
    """Run `fn(stop)` (a forgecompat call) off the UI thread and emit its result; None if it failed or was stopped."""

    done = Signal(object)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            result = self.fn(self.isInterruptionRequested)
        except Exception:
            result = None
        if not self.isInterruptionRequested():  # the window is closing: nobody is listening
            self.done.emit(result)


class DependencyFetcherThread(QThread):
    """Scrape one mod's dependency list off its sp-mod.com page."""

    fetched = Signal(dict, list)

    def __init__(self, mod_info, parent=None):
        super().__init__(parent)
        self.mod_info = mod_info

    def run(self):
        deps = fetch_mod_dependencies_sync(self.mod_info)
        self.fetched.emit(self.mod_info, deps)


class ModDetailFetcherThread(QThread):
    """Fetch and cache the full mod description from its sp-mod.com detail page."""

    fetched = Signal(str, str)  # mod_name, full_description_text
    error = Signal(str)

    def __init__(self, mod_name, parent=None):
        super().__init__(parent)
        self.mod_name = mod_name

    def run(self):
        try:
            from .matching import find_best_catalog_match_global

            matched = find_best_catalog_match_global(self.mod_name)
            if not matched or not matched.get("link"):
                self.fetched.emit(self.mod_name, "")
                return

            slug = matched["link"].rstrip("/").split("/")[-1]
            detail_dir = paths.CACHE_DIR / "mod_details"
            detail_dir.mkdir(parents=True, exist_ok=True)
            cache_file = detail_dir / f"{slug}.json"

            if cache_file.exists():
                data = json.loads(cache_file.read_text())
                self.fetched.emit(self.mod_name, data.get("description", ""))
                return

            with urlopen_with_certs(matched["link"], timeout=15) as resp:
                page = resp.read().decode("utf-8")

            m = re.search(
                r'<meta\s+name="description"\s+content="([^"]+)"', page, re.IGNORECASE
            )
            full = html.unescape(m.group(1)) if m else ""
            full = re.sub(r"^The details for .*? on The Forge\.\s*", "", full)

            cache_file.write_text(
                json.dumps({"description": full, "link": matched["link"]}, indent=2)
            )
            self.fetched.emit(self.mod_name, full)
        except Exception as e:
            self.error.emit(str(e))
