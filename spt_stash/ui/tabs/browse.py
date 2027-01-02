#!/usr/bin/env python3
"""SPT Stash — Browse sp-mod.com Forge Catalog tab."""

import html
import re

from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ... import config, paths
from ...catalog.dependencies import check_dep_status, fetch_mod_dependencies_sync, fetch_needed_by
from ...catalog.forgecompat import (
    build_for,
    compatible_mod_ids,
    compatible_releases,
    forge_version,
    last_releases,
    mod_id_from_link,
)
from ...catalog.matching import source_link
from ...catalog.workers import ALL, CatalogThread, ForgeQueryThread, near_ids, scope_ids, spt_versions
from ...staging.links import create_relative_symlink
from ...staging.workers import ModDownloaderThread, ModInstallerThread
from ...system.hardware import detect_installed_spt_version
from ...version import same_spt_line, spt_compatible
from ..dialogs import StageInstallDialog
from ..greed import offer_setup
from ..theme import ACCENT, BG, BORDER, DANGER, SUCCESS, SURFACE, SURFACE_2, TEXT, TEXT_MUTED, WARNING
from ..widgets import DetailBrowser, ModItemDelegate, SearchField, ThemedComboBox, WrapLabel, _nav_pixmap


def setup_browse_tab(self):
    layout = QVBoxLayout(self.tab_browse)
    layout.setContentsMargins(20, 16, 20, 16)
    layout.setSpacing(12)

    filter_layout = QHBoxLayout()
    filter_layout.setSpacing(8)

    self.browse_search = SearchField(width=260, placeholder="Search online mods...")
    self.browse_search.textChanged.connect(self.filter_remote_mods)
    filter_layout.addWidget(self.browse_search)

    self.combo_category = ThemedComboBox()
    self.combo_category.addItem("All Categories")
    self.combo_category.currentTextChanged.connect(self.filter_remote_mods)
    filter_layout.addWidget(self.combo_category)

    self.combo_sort = ThemedComboBox()
    self.combo_sort.addItems(
        [
            "Sort: Newest",
            "Sort: Recently Updated",
            "Sort: Most Downloaded",
            "Sort: Most Favorited",
            "Sort: Most Endorsed",
        ]
    )
    self.combo_sort.currentTextChanged.connect(self.filter_remote_mods)
    filter_layout.addWidget(self.combo_sort)

    self.combo_version = ThemedComboBox()
    self.combo_version.setToolTip("Which SPT version to list mods for. The first time, another version is downloaded from the Forge")
    self.combo_version.currentIndexChanged.connect(lambda _: _on_version_chosen(self))
    filter_layout.addWidget(self.combo_version)

    btn_fetch = QPushButton("Refresh")
    btn_fetch.setIcon(QIcon(_nav_pixmap("refresh", size=14, color=TEXT_MUTED)))
    btn_fetch.setIconSize(QSize(14, 14))
    btn_fetch.setProperty("role", "ghost")
    btn_fetch.setProperty("size", "sm")
    btn_fetch.setToolTip("Download this list from the Forge again")
    btn_fetch.clicked.connect(lambda: self.fetch_remote_mods(force_refresh=True))
    filter_layout.addWidget(btn_fetch)

    layout.addLayout(filter_layout)

    self.load_banner = QFrame()
    self.load_banner.setObjectName("loadBanner")
    self.load_banner.setStyleSheet(f"QFrame#loadBanner {{ background-color: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; }}")
    banner_layout = QHBoxLayout(self.load_banner)
    banner_layout.setContentsMargins(14, 8, 10, 8)
    self.lbl_load = QLabel()
    self.lbl_load.setWordWrap(True)
    self.lbl_load.setTextFormat(Qt.RichText)
    self.lbl_load.setStyleSheet(f"background: transparent; color: {TEXT_MUTED}; font-size: 12px;")
    banner_layout.addWidget(self.lbl_load, 1)
    self.btn_cancel_load = QPushButton("Cancel")
    self.btn_cancel_load.setProperty("role", "ghost")
    self.btn_cancel_load.setProperty("size", "sm")
    self.btn_cancel_load.clicked.connect(lambda: _cancel_load(self))
    banner_layout.addWidget(self.btn_cancel_load)
    self.load_banner.hide()
    layout.addWidget(self.load_banner)

    splitter = QSplitter(Qt.Horizontal)
    splitter.setStyleSheet(f"QSplitter::handle {{ background-color: {BORDER}; width: 1px; }}")

    self.shown_mods, self.shown_near = [], {}  # what list_remote shows, and the label of each mod listed for another 5.0.x
    self.list_remote = QListWidget()
    self.list_remote.setSpacing(4)
    self.list_remote.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    self.list_remote.setItemDelegate(ModItemDelegate(self.list_remote))
    self.list_remote.viewport().setMouseTracking(True)  # the hover highlight needs it
    self.list_remote.itemSelectionChanged.connect(self.on_remote_mod_selected)
    left_widget = QWidget()
    left_layout = QVBoxLayout(left_widget)
    left_layout.setContentsMargins(0, 0, 0, 0)
    left_layout.addWidget(self.list_remote)
    self.no_match = QWidget()
    no_match_layout = QVBoxLayout(self.no_match)
    no_match_layout.setContentsMargins(16, 24, 16, 16)
    no_match_layout.setSpacing(12)
    self.lbl_no_match = QLabel()
    self.lbl_no_match.setTextFormat(Qt.PlainText)
    self.lbl_no_match.setWordWrap(True)
    self.lbl_no_match.setAlignment(Qt.AlignCenter)
    self.lbl_no_match.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
    no_match_layout.addWidget(self.lbl_no_match)
    self.btn_all_versions = QPushButton("Search all versions (bigger download)")
    self.btn_all_versions.setProperty("role", "ghost")
    self.btn_all_versions.setProperty("size", "sm")
    self.btn_all_versions.clicked.connect(lambda: self.combo_version.setCurrentIndex(self.combo_version.findData(ALL)))
    no_match_layout.addWidget(self.btn_all_versions, 0, Qt.AlignHCenter)
    no_match_layout.addStretch(1)
    self.no_match.hide()
    left_layout.addWidget(self.no_match)
    left_layout.addWidget(_bulk_bar(self))
    splitter.addWidget(left_widget)

    right_widget = QWidget()
    right_layout = QVBoxLayout(right_widget)
    right_layout.setContentsMargins(12, 0, 0, 0)
    right_layout.setSpacing(10)

    # Selected mod action card (always visible at top)
    self.detail_action_card = QFrame()
    self.detail_action_card.setStyleSheet(f"""
        QFrame {{
            background-color: {SURFACE};
            border: 1px solid {BORDER};
            border-radius: 10px;
            padding: 12px 14px;
        }}
        QFrame QLabel {{
            background: transparent;
            border: none;
        }}
    """)
    action_layout = QHBoxLayout(self.detail_action_card)
    action_layout.setContentsMargins(10, 6, 10, 6)
    action_layout.setSpacing(10)

    self.lbl_detail_title = WrapLabel("No mod selected")
    self.lbl_detail_title.setTextFormat(Qt.RichText)
    self.lbl_detail_title.setStyleSheet(f"color: {TEXT}; font-size: 13px; padding: 4px 0;")
    action_layout.addWidget(self.lbl_detail_title, 1)

    self.btn_download_mod = QPushButton("Install")
    self.btn_download_mod.setIcon(QIcon(_nav_pixmap("install", size=14, color=BG)))
    self.btn_download_mod.setIconSize(QSize(14, 14))
    self.btn_download_mod.setProperty("role", "success")
    self.btn_download_mod.setProperty("size", "sm")
    self.btn_download_mod.clicked.connect(self.start_mod_download)
    self.btn_download_mod.setEnabled(False)
    action_layout.addWidget(self.btn_download_mod)

    self.btn_open_web = QPushButton("Open Page")
    self.btn_open_web.setIcon(QIcon(_nav_pixmap("external", size=14, color=TEXT_MUTED)))
    self.btn_open_web.setIconSize(QSize(14, 14))
    self.btn_open_web.setProperty("role", "ghost")
    self.btn_open_web.setProperty("size", "sm")
    self.btn_open_web.clicked.connect(self.open_mod_in_browser)
    self.btn_open_web.setEnabled(False)
    action_layout.addWidget(self.btn_open_web)

    self.detail_action_card.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
    self.detail_action_card.setVisible(False)
    right_layout.addWidget(self.detail_action_card)

    self.web_detail = DetailBrowser()
    self.web_detail.setOpenExternalLinks(True)
    self.web_detail.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)  # Qt rounds the tile widths up to 1px too wide
    self.web_detail.setStyleSheet(
        f"background-color: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; color: {TEXT}; padding: 12px;"
    )
    right_layout.addWidget(self.web_detail)

    right_widget.setMinimumWidth(480)  # narrower than this the title and the tiles break up
    splitter.addWidget(right_widget)
    splitter.setCollapsible(1, False)
    splitter.setSizes([430, 570])

    layout.addWidget(splitter, 1)  # the message above it takes only what its text needs

    self.near_ids = set()
    self.scope_ids, self.first_load = None, False  # the ids of the list shown; whether that list is still being loaded for the first time
    self.previous_choice = None  # the version to go back to when a first load is canceled
    self.set_installed_spt_ver(detect_installed_spt_version())
    self.fetch_remote_mods(force_refresh=False)


def _bulk_bar(self):
    """Under the list: pick several mods and download them in one go."""
    self.picking, self.picked = False, {}  # picked: {link: mod}, kept while you search or filter
    self.dep_bulk = False

    def button(text, role, slot, tip=""):
        b = QPushButton(text)
        b.setProperty("role", role)
        b.setProperty("size", "sm")
        b.setToolTip(tip)
        b.clicked.connect(slot)
        return b

    bar = QWidget()
    rows = QVBoxLayout(bar)
    rows.setContentsMargins(4, 8, 4, 0)
    rows.setSpacing(8)
    self.btn_pick = button("Select several", "ghost", lambda: _set_picking(self, not self.picking), "Pick mods to download together")
    self.btn_pick_all = button("Select all", "ghost", lambda: _pick_all(self), "Every mod in the list that is marked for your SPT and not in your stash yet")
    self.btn_pick_none = button("Clear", "ghost", lambda: _clear_picks(self))
    self.lbl_picked = QLabel()
    self.lbl_picked.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 12px;")
    self.btn_pick_stash = button("Download only", "ghost", lambda: _bulk_download(self, False), "Put them in your stash, turned off")
    self.btn_pick_enable = button("Download and enable", "success", lambda: _bulk_download(self, True), "Put them in your stash and turn them on")
    self.btn_pick_stop = button("Stop", "danger", lambda: _bulk_stop(self), "Finish the current mod, then stop")
    for widgets in ((self.btn_pick, self.btn_pick_all, self.btn_pick_none), (self.lbl_picked, self.btn_pick_stash, self.btn_pick_enable, self.btn_pick_stop)):
        row = QHBoxLayout()
        row.setSpacing(8)
        for x in widgets:
            row.addWidget(x, 1 if x is self.lbl_picked else 0)
        if widgets[0] is self.btn_pick:
            row.addStretch(1)
        rows.addLayout(row)
    _show_picks(self)
    return bar


def _set_picking(self, on):
    """Clicks tick mods instead of opening them, and nothing is asked from the Forge while they do."""
    self.picking = on
    self.picked = {}
    self.list_remote.blockSignals(True)
    self.list_remote.clearSelection()
    self.list_remote.setSelectionMode(QAbstractItemView.MultiSelection if on else QAbstractItemView.SingleSelection)
    self.list_remote.blockSignals(False)
    self.install_lookup = None
    self.on_remote_mod_selected()
    _show_picks(self)


def _mark_picked(self):
    """Tick the rows of what is picked, after either changed."""
    self.list_remote.blockSignals(True)
    for i in range(self.list_remote.count()):
        item = self.list_remote.item(i)
        item.setSelected(item.data(Qt.UserRole).get("link") in self.picked)
    self.list_remote.blockSignals(False)
    _show_picks(self)


def _read_picks(self):
    for i in range(self.list_remote.count()):
        item = self.list_remote.item(i)
        mod = item.data(Qt.UserRole)
        if item.isSelected():
            self.picked[mod["link"]] = mod
        else:
            self.picked.pop(mod["link"], None)
    _show_picks(self)


def _in_stash(mod):
    return check_dep_status(mod.get("title", ""), mod.get("link"))[0] != "MISSING"


def _pick_all(self):
    self.picked.update({m["link"]: m for m in self.shown_mods if m["link"] not in self.shown_near and not _in_stash(m)})
    _mark_picked(self)


def _clear_picks(self):
    self.picked = {}
    _mark_picked(self)


def _show_picks(self):
    n, running = len(self.picked), self.dep_bulk
    for x in (self.btn_pick_all, self.btn_pick_none, self.lbl_picked, self.btn_pick_stash, self.btn_pick_enable):
        x.setVisible(self.picking)
    self.btn_pick_stop.setVisible(running)
    self.lbl_picked.setVisible(self.picking or running)
    for x in (self.btn_pick_stash, self.btn_pick_enable):
        x.setVisible(self.picking and not running)
        x.setEnabled(bool(n) and not getattr(self, "installing", None))
    self.btn_pick.setText("Done" if self.picking else "Select several")
    self.lbl_picked.setText("Downloading..." if running else f"{n:,} selected")
    if not self.picking:
        return
    self.detail_action_card.setVisible(False)
    names = "".join(f"<div>{html.escape(m['title'])}</div>" for m in list(self.picked.values())[:200])
    more = f"<div>and {n - 200:,} more</div>" if n > 200 else ""
    self.web_detail.setHtml(
        f"<div style='color:{TEXT}; font-weight:600;'>{n:,} selected</div><div style='color:{TEXT_MUTED};'>"
        + (names + more if n else "Click the mods you want. Your selection stays while you search or filter.")
        + "</div>"
    )


def _bulk_download(self, enable):
    """Download every picked mod and what they need: one request about their dependencies, then one question, then the queue."""
    if getattr(self, "installing", None):
        self.toast.info("Another install is still running. Try again when it is done")
        return
    ver, mods, have, other = forge_version(getattr(self, "installed_spt_ver", None)), [], 0, 0
    for mod in self.picked.values():
        if _in_stash(mod):
            have += 1
        elif not ver or _spt_mismatch(self, mod):
            other += 1
        elif ver in (mod.get("spt_versions") or ()):
            mods.append(dict(mod, resolved=True))  # its newest release fits: no need to ask the Forge which one does
        else:
            mods.append(mod)
    skipped = []
    if have:
        skipped.append(f"{have} already in your stash")
    if other:
        skipped.append(f"{other} not marked for SPT {ver}" if ver else f"{other} because your SPT version is unknown")
    skipped = f"Skipped: {', '.join(skipped)}." if skipped else ""
    if not mods:
        QMessageBox.information(self, "Nothing to Download", skipped)
        return
    _install_busy(self, "Checking dependencies...")
    _show_picks(self)
    self.show_download_progress("Checking what these mods need...")
    pairs = [(mod_id_from_link(m["link"]), m.get("version")) for m in mods]
    run_forge(self, lambda stop: fetch_needed_by(pairs, ver), lambda needed: _confirm_bulk(self, mods, needed, enable, skipped))


def _confirm_bulk(self, mods, needed, enable, skipped):
    self.hide_download_progress()
    _install_idle(self)
    picked = {mod_id_from_link(m["link"]) for m in mods}
    needed = {i: d for i, d in (needed or {}).items() if i not in picked} if needed is not None else None
    extra = [d for d in (needed or {}).values() if d["status"] == "MISSING"]
    off = [d for d in (needed or {}).values() if d["status"] == "STAGED_DISABLED"] if enable else []

    def names(deps):
        return html.escape(", ".join(d["title"] for d in deps[:10])) + (f" and {len(deps) - 10} more" if len(deps) > 10 else "")

    what = f"Download <b>{len(mods):,} mod{'s' if len(mods) != 1 else ''}</b> and turn them on?" if enable else (
        f"Download <b>{len(mods):,} mod{'s' if len(mods) != 1 else ''}</b> to your stash? They stay off until you enable them.")
    parts = [what]
    if extra:
        parts.append(f"They also need these, which are downloaded too: {names(extra)}.")
    if off:
        parts.append(f"They need these from your stash, which are turned on too: {names(off)}.")
    if needed is None:
        parts.append("The Forge didn't say what they need. Run Audit Dependencies afterwards.")
    if skipped:
        parts.append(skipped)
    parts.append("They are downloaded one at a time, so the Forge doesn't block you. You can stop at any time.")
    reply = QMessageBox.question(self, "Download Selected Mods?", "<br><br>".join(parts), QMessageBox.Yes | QMessageBox.No)
    if reply != QMessageBox.Yes:
        _show_picks(self)
        return
    for d in off:
        staged = d["path"]
        create_relative_symlink(staged, (paths.SERVER_MODS_DIR if staged.parent == paths.STAGED_SERVER else paths.CLIENT_MODS_DIR) / staged.name)
    self.dep_bulk = True
    self.start_dependency_queue_download(extra + mods, None, enable=enable)
    _show_picks(self)


def _bulk_stop(self):
    self.dep_left = len(self.dep_queue)
    self.dep_queue = []
    self.btn_pick_stop.setVisible(False)
    self.lbl_picked.setText("Stopping...")


def set_installed_spt_ver(self, ver, refresh=True):
    """Remember the installed SPT version (None = unreadable), relabel the Browse dropdown and load that version's list.

    The Installed tab's update badges follow it; pass refresh=False when the caller reloads that tab right after."""
    self.installed_spt_ver = ver
    self.show_spt_update()
    _fill_versions(self)
    self.forge_ids = scope_ids(forge_version(ver))  # the Forge's exact list for this version; until it arrives the badge rule filters
    if hasattr(self, "rss_thread") and _browse_scope(self) != self.loading_scope:
        self.previous_choice = None
        self.fetch_remote_mods()
    # While the same list is being loaded (or is about to be, at startup), it brings the ids: don't read it twice.
    loading = not hasattr(self, "rss_thread") or self.rss_thread.isRunning()
    if not (loading and _browse_scope(self) == forge_version(ver)):
        _look_up_ids(self)
    if hasattr(self, "remote_mods"):
        self.filter_remote_mods()
    if refresh and getattr(self, "all_installed_mods", None) and hasattr(self, "refresh_update_badges"):
        self.refresh_update_badges()  # which updates fit depends on the version


def run_forge(self, fn, on_done):
    """Run fn(stop) on a worker thread and call on_done(result) here on the UI thread (result None = Forge unknown)."""
    t = ForgeQueryThread(fn, self)
    self.__dict__.setdefault("forge_threads", set()).add(t)

    def gone():
        self.forge_threads.discard(t)
        t.deleteLater()

    t.done.connect(on_done)
    t.finished.connect(gone)  # also runs for a stopped lookup, which never emits done
    t.start()
    return t


def _look_up_ids(self):
    """Ask the Forge which mods work with the installed SPT, if that isn't known yet."""
    ver = self.installed_spt_ver
    if ver and self.forge_ids is None:
        run_forge(self, lambda stop: compatible_mod_ids(ver, stop=stop), lambda ids: _got_forge_ids(self, ver, ids))


def _got_forge_ids(self, ver, ids):
    if ids is None or ver != getattr(self, "installed_spt_ver", None):
        return  # unknown, or the version changed while asking
    self.forge_ids = ids
    if hasattr(self, "remote_mods") and _browse_scope(self) != ALL:
        self.filter_remote_mods()


def _browse_scope(self):
    """The SPT version Browse lists: '4.1.6', ALL, or None when yours is unknown and the Forge was never asked."""
    choice = self.combo_version.currentData()
    return choice or forge_version(getattr(self, "installed_spt_ver", None)) or next(iter(spt_versions()), None)


def _fill_versions(self):
    """Fill the version dropdown (yours first, then all of them, then each) and select what this profile had chosen."""
    mine, known = forge_version(getattr(self, "installed_spt_ver", None)), spt_versions()
    if mine:
        first = f"My SPT ({mine})"
    else:
        first = f"Newest SPT ({known[0]}), yours is unknown" if known else "Your SPT version is unknown"
    self.listed_versions = known
    items = [(first, ""), ("All versions (bigger download)", ALL)] + [(f"SPT {v}", v) for v in known if v != mine]
    chosen = config.load_config().get("browse_spt") or ""
    if chosen == mine:
        chosen = ""
    if chosen and chosen not in [v for _, v in items]:
        items.append((f"SPT {chosen}", chosen))  # chosen before; the Forge's own list is not here (yet)
    combo = self.combo_version
    combo.blockSignals(True)
    combo.clear()
    for text, value in items:
        combo.addItem(text, value)
    combo.setCurrentIndex([v for _, v in items].index(chosen))
    combo.blockSignals(False)


def _on_version_chosen(self):
    if not self.first_load:  # else what was shown before is still the one to go back to
        self.previous_choice = config.load_config().get("browse_spt") or ""
    _save_choice(self, self.combo_version.currentData())
    self.fetch_remote_mods()


def _save_choice(self, choice):
    cfg = config.load_config()
    cfg["browse_spt"] = choice
    config.save_config(cfg)


def _cancel_load(self):
    """Stop loading a list; one that was never here before is left again for the version shown before it."""
    self.rss_thread.dropped = True
    self.rss_thread.requestInterruption()
    self.show_activity()
    self.load_banner.hide()
    if self.first_load:
        _save_choice(self, self.previous_choice)
        self.previous_choice = None
        _fill_versions(self)
        self.fetch_remote_mods()


def _can_cancel(self):
    return not self.first_load or self.previous_choice is not None


def _show_load(self, title, line, cancel=False):
    self.lbl_load.setText(f"<b style='color:{TEXT};'>{title}</b><br/>{line}")
    self.btn_cancel_load.setVisible(cancel)
    self.load_banner.show()


def _on_catalog_page(self, mods, ids, total):
    """Another page of a list that is being loaded: show what there is so far and how far it is."""
    scope, count = _browse_scope(self), sum(map(len, ids))
    name = "every SPT version" if scope == ALL else f"SPT {html.escape(scope or '')}"
    if self.first_load:
        slow = "a few minutes" if total > 1500 else "a minute or two"
        line = (
            f"This can take {slow}. The Forge only sends 50 mods at a time and allows 50 requests a minute, so Stash paces "
            "itself to stay under that. You only have to wait for this once, and you can keep browsing while it loads."
        )
        self.scope_ids, self.near_ids = ids
    else:
        line = "Downloading the whole list again. You can keep browsing while it loads."
    _show_load(self, f"Loading mods for {name}", f"{line}<br/><b>{count:,} of {total:,} loaded</b>", _can_cancel(self))
    self.show_activity(f"Loading mods: {count:,} of {total:,}", count, total)
    self.on_remote_mods_fetched(mods, refresh=False)


def fetch_remote_mods(self, force_refresh=False):
    """Bring the list for the chosen SPT version up to date, showing what is saved of it at once."""
    old = getattr(self, "rss_thread", None)
    if old is not None and old.isRunning():
        old.dropped = True  # what it still had to say is about another list
        old.requestInterruption()
    else:
        old = None
    self.loading_scope = scope = _browse_scope(self)
    saved = scope_ids(scope)
    self.first_load = saved is None
    self.scope_ids, self.near_ids = None if scope == ALL else saved, near_ids(scope)
    if self.first_load and scope != ALL and scope != forge_version(self.installed_spt_ver):
        self.scope_ids = set()  # nothing yet: what is saved is for other versions
    self.load_banner.hide()
    if getattr(self, "remote_mods", None):
        self.filter_remote_mods()
    else:
        self.web_detail.setHtml(f"<h3 style='color:{TEXT_MUTED}; text-align:center; margin-top:40px;'>Loading catalog...</h3>")

    thread = self.rss_thread = CatalogThread(scope, self)
    thread.after = old
    thread.dropped = False
    thread.force_refresh = force_refresh
    thread.show_cache = not getattr(self, "remote_mods", None)

    def current(slot):
        return lambda *args: None if thread.dropped else slot(*args)

    def loaded(mods):
        self.load_banner.hide()
        self.on_remote_mods_fetched(mods)

    def failed(err):
        if self.first_load and not self.scope_ids:
            self.scope_ids = None  # the badge rule can still pick out some of what is saved
            self.filter_remote_mods()
        what = "You're seeing the list saved earlier." if self.remote_mods else "There is no saved list to show yet."
        advice = err if err.startswith(("The Forge ", "SPT Stash ")) else f"Check your connection, then press Refresh. ({err})"
        _show_load(self, "Couldn't refresh the mod list", f"{what} {html.escape(advice)}")
        if scope == forge_version(self.installed_spt_ver):
            _look_up_ids(self)  # a smaller request that can still tell which of the saved mods fit

    thread.fetched.connect(current(loaded))
    thread.page.connect(current(lambda mods, ids, total: _on_catalog_page(self, mods, ids, total)))
    def waiting(s):
        _show_load(self, "The Forge asked us to slow down", f"Carrying on in {s}s.", _can_cancel(self))
        self.show_activity(f"The Forge asked us to wait {s}s")

    thread.waiting.connect(current(waiting))
    thread.error.connect(current(failed))
    thread.finished.connect(current(self.show_activity))
    if getattr(self, "needs_timer", None):
        thread.finished.connect(current(lambda: self.needs_timer.start(1000)))  # the list brought source links: save them now
    thread.start()
    self.show_activity()


def on_remote_mods_fetched(self, items, refresh=True):
    self.remote_mods = items
    if self.listed_versions != spt_versions():
        _fill_versions(self)  # the Forge's list of versions arrived
        self.show_spt_update()
    scope = _browse_scope(self)
    saved = scope_ids(scope) if refresh else None
    if saved is not None:
        self.first_load = False
        self.loading_scope = scope
        self.scope_ids, self.near_ids = None if scope == ALL else saved, near_ids(scope)
        if scope == forge_version(self.installed_spt_ver):
            self.forge_ids = saved

    site_categories = [
        "Equipment",
        "Hideout",
        "Items",
        "Locales",
        "Locations",
        "Models",
        "Other",
        "Overhauls",
        "Quests",
        "Retextures",
        "Tools",
        "Traders",
        "Weapons",
    ]
    present_categories = set(m.get("category", "Other") for m in items)

    chosen = self.combo_category.currentText()
    self.combo_category.blockSignals(True)
    self.combo_category.clear()
    self.combo_category.addItem("All Categories")
    for c in site_categories:
        if c in present_categories:
            self.combo_category.addItem(c)
    for c in sorted(list(present_categories)):
        if c not in site_categories and c != "All Categories":
            self.combo_category.addItem(c)
    self.combo_category.setCurrentIndex(max(0, self.combo_category.findText(chosen)))
    self.combo_category.blockSignals(False)

    self.filter_remote_mods()
    if refresh and hasattr(self, "refresh_update_badges") and hasattr(self, "table_mods"):
        self.refresh_update_badges()  # a catalog that just synced may know newer releases


def filter_remote_mods(self):
    query = self.browse_search.text().lower().strip()
    cat = self.combo_category.currentText()
    sort_mode = self.combo_sort.currentText() if hasattr(self, "combo_sort") else "Sort: Newest"
    scope = _browse_scope(self)
    is_mine = scope == forge_version(getattr(self, "installed_spt_ver", None))
    ids = self.forge_ids if is_mine and self.forge_ids is not None else self.scope_ids
    partial = is_mine and self.first_load and self.forge_ids is None  # some of your list: the badge rule fills in the rest

    filtered, near = [], {}
    for mod in self.remote_mods:
        label = None
        if scope and scope != ALL:
            mod_id = mod_id_from_link(mod.get("link"))
            if ids is None or mod_id is None or (partial and mod_id not in ids):
                fits = mod_id not in self.near_ids and spt_compatible(scope, mod.get("spt_version", ""))
            else:
                fits = mod_id in ids
            if not fits:
                if mod_id not in self.near_ids:
                    continue
                listed = same_spt_line(mod.get("spt_all"), scope)
                label = f"Marked for {listed[-1] if listed else 'another patch of this SPT'}, may work"
        if cat != "All Categories" and mod["category"] != cat:
            continue
        if query and query not in mod["title"].lower() and query not in mod["creator"].lower():
            continue
        filtered.append(mod)
        if label:
            near[mod["link"]] = label

    # Apply sorting
    if sort_mode == "Sort: Most Downloaded":
        filtered.sort(key=lambda x: x.get("downloads", 0), reverse=True)
    elif sort_mode == "Sort: Most Endorsed":
        filtered.sort(key=lambda x: x.get("endorsements", 0), reverse=True)
    elif sort_mode == "Sort: Most Favorited":
        filtered.sort(key=lambda x: x.get("favorites", 0), reverse=True)
    elif sort_mode == "Sort: Recently Updated":
        filtered.sort(key=lambda x: x.get("updated", ""), reverse=True)
    else:
        filtered.sort(key=lambda x: x.get("date", ""), reverse=True)  # stable: without dates the catalog's order stays

    filtered.sort(key=lambda x: x.get("link") in near)  # stable: what is listed for this version comes first

    searching = bool(query) or cat != "All Categories"
    self.no_match.setVisible(searching and not filtered and bool(self.remote_mods) and not self.first_load)
    self.list_remote.setVisible(self.no_match.isHidden())
    if not filtered:
        what = f'No mods match "{self.browse_search.text().strip()}"' if query else "No mods"
        self.lbl_no_match.setText(what + (f" in {cat}" if cat != "All Categories" else "") + (f" for SPT {scope}." if scope and scope != ALL else "."))
        self.btn_all_versions.setVisible(scope != ALL)

    if filtered and self.list_remote.count() == len(filtered) and (filtered, near) == (self.shown_mods, self.shown_near):
        self.list_remote.viewport().update()  # same mods: only their installed state may differ
        if self.picking:
            _mark_picked(self)
        return
    self.shown_mods, self.shown_near = filtered, near
    selected = [i.data(Qt.UserRole) for i in self.list_remote.selectedItems()]
    self.list_remote.blockSignals(True)
    self.list_remote.clear()
    kept = None
    for mod in filtered:
        item = QListWidgetItem()
        item.setData(Qt.UserRole, mod)
        item.setData(Qt.UserRole + 1, near.get(mod.get("link")))
        self.list_remote.addItem(item)
        if selected and mod.get("link") == selected[0].get("link"):
            kept = item
    if self.picking:
        self.list_remote.blockSignals(False)
        _mark_picked(self)
        return
    if kept:
        self.list_remote.setCurrentItem(kept)
        self.list_remote.scrollToItem(kept)
    self.list_remote.blockSignals(False)
    if kept:
        if kept.data(Qt.UserRole).get("version") != selected[0].get("version"):
            self.on_remote_mod_selected()  # a catalog sync brought a newer release of it
        return

    # Reset detail pane to empty state when the selected mod is no longer listed.
    self.on_remote_mod_selected()
    title, line = "No mod selected", "Select a mod from the list to view details, dependencies, and install options."
    if scope and scope != ALL and self.remote_mods and not filtered and not query and cat == "All Categories":
        title, line = "Loading...", f"Getting the mods for SPT {html.escape(scope)} from the Forge."
        if not (self.first_load and self.scope_ids is not None and not self.scope_ids):
            title, line = "Nothing to show", f"No mods are listed for SPT {html.escape(scope)} yet. Pick another SPT version above to see more."
    self.web_detail.setHtml(f"""
        <div style='color:{TEXT_MUTED}; text-align:center; padding:48px 24px; font-size:14px;'>
            <div style='font-size:28px; margin-bottom:12px;'></div>
            <div style='color:{TEXT}; font-weight:600; margin-bottom:8px;'>{title}</div>
            <div>{line}</div>
        </div>
    """)


def _your_release_row(self, mod):
    """A row naming the release you would get when it is not the one this page shows (the page shows the newest)."""
    rel = last_releases(mod_id_from_link(mod.get("link")), getattr(self, "installed_spt_ver", None))
    if not rel or str(rel[0]["version"]) == str(mod.get("version")):
        return ""
    text = f"v{html.escape(str(rel[0]['version']))} is the newest release for SPT {html.escape(str(forge_version(self.installed_spt_ver)))} (v{html.escape(str(mod.get('version', '')))} is listed for {html.escape(str(mod.get('spt_version', '')))})"
    return _bar_row(ACCENT, f"<b style='color:{TEXT};'>For your SPT:</b> {text}")


def near_yours(self, mod):
    """The patches of your SPT line this mod is listed for (['5.0.0'] when you have 5.0.1), or [] when yours is listed too."""
    mine, mod_id, listed = forge_version(getattr(self, "installed_spt_ver", None)), mod_id_from_link(mod.get("link")), mod.get("spt_all") or []
    if not mine or mine in listed or mod_id in (getattr(self, "forge_ids", None) or ()) or last_releases(mod_id, mine):
        return []
    return same_spt_line(listed, mine)


def _look_up_your_release(self, mod):
    """Ask the Forge, once, which release fits when this mod's page badge is not your SPT version, then redraw the card."""
    ver, mod_id = getattr(self, "installed_spt_ver", None), mod_id_from_link(mod.get("link"))
    badge = forge_version(mod.get("spt_version", ""))
    if not ver or mod_id is None or not badge or forge_version(ver) in (mod.get("spt_versions") or [badge]) or last_releases(mod_id, ver) is not None:
        return  # a release badged for exactly your SPT fits, and an answer we already hold needs no request

    def show(rel):
        if rel and (getattr(self, "current_selected_remote_mod", None) or {}).get("link") == mod.get("link"):  # still the selected one
            self.web_detail.setHtml(self.render_mod_detail_html(mod))
            if not getattr(self, "installing", None) and not getattr(self, "install_lookup", None):
                _install_idle(self)  # it does have a release for yours: no "anyway"

    run_forge(self, lambda stop: compatible_releases(mod_id, ver, stop=stop), show)


def _short_count(n):
    """1370307 -> '1.4M', 15797 -> '16k', 6744 -> '6,744'."""
    if n >= 999_500:
        return f"{n / 1e6:.1f}M"
    return f"{n / 1e3:.0f}k" if n >= 10_000 else f"{n:,}"


def _section(title):
    return f"<p style='margin:20px 0 4px 0; font-size:11px; font-weight:700; color:{TEXT_MUTED};'>{title}</p>"


def _bar_row(color, left, right=""):
    """A full-width row with a colored edge. Qt's rich text has no borders or radii on a div, so it is a table."""
    right_td = f"<td bgcolor='{SURFACE_2}' align='right' style='padding:9px 12px; font-size:12px; color:{color};'>{right}</td>" if right else ""
    return (
        f"<table width='100%' cellspacing='0' cellpadding='0' style='margin-top:6px;'><tr><td width='4' bgcolor='{color}'></td>"
        f"<td bgcolor='{SURFACE_2}' style='padding:9px 12px; color:{TEXT};'>{left}</td>{right_td}</tr></table>"
    )


def _stat_tiles(tiles):
    """[(value, label, color)] as a row of tiles, all the way across."""
    cells = []
    for value, label, color in tiles:
        width = " width='23%'" if len(cells) < len(tiles) - 1 else ""  # the last one takes what is left
        cells.append(
            f"<td bgcolor='{SURFACE_2}'{width} style='padding:10px 8px;'><span style='font-size:18px; font-weight:800; color:{color};'>{value}</span>"
            f"<br/><span style='font-size:11px; color:{TEXT_MUTED};'>{label}</span></td>"
        )
    row = "<td width='6'></td>".join(cells)
    return f"<table width='100%' cellspacing='0' cellpadding='0'><tr><td height='10'></td></tr><tr>{row}</tr></table>"


def _mod_header_html(mod):
    """Name, author and version for the bar above the page, which stays in view while the page scrolls."""
    title, cat = mod.get("title", "Mod"), mod.get("category") or "Other"
    byline = f"by <b style='color:{ACCENT};'>{html.escape(mod.get('creator', 'Community'))}</b>"
    if mod.get("version"):
        byline += f" &nbsp;·&nbsp; v{html.escape(str(mod['version']))}"
    if cat != "Other":
        byline += f" &nbsp;·&nbsp; {html.escape(cat)}"
    return (
        f"<span style='font-size:{20 if len(title) <= 40 else 16}px; font-weight:800; color:{TEXT};'>{html.escape(title)}</span>"
        f"<br/><span style='font-size:12px; color:{TEXT_MUTED};'>{byline}</span>"
    )


def _summary(mod):
    """The one-line summary out of a catalog description, which wraps it in a heading, an image and a link."""
    body = re.split(r"<hr\s*/?>", mod.get("description", ""), maxsplit=1)[-1]
    body = re.sub(r"<p[^>]*>\s*<a[^>]*sp-mod\.com[^>]*>.*?</a>\s*</p>", "", body, flags=re.DOTALL)
    return html.unescape(re.sub(r"<[^>]+>", "", body)).strip()


def render_mod_detail_html(self, mod):
    summary = _summary(mod)
    out = f"<p style='margin:0; font-size:17px; color:{TEXT};'>{html.escape(summary)}</p>" if summary else ""

    fika_status = mod.get("fika_status", "Unknown")
    if "Compatible" in fika_status or fika_status == "Yes":
        fika = ("Yes", "works with Fika", SUCCESS)
    elif "Incompatible" in fika_status or fika_status == "No":
        fika = ("No", "works with Fika", DANGER)
    else:
        fika = ("Unknown", "works with Fika", TEXT_MUTED)

    spt, mine = mod.get("spt_version", ""), getattr(self, "installed_spt_ver", None)
    # yours, in green, when a release is listed for it (the newest or an older one); otherwise what the newest one is for
    fits = bool(mine) and (forge_version(mine) in (mod.get("spt_versions") or [forge_version(spt)]) or bool(last_releases(mod_id_from_link(mod.get("link")), mine)))
    shown = forge_version(mine) if fits else spt.replace("SPT", "").strip()
    out += _stat_tiles(
        [
            (_short_count(mod.get("downloads", 0)), "downloads", TEXT),
            (_short_count(mod.get("endorsements", 0)), "endorsements", TEXT),
            (html.escape(shown) or "Unknown", "SPT version", SUCCESS if fits else TEXT),
            fika,
        ]
    )
    out += _your_release_row(self, mod)
    near = near_yours(self, mod)
    if near:
        out += _bar_row(WARNING, f"The author hasn't marked this for SPT {html.escape(forge_version(mine))}, only for {html.escape(', '.join(near))}. It may still work.")

    deps = mod.get("dependencies", [])
    if deps:
        out += _section(f"NEEDS {len(deps)} OTHER MOD{'S' if len(deps) != 1 else ''}")
        for d in deps:
            if d.get("status") == "ENABLED" or d.get("installed"):
                color, state = SUCCESS, "Installed"
            elif d.get("status") == "STAGED_DISABLED":
                color, state = WARNING, "Turned off, install turns it on"
            else:
                color, state = DANGER, "Missing, install adds it"
            out += _bar_row(color, f"<b>{html.escape(d['title'])}</b>", state)

    def link(url, text):
        return f"<a href='{html.escape(url)}'>{html.escape(text)}</a>"

    rows = []
    source = source_link(mod)
    if source:
        rows.append(("Source", link(source, re.sub(r"^https?://(www\.)?", "", source))))
        rows.append(("Forge", link(mod["link"], "Mod page")))  # the button opens the source
    if mod.get("license"):
        rows.append(("License", html.escape(mod["license"])))
    if mod.get("virustotal"):
        rows.append(("VirusTotal", link(mod["virustotal"], "View scan")))  # we never read the result, so no "clean"
    if mod.get("guid"):
        rows.append(("GUID", f"<span style='font-family:monospace; color:{TEXT_MUTED};'>{html.escape(mod['guid'])}</span>"))
    if rows:
        out += _section("DETAILS") + "<table cellspacing='0' cellpadding='3' style='font-size:12px;'>"
        out += "".join(f"<tr><td width='80' style='color:{TEXT_MUTED};'>{k}</td><td>{v}</td></tr>" for k, v in rows) + "</table>"
    if mod.get("about"):
        out += _section("ABOUT") + mod["about"]
    return out


def _install_busy(self, text):
    """A download or install is running: one at a time, so the button says so whichever mod is selected."""
    self.installing = text
    self.btn_download_mod.setEnabled(False)
    self.btn_download_mod.setText(text)


def _install_idle(self):
    """Nothing is installing: the button offers what fits the selected mod."""
    self.installing = None
    mod = getattr(self, "current_selected_remote_mod", None) or {}
    status, _ = check_dep_status(mod.get("title", ""), mod.get("link"))
    text, role = {"ENABLED": ("Disable", "danger"), "STAGED_DISABLED": ("Enable", "success")}.get(
        status, ("Install anyway" if near_yours(self, mod) else "Install", "success")
    )
    self.btn_download_mod.setEnabled(True)
    self.btn_download_mod.setText(text)
    self.btn_download_mod.setProperty("role", role)
    # Force stylesheet re-apply
    self.btn_download_mod.setStyleSheet(self.btn_download_mod.styleSheet())


def on_remote_mod_selected(self):
    if self.picking:
        _read_picks(self)
        return
    self.install_lookup = None  # an Install click still waiting for the Forge belongs to the old selection
    items = self.list_remote.selectedItems()
    if not items:
        self.btn_open_web.setEnabled(False)
        self.btn_download_mod.setEnabled(False)
        self.detail_action_card.setVisible(False)
        self.lbl_detail_title.setText("No mod selected")
        self.web_detail.setHtml(f"""
        <div style='color:{TEXT_MUTED}; text-align:center; padding:48px 24px; font-size:14px;'>
            <div style='color:{TEXT}; font-weight:600; margin-bottom:8px;'>No mod selected</div>
            <div>Select a mod from the list to view details, dependencies, and install options.</div>
        </div>
        """)
        return

    mod = items[0].data(Qt.UserRole)
    self.current_selected_remote_mod = mod
    self.btn_open_web.setEnabled(True)
    self.btn_open_web.setText("Source Code" if source_link(mod) else "Forge Page")
    self.detail_action_card.setVisible(True)
    self.lbl_detail_title.setText(_mod_header_html(mod))

    if getattr(self, "installing", None):
        _install_busy(self, self.installing)
    else:
        _install_idle(self)

    self.web_detail.setHtml(self.render_mod_detail_html(mod) + f"<p style='color:{TEXT_MUTED};'>Loading details from the Forge...</p>")

    def look_up():
        if self.current_selected_remote_mod is mod:
            _look_up_your_release(self, mod)
            run_forge(self, lambda stop: fetch_mod_dependencies_sync(mod), lambda deps: self.on_dependencies_fetched(mod, deps or []))

    QTimer.singleShot(250, look_up)  # clicking or arrowing through the list asks the Forge only about the mod you stop on


def on_dependencies_fetched(self, mod_info, deps):
    if not hasattr(self, "current_selected_remote_mod") or self.current_selected_remote_mod.get("link") != mod_info.get(
        "link"
    ):
        return

    mod_info["dependencies"] = deps
    if not self.list_remote.selectedItems():
        return  # another list came up meanwhile, without this mod
    self.web_detail.setHtml(self.render_mod_detail_html(mod_info))


def start_mod_download(self):
    if not getattr(self, "current_selected_remote_mod", None) or getattr(self, "installing", None):
        return

    mod = self.current_selected_remote_mod

    # Instant toggle for already installed/staged mods
    mod_status, target_path = check_dep_status(mod.get("title", ""), mod.get("link"))

    if mod_status == "ENABLED":
        # Only ever unlink; a real (non-symlink) folder is the user's data and is never deleted from here.
        if target_path and target_path.is_symlink():
            target_path.unlink()
        elif target_path:
            QMessageBox.warning(
                self,
                "Cannot Disable",
                f"<b>{mod['title']}</b> is installed manually at <code>{target_path}</code>.<br>"
                "Open the Installed tab to manage it.",
            )
            return
        self.load_installed_mods()
        self.list_remote.viewport().update()
        self.on_remote_mod_selected()
        QMessageBox.information(self, "Mod Disabled", f"⏸ <b>{mod['title']}</b> is now disabled.")
        return

    if mod_status == "STAGED_DISABLED":
        if target_path:
            is_server = "server" in str(target_path).lower()
            live_dir = paths.SERVER_MODS_DIR if is_server else paths.CLIENT_MODS_DIR
            live_link = live_dir / target_path.name
            create_relative_symlink(target_path, live_link)
        self.load_installed_mods()
        self.list_remote.viewport().update()
        self.on_remote_mod_selected()
        QMessageBox.information(self, "Mod Enabled", f"<b>{mod['title']}</b> is now enabled in your game!")
        return

    ver, mod_id = getattr(self, "installed_spt_ver", None), mod_id_from_link(mod.get("link"))
    if not ver or mod_id is None:
        return _continue_install(self, mod, None)
    self.btn_download_mod.setEnabled(False)
    self.btn_download_mod.setText("Checking compatibility...")
    token = self.install_lookup = object()  # only the newest click's answer counts
    near, other = near_yours(self, mod), []

    def ask(stop):
        rel = compatible_releases(mod_id, ver, stop=stop)
        if rel == [] and near and near[-1] not in (mod.get("spt_versions") or ()):  # its newest release is for another SPT line
            other.extend(compatible_releases(mod_id, near[-1], stop=stop) or ())
        return rel

    run_forge(self, ask, lambda rel: _continue_install(self, mod, rel, token, other))


def _continue_install(self, mod, releases, token=None, other=()):
    """The rest of an Install click, once the Forge has said which releases fit (None = unknown, [] = none).

    `other`: the releases for another patch of your SPT line, when none fits and the mod's newest is for another line."""
    if token is not None:
        if getattr(self, "install_lookup", None) is not token:
            return  # reselected, the list was rebuilt, or clicked again meanwhile: nothing to prompt for, button not ours
        self.install_lookup = None
    if getattr(self, "current_selected_remote_mod", None) is not mod:
        return  # the user moved on while the Forge was asked
    mod_selected = mod
    _install_idle(self)
    no_release = releases == []
    if no_release and other:
        mod = dict(mod, download_url=other[0]["link"], version=other[0]["version"])
    if releases:  # install the newest release that works with this SPT, not the catalog's latest
        mod = dict(mod, download_url=releases[0]["link"], version=releases[0]["version"])
    consented = no_release or (releases is None and not spt_compatible(getattr(self, "installed_spt_ver", None), mod.get("spt_version")))
    deps_now = [d["title"] for d in mod.get("dependencies") or [] if d.get("status") != "ENABLED" and not d.get("installed")]
    also = (
        "<br><br>Its dependencies will not be checked against your SPT version either"
        + (f" ({html.escape(', '.join(deps_now))})" if deps_now else "")
        + "."
    )
    if consented and not _ask_other_spt(self, mod["title"], None if no_release else mod.get("spt_version"), "Install anyway?" + also):
        return  # the answer covers this mod's dependencies too

    if "dependencies" not in mod or mod["dependencies"] is None or not mod["dependencies"]:
        self.btn_download_mod.setEnabled(False)
        self.btn_download_mod.setText("Checking dependencies...")
        token = self.install_lookup = object()

        def fetched(deps):
            if self.install_lookup is not token or self.current_selected_remote_mod is not mod_selected:
                return  # the user moved on meanwhile
            self.install_lookup = None
            mod["dependencies"] = deps or []
            _install_with_dependencies(self, mod, consented)

        run_forge(self, lambda stop: fetch_mod_dependencies_sync(mod), fetched)
        return
    _install_with_dependencies(self, mod, consented)


def _install_with_dependencies(self, mod, consented):
    """The last part of an Install click: offer the mod's missing or disabled dependencies, then download."""
    _install_idle(self)
    deps = mod.get("dependencies", [])
    staged_disabled_deps = [d for d in deps if d.get("status") == "STAGED_DISABLED"]

    if staged_disabled_deps:
        names = "\n".join(f"• {d['title']}" for d in staged_disabled_deps)
        reply = QMessageBox.question(
            self,
            "Enable Required Dependencies?",
            f"<b>{mod['title']}</b> requires the following dependency mod(s) which are currently disabled in your Stash:\n\n"
            f"{names}\n\n"
            f"Would you like to enable these dependencies as well?",
            QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
        )
        if reply == QMessageBox.Cancel:
            _install_idle(self)
            return
        if reply == QMessageBox.Yes:
            for dep in staged_disabled_deps:
                staged_path = dep["path"]
                is_server = "server" in str(staged_path).lower()
                live_dir = paths.SERVER_MODS_DIR if is_server else paths.CLIENT_MODS_DIR
                live_link = live_dir / staged_path.name
                create_relative_symlink(staged_path, live_link)
                dep["status"] = "ENABLED"
                dep["installed"] = True
            self.load_installed_mods()

    missing_deps = [
        d for d in deps if d.get("status") == "MISSING" or (not d.get("installed") and d.get("status") != "ENABLED")
    ]

    if missing_deps:
        dep_names = "\n".join(f"• {d['title']}" for d in missing_deps)
        reply = QMessageBox.question(
            self,
            "Auto-Install Missing Dependencies?",
            f"<b>{mod['title']}</b> requires <b>{len(missing_deps)} missing dependency mod(s)</b>:\n\n"
            f"{dep_names}\n\n"
            f"Would you like to automatically download and install these dependencies first?",
            QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
        )
        if reply == QMessageBox.Cancel:
            _install_idle(self)
            return
        if reply == QMessageBox.Yes:
            asked = set()  # dependencies the user already agreed to, so the queue does not ask about them again
            if not consented:  # a dependency not listed for this SPT: ask, instead of leaving the mod half-working
                for d in missing_deps:
                    want = _spt_mismatch(self, d)
                    if want and _ask_other_spt(self, d["title"], want, "Install it anyway?"):
                        asked.update(k for k in (d["title"], d.get("link")) if k)
                    elif want:
                        _install_idle(self)
                        QMessageBox.information(
                            self, "Not Installed", f"Nothing was installed: you did not want {d['title']}, which {mod['title']} needs."
                        )
                        return
            self.deps_consented, self.deps_asked = consented, asked
            self.start_dependency_queue_download(missing_deps, mod)
            return

    self.execute_single_mod_download(mod)


def execute_single_mod_download(self, mod):
    dl_url = mod.get("download_url") or mod.get("link")
    _install_busy(self, "Downloading...")

    self.downloader_thread = ModDownloaderThread(dl_url, mod["title"])
    self.downloader_thread.progress.connect(
        lambda p, txt: self.show_download_progress(f"{mod['title']}: {txt}", p)
    )
    self.downloader_thread.finished.connect(lambda ok, msg, path: self.on_mod_downloaded(ok, msg, path, mod))
    self.downloader_thread.start()


def start_dependency_queue_download(self, missing_deps, target_mod, enable=True):
    if getattr(self, "installing", None):
        self.toast.info("Another install is still running. Try again when it is done")
        return
    _install_busy(self, "Installing...")
    self.dep_queue = []
    for dep in missing_deps:
        matched = next(
            (
                m
                for m in self.remote_mods
                if m.get("link") == dep.get("link") or m["title"].lower() == dep["title"].lower()
            ),
            None,
        )
        if matched:
            self.dep_queue.append({**matched, **dep} if dep.get("resolved") else matched)  # a resolved update keeps the release the Forge picked
        else:
            self.dep_queue.append(
                {
                    "title": dep["title"],
                    "link": dep["link"],
                    "download_url": dep["link"].replace("/mod/", "/mod/download/"),
                    "version": "latest",
                    "spt_version": "",
                    **({k: dep[k] for k in ("download_url", "version", "resolved")} if dep.get("resolved") else {}),
                }
            )

        item, ver = self.dep_queue[-1], forge_version(getattr(self, "installed_spt_ver", None))
        if matched and matched.get("builds") and item["version"] == matched["version"]:
            self.dep_queue[-1] = {**item, "download_url": build_for({"builds": matched["builds"], "link": item["download_url"]}, ver)}

    self.dep_total = len(self.dep_queue)
    self.dep_said = ""  # what to say at the end instead of the usual
    self.dep_failures = []
    self.dep_enable = enable
    self.dep_left = self.dep_streak = 0  # not tried because it was stopped; downloads that failed in a row
    self.target_mod_after_deps = target_mod
    self.process_next_dependency_in_queue()


def process_next_dependency_in_queue(self):
    if not hasattr(self, "dep_queue") or not self.dep_queue:
        if hasattr(self, "target_mod_after_deps") and self.target_mod_after_deps:
            target = self.target_mod_after_deps
            self.target_mod_after_deps = None
            self.execute_single_mod_download(target)
        else:
            _install_idle(self)
            self.hide_download_progress()
            self.load_installed_mods()
            failures, left = getattr(self, "dep_failures", []), getattr(self, "dep_left", 0)
            bulk, self.dep_bulk = self.dep_bulk, False
            if bulk:  # what is left ticked is what still isn't in the stash
                self.picked = {k: m for k, m in self.picked.items() if not _in_stash(m)}
                _mark_picked(self)
            if failures:
                done = self.dep_total - len(failures) - left
                lines = "\n".join(f"- {t}: {why}" for t, why in failures[:15])
                if len(failures) > 15:
                    lines += f"\n- and {len(failures) - 15} more"
                if left:
                    lines += f"\n\n{left} more were not tried."
                QMessageBox.warning(
                    self,
                    "Some downloads did not install",
                    f"{done} of {self.dep_total} installed. These did not, and the rest were not affected:\n\n{lines}",
                )
                self.dep_failures = []
            elif left:
                self.toast.info(f"Stopped. {self.dep_total - left} of {self.dep_total} downloaded")
            else:
                self.toast.success(getattr(self, "dep_said", "") or ("All downloads installed" if getattr(self, "dep_enable", True) else "All downloads are in your stash, turned off"))
        return

    dep_mod = self.dep_queue.pop(0)
    asked = getattr(self, "target_mod_after_deps", None) or dep_mod.get("resolved")  # a manual install asked already; a resolved update was picked by the Forge for this SPT
    want = None if asked else _spt_mismatch(self, dep_mod)
    if want:
        self.hide_download_progress()
        _queue_item_failed(self, dep_mod, f"listed for {want}, you have {self.installed_spt_ver}")
        return
    ver, mod_id = getattr(self, "installed_spt_ver", None), mod_id_from_link(dep_mod.get("link"))
    if not ver or mod_id is None or dep_mod.get("resolved"):
        return _download_queue_item(self, dep_mod, None)

    def looked_up(releases):
        # No answer from the Forge: the mod being in its list only said some release fits, and the catalog's newest may
        # not be it, so judge by the badge alone, as if the Forge's list were unknown.
        want = None if releases is not None or asked else _spt_mismatch(self, dep_mod, use_forge_ids=False)
        if want:
            self.hide_download_progress()
            _queue_item_failed(self, dep_mod, f"listed for {want}, you have {self.installed_spt_ver}")
            return
        _download_queue_item(self, dep_mod, releases)

    run_forge(self, lambda stop: compatible_releases(mod_id, ver, stop=stop), looked_up)


def _download_queue_item(self, dep_mod, releases):
    """Download one queued item: the newest release the Forge says fits this SPT, else the catalog's (None = unknown)."""
    if releases == []:
        if _queue_item_failed(self, dep_mod, f"no release compatible with {self.installed_spt_ver}"):
            self.hide_download_progress()
            return
        agreed = getattr(self, "deps_consented", False) or any(k and k in getattr(self, "deps_asked", ()) for k in (dep_mod["title"], dep_mod.get("link")))
        if not agreed and not _ask_other_spt(self, dep_mod["title"], None, "Install it anyway?"):
            self.dep_queue, self.target_mod_after_deps, self.deps_asked = [], None, set()  # a manual install's dependency: stop, like 'Not Installed'
            self.hide_download_progress()
            _install_idle(self)
            QMessageBox.information(self, "Not Installed", f"Nothing more was installed: you did not want {dep_mod['title']}.")
            return
    if releases:
        dep_mod = dict(dep_mod, download_url=releases[0]["link"], version=releases[0]["version"])
    dl_url = dep_mod.get("download_url") or dep_mod.get("link")

    _install_busy(self, f"Downloading dependency: {dep_mod['title']}...")

    self.dep_downloader = ModDownloaderThread(dl_url, dep_mod["title"])
    position = f"({self.dep_total - len(self.dep_queue)}/{self.dep_total}) "
    self.dep_downloader.progress.connect(
        lambda p, txt: self.show_download_progress(f"{position}{dep_mod['title']}: {txt}", p)
    )
    self.dep_downloader.finished.connect(lambda ok, msg, path: self.on_dependency_downloaded(ok, msg, path, dep_mod))
    self.dep_downloader.start()


def _spt_mismatch(self, item, use_forge_ids=True):
    """The SPT version a queued item is listed for when that does not fit the installed one, or None when it fits."""
    by_link = [m for m in self.remote_mods if item.get("link") and m.get("link") == item["link"]]
    # An item with a link is that mod, so a different mod that shares its title is never used; without a link the
    # title is a guess, and the same title on several mods means we can't tell.
    by_title = [] if item.get("link") else [m for m in self.remote_mods if m["title"] == item["title"]]
    found = by_link[:1] or by_title
    if len(found) > 1:
        return None
    mod = found[0] if found else item
    want, installed = mod.get("spt_version"), getattr(self, "installed_spt_ver", None)
    ids, mod_id = getattr(self, "forge_ids", None), mod_id_from_link(mod.get("link") or item.get("link"))
    if use_forge_ids and ids is not None and mod_id in ids:  # the Forge lists a release that fits (maybe an older one than the badge's)
        return None
    return None if spt_compatible(installed, want) else want


def _ask_other_spt(self, title, want, question):
    """'<mod> is listed for SPT X, you have SPT Y. <question>' (default No). True when the user says Yes."""
    listed = f"is listed for {html.escape(str(want))}, you have" if want else "has no release the Forge lists as compatible with"
    reply = QMessageBox.question(
        self,
        "Different SPT Version",
        f"<b>{html.escape(title)}</b> {listed} {html.escape(str(self.installed_spt_ver))}.<br><br>{question}",
        QMessageBox.Yes | QMessageBox.No,
        QMessageBox.No,
    )
    return reply == QMessageBox.Yes


def _queue_item_failed(self, dep_mod, message):
    """One item in the queue failed. A mod's own dependencies stop the install (it would be missing something); a queue
    of updates or preset mods carries on with the rest and reports the failures together at the end."""
    if getattr(self, "target_mod_after_deps", None):
        return False
    self.dep_failures.append((dep_mod["title"], message))
    QTimer.singleShot(1500, self.process_next_dependency_in_queue)  # same spacing as a success, to be kind to the Forge
    return True


def on_dependency_downloaded(self, success, message, archive_path, dep_mod):
    self.hide_download_progress()
    self.dep_streak = 0 if success else getattr(self, "dep_streak", 0) + 1
    if not success:
        if self.dep_bulk and self.dep_streak == 3 and self.dep_queue:  # the Forge is down or has had enough of us
            _bulk_stop(self)
        if _queue_item_failed(self, dep_mod, f"download failed ({message})"):
            return
        QMessageBox.critical(
            self, "Dependency Download Error", f"Failed to download dependency '{dep_mod['title']}': {message}"
        )
        _install_idle(self)
        return

    # Queued installs (dependencies, presets, updates) were already confirmed up front; no per-mod dialog.
    _install_busy(self, f"Installing: {dep_mod['title']}...")
    self.show_download_progress(f"({self.dep_total - len(self.dep_queue)}/{self.dep_total}) Installing {dep_mod['title']}...")
    self.dep_installer = ModInstallerThread(archive_path, mod_info=dep_mod, enable=getattr(self, "dep_enable", True))
    self.dep_installer.finished.connect(lambda ok, msg: self.on_dependency_installed(ok, msg, archive_path, dep_mod))
    self.dep_installer.start()


def on_dependency_installed(self, success, message, archive_path, dep_mod=None):
    if archive_path and archive_path.exists():
        try:
            archive_path.unlink()
        except Exception:
            pass

    if not success:
        self.hide_download_progress()
        if dep_mod is not None and _queue_item_failed(self, dep_mod, f"install failed ({message})"):
            return
        QMessageBox.critical(self, "Dependency Installation Error", f"Failed to install dependency: {message}")
        _install_idle(self)
        return

    if not self.dep_bulk:  # with many mods, once at the end is enough
        self.load_installed_mods()
    QTimer.singleShot(1500, self.process_next_dependency_in_queue)  # space out requests to avoid 429s


def on_mod_downloaded(self, success, message, archive_path, mod_info):
    self.hide_download_progress()
    _install_idle(self)

    if not success:
        QMessageBox.critical(self, "Download Error", f"Failed to download mod: {message}")
        return

    stage_dialog = StageInstallDialog(archive_path, mod_info, parent=self)
    if stage_dialog.exec() == QDialog.Accepted:
        _install_busy(self, f"Installing {mod_info['title']}...")
        self.show_download_progress(f"Installing {mod_info['title']}...")
        self.installer_thread = ModInstallerThread(archive_path, mod_info=mod_info)
        self.installer_thread.finished.connect(lambda ok, msg: self.on_remote_mod_installed(ok, msg, mod_info))
        self.installer_thread.start()
    else:
        if archive_path and archive_path.exists():
            try:
                archive_path.unlink()
            except Exception:
                pass


def on_remote_mod_installed(self, success, message, mod_info):
    self.hide_download_progress()
    _install_idle(self)
    if not success:
        QMessageBox.critical(self, "Installation Error", f"Failed to install mod: {message}")
        return

    if hasattr(self, "load_installed_mods"):
        self.load_installed_mods()
    self.list_remote.viewport().update()
    self.on_remote_mod_selected()
    if hasattr(self, "toast"):
        self.toast.success(f"Installed {mod_info['title']} successfully!")
    else:
        QMessageBox.information(self, "Installation Complete", f"Mod installed successfully: {message}")
    offer_setup(self, mod_info["title"])


def open_mod_in_browser(self):
    """The source code when the author linked it, which outlives the Forge; otherwise the mod's Forge page."""
    mod = getattr(self, "current_selected_remote_mod", None) or {}
    url = source_link(mod) or mod.get("link")
    if url:
        QDesktopServices.openUrl(QUrl(url))


# ------------------ Installer Tab ------------------
