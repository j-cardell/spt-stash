#!/usr/bin/env python3
"""SPT Stash — Installed Mods tab (V4 layout matching reference mockup)."""

import html
import re
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path

from PySide6.QtCore import QEventLoop, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QCursor, QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ... import paths
from ...catalog import dependencies
from ...catalog.authorhtml import clean_author_html
from ...catalog.dependencies import fetch_about, fetch_dependencies_of, fetch_mod_dependencies_sync, saved_dependencies
from ...catalog.forgecompat import (
    cached_releases,
    check_updates,
    compatible_releases,
    file_list,
    find_releases,
    forge_version,
    last_releases,
    mod_id_from_link,
    update_answer,
)
from ...catalog.http import PER_MINUTE
from ...catalog.matching import (
    catalog_entry,
    find_exact_catalog_match,
    installed_entry,
    original_entry,
    resolve_author_profile_url,
    source_link,
)
from ...catalog.workers import has_links, spt_versions
from ...config import load_config, save_config
from ...staging.depissues import active_count, ignore_dep, ignored_deps, issues_by_mod, unignore_dep
from ...staging.export import ExportThread, is_leftover, profile_folder
from ...staging.filecheck import missing_files, stash_by_release
from ...staging.links import (
    SPT_CORE_PLUGINS,
    adopt_unmanaged_mods,
    create_relative_symlink,
    mod_game_files,
    purge_mod_files_and_symlinks,
    remove_path,
)
from ...staging.metadata import load_mod_meta, save_mod_meta
from ...staging.modupdates import find_mod_updates
from ...staging.needs import fetch_needs, save_description, save_needs, save_sources, unknown_needs, without_description
from ...staging.versions import detect_version
from ...system.procenv import external_env
from ...version import is_version_newer
from ..format import human_size
from ..theme import (
    ACCENT,
    BG,
    BORDER,
    DANGER,
    DISABLED_TEXT,
    SUCCESS,
    SUCCESS_DIM,
    SURFACE,
    SURFACE_2,
    TEXT,
    TEXT_MUTED,
    WARNING,
)
from ..widgets import (
    CheckBox,
    ClickableLabel,
    DetailBrowser,
    LinkButton,
    SearchField,
    ToggleSwitch,
    _nav_pixmap,
)
from .browse import _bulk_stop, near_yours


def setup_installed_tab(self):
    layout = QVBoxLayout(self.tab_installed)
    layout.setContentsMargins(22, 16, 22, 16)
    layout.setSpacing(12)

    self.current_filter_mode = "all"
    self.selected_mod_keys = set()

    #  Top Row: Header & Action Tools
    top_row = QHBoxLayout()
    top_row.setSpacing(10)

    lbl_title = QLabel("Installed Mods")
    lbl_title.setStyleSheet("font-size: 18px; font-weight: 700; letter-spacing: -0.02em;")
    top_row.addWidget(lbl_title)

    self.lbl_installed_summary = QLabel("0 packages · 0 enabled")
    self.lbl_installed_summary.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 12px; margin-left: 4px;")
    top_row.addWidget(self.lbl_installed_summary)

    top_row.addStretch()

    self.btn_check_updates = QPushButton("Check Updates")
    self.btn_check_updates.setProperty("size", "sm")
    self.btn_check_updates.setProperty("role", "ghost")
    self.btn_check_updates.setToolTip("Look for new releases on the Forge and compare your mods against them. This also happens on its own when the app starts.")
    self.btn_check_updates.clicked.connect(lambda: self.check_installed_mod_updates(sync=True))
    top_row.addWidget(self.btn_check_updates)

    btn_audit = QPushButton("Audit Dependencies")
    btn_audit.setProperty("size", "sm")
    btn_audit.setProperty("role", "ghost")
    btn_audit.clicked.connect(lambda: self.audit_installed_dependencies())
    top_row.addWidget(btn_audit)

    layout.addLayout(top_row)

    #  Toolbar: Search + Filter Chips + Import/Export
    toolbar = QHBoxLayout()
    toolbar.setSpacing(8)

    search_wrap = QHBoxLayout()
    search_wrap.setSpacing(0)
    search_wrap.setContentsMargins(0, 0, 0, 0)

    self.installed_search = SearchField(width=320)
    self.installed_search.textChanged.connect(lambda txt: self.filter_installed_mods(txt))
    search_wrap.addWidget(self.installed_search)

    toolbar.addLayout(search_wrap)

    # Chips
    self.chip_all = QPushButton("All")
    self.chip_all.setProperty("chip", "true")
    self.chip_all.setCheckable(True)
    self.chip_all.setChecked(True)
    self.chip_all.clicked.connect(lambda: self._set_chip_filter("all"))
    toolbar.addWidget(self.chip_all)

    self.chip_enabled = QPushButton("Enabled")
    self.chip_enabled.setProperty("chip", "true")
    self.chip_enabled.setCheckable(True)
    self.chip_enabled.clicked.connect(lambda: self._set_chip_filter("enabled"))
    toolbar.addWidget(self.chip_enabled)

    self.chip_client = QPushButton("Client")
    self.chip_client.setProperty("chip", "true")
    self.chip_client.setCheckable(True)
    self.chip_client.clicked.connect(lambda: self._set_chip_filter("client"))
    toolbar.addWidget(self.chip_client)

    self.chip_server = QPushButton("Server")
    self.chip_server.setProperty("chip", "true")
    self.chip_server.setCheckable(True)
    self.chip_server.clicked.connect(lambda: self._set_chip_filter("server"))
    toolbar.addWidget(self.chip_server)

    self.chip_fika = QPushButton("Fika")
    self.chip_fika.setProperty("chip", "true")
    self.chip_fika.setCheckable(True)
    self.chip_fika.clicked.connect(lambda: self._set_chip_filter("fika"))
    toolbar.addWidget(self.chip_fika)

    self.chip_updates = QPushButton("Updates")
    self.chip_updates.setProperty("chip", "true")
    self.chip_updates.setCheckable(True)
    self.chip_updates.clicked.connect(lambda: self._set_chip_filter("updates"))
    toolbar.addWidget(self.chip_updates)

    toolbar.addStretch()

    self.btn_update_all = QPushButton("Update All")
    self.btn_update_all.setProperty("role", "success")
    self.btn_update_all.setProperty("size", "sm")
    self.btn_update_all.setEnabled(False)
    self.btn_update_all.clicked.connect(lambda: self.update_all_mods())
    toolbar.addWidget(self.btn_update_all)

    btn_export = QPushButton("Export")
    btn_export.setProperty("size", "sm")
    btn_export.setProperty("role", "ghost")
    btn_export.clicked.connect(lambda: self.export_stash_manifest())
    toolbar.addWidget(btn_export)

    btn_import = QPushButton("Import")
    btn_import.setProperty("size", "sm")
    btn_import.setProperty("role", "ghost")
    btn_import.clicked.connect(lambda: self.import_stash_manifest())
    toolbar.addWidget(btn_import)

    btn_refresh = QPushButton("Refresh")
    btn_refresh.setIcon(QIcon(_nav_pixmap("refresh", size=14, color=TEXT_MUTED)))
    btn_refresh.setIconSize(QSize(14, 14))
    btn_refresh.setProperty("size", "sm")
    btn_refresh.setProperty("role", "ghost")
    btn_refresh.setToolTip("Refresh installed mods")
    btn_refresh.clicked.connect(lambda: self.load_installed_mods())
    toolbar.addWidget(btn_refresh)

    layout.addLayout(toolbar)

    self.table_mods = QTableWidget()
    self.table_mods.setObjectName("tableMods")
    self.table_mods.setColumnCount(7)
    self.table_mods.setHorizontalHeaderLabels(["", "ON", "MOD", "VERSION", "TYPE", "FIKA", ""])
    self.table_mods.verticalHeader().setVisible(False)
    self.table_mods.setShowGrid(False)
    self.table_mods.verticalHeader().setDefaultSectionSize(46)
    self.table_mods.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)

    self.table_mods.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
    self.table_mods.setColumnWidth(0, 34)
    self.table_mods.horizontalHeader().setSectionResizeMode(1, QHeaderView.Fixed)
    self.table_mods.setColumnWidth(1, 58)
    self.table_mods.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
    self.table_mods.horizontalHeader().setSectionResizeMode(3, QHeaderView.Fixed)
    self.table_mods.setColumnWidth(3, 112)  # room for "v1.2.0" over a "-> v1.3.0" badge
    self.table_mods.horizontalHeader().setSectionResizeMode(4, QHeaderView.Fixed)
    self.table_mods.setColumnWidth(4, 80)
    self.table_mods.horizontalHeader().setSectionResizeMode(5, QHeaderView.Fixed)
    self.table_mods.setColumnWidth(5, 105)
    self.table_mods.horizontalHeader().setSectionResizeMode(6, QHeaderView.Fixed)
    self.table_mods.setColumnWidth(6, 104)  # three 30px buttons and their gaps

    self.table_mods.setSelectionMode(QAbstractItemView.NoSelection)
    self.table_mods.setContextMenuPolicy(Qt.CustomContextMenu)
    self.table_mods.customContextMenuRequested.connect(lambda pos: self.show_installed_table_context_menu(pos))
    self.table_mods.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
    self.table_mods.verticalHeader().setDefaultSectionSize(46)
    self.table_mods.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)

    layout.addWidget(self.table_mods)
    layout.setStretchFactor(self.table_mods, 1)

    # Floating detail popup (shown when a mod name is clicked)
    self._installed_detail_popup = QFrame(self.tab_installed)
    self._installed_detail_popup.setObjectName("modDetailPopup")
    self._installed_detail_popup.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint)
    self._installed_detail_popup.setStyleSheet(f"""
        QFrame#modDetailPopup {{
            background-color: {SURFACE};
            border: 1px solid {BORDER};
            border-radius: 12px;
        }}
        QFrame#modDetailPopup QLabel {{
            background: transparent;
            border: none;
        }}
    """)
    self._installed_detail_popup.setFixedSize(420, 520)
    popup_layout = QVBoxLayout(self._installed_detail_popup)
    popup_layout.setContentsMargins(12, 12, 12, 12)
    popup_layout.setSpacing(0)

    self.installed_detail = DetailBrowser(self._installed_detail_popup)
    self.installed_detail.setOpenExternalLinks(True)
    self.installed_detail.setStyleSheet(
        f"background-color: transparent; border: none; color: {TEXT}; padding: 0px;"
    )
    popup_layout.addWidget(self.installed_detail)

    #  Bulk Actions Bar
    bulk_bar = QFrame()
    bulk_bar.setObjectName("bulkBar")
    bulk_layout = QHBoxLayout(bulk_bar)
    bulk_layout.setContentsMargins(14, 8, 14, 8)
    bulk_layout.setSpacing(12)

    self.lbl_bulk_count = QLabel("0 of 0 selected")
    self.lbl_bulk_count.setObjectName("bulkCount")
    bulk_layout.addWidget(self.lbl_bulk_count)

    btn_select_all = QPushButton("Select all")
    btn_select_all.setProperty("role", "ghost")
    btn_select_all.setProperty("size", "sm")
    btn_select_all.clicked.connect(lambda: self.select_all_installed_mods())
    bulk_layout.addWidget(btn_select_all)

    btn_clear = QPushButton("Clear")
    btn_clear.setProperty("role", "ghost")
    btn_clear.setProperty("size", "sm")
    btn_clear.clicked.connect(lambda: self.deselect_all_installed_mods())
    bulk_layout.addWidget(btn_clear)

    bulk_layout.addStretch()

    self.btn_bulk_update = QPushButton("Update")
    self.btn_bulk_update.setProperty("role", "success")
    self.btn_bulk_update.setProperty("size", "sm")
    self.btn_bulk_update.clicked.connect(lambda: self.update_selected_mods())
    self.btn_bulk_update.setEnabled(False)
    bulk_layout.addWidget(self.btn_bulk_update)

    self.btn_bulk_enable = QPushButton("Enable")
    self.btn_bulk_enable.setProperty("role", "success")
    self.btn_bulk_enable.setProperty("size", "sm")
    self.btn_bulk_enable.clicked.connect(lambda: self.bulk_enable_selected())
    self.btn_bulk_enable.setEnabled(False)
    bulk_layout.addWidget(self.btn_bulk_enable)

    self.btn_bulk_disable = QPushButton("Disable")
    self.btn_bulk_disable.setProperty("size", "sm")
    self.btn_bulk_disable.clicked.connect(lambda: self.bulk_disable_selected())
    self.btn_bulk_disable.setEnabled(False)
    bulk_layout.addWidget(self.btn_bulk_disable)

    self.btn_bulk_files = QPushButton("Files")
    self.btn_bulk_files.setProperty("size", "sm")
    self.btn_bulk_files.setToolTip("Find mods that are missing files, or download the same version again")
    files_menu = QMenu(self.btn_bulk_files)
    self.act_check_files = files_menu.addAction("Check for missing files", lambda: check_files(self))
    self.act_again = files_menu.addAction("Download again", lambda: download_again(self))
    self.act_again_stop = files_menu.addAction("Stop after this mod", lambda: _bulk_stop(self))
    self.act_about = files_menu.addAction("Save full descriptions", lambda: save_descriptions(self))
    self.about_queue = []  # [((mod id, version), [staged part, ...]), ...] whose description is still to be asked for
    files_menu.aboutToShow.connect(lambda: self.act_again_stop.setVisible(bool(self.dep_bulk and self.dep_queue)))
    files_menu.aboutToShow.connect(lambda: self.act_about.setText("Stop saving descriptions" if self.about_queue else "Save full descriptions"))
    self.btn_bulk_files.setMenu(files_menu)
    self.btn_bulk_files.setEnabled(False)
    bulk_layout.addWidget(self.btn_bulk_files)
    self.missing_files = {}  # mod name -> files the Forge lists and the stash doesn't have

    self.btn_bulk_export = QPushButton("Export Zips")
    self.btn_bulk_export.setProperty("size", "sm")
    self.btn_bulk_export.setToolTip("Save each mod as a .zip with its details, to keep or to install again without the Forge")
    self.btn_bulk_export.clicked.connect(lambda: export_selected(self))
    self.btn_bulk_export.setEnabled(False)
    bulk_layout.addWidget(self.btn_bulk_export)

    self.btn_bulk_delete = QPushButton("Delete")
    self.btn_bulk_delete.setProperty("role", "danger")
    self.btn_bulk_delete.setProperty("size", "sm")
    self.btn_bulk_delete.clicked.connect(lambda: self.bulk_delete_selected())
    self.btn_bulk_delete.setEnabled(False)
    bulk_layout.addWidget(self.btn_bulk_delete)

    layout.addWidget(bulk_bar)

    self.enabling = set()  # names of mods whose dependencies are being read before they are enabled
    self.author_urls = {}  # mod name -> its author's Forge profile
    self.load_installed_mods()


def _set_chip_filter(self, mode):
    chips = ["all", "enabled", "client", "server", "fika", "updates"]
    for c in chips:
        btn = getattr(self, f"chip_{c}", None)
        if btn:
            btn.setChecked(c == mode)
    self.current_filter_mode = mode
    self.filter_installed_mods(self.installed_search.text())


def load_installed_mods(self):
    dependencies._index_cache = (0.0, {})  # something changed: don't answer 'is it installed' from before
    self.table_mods.setRowCount(0)
    adopt_unmanaged_mods(paths.STAGED_CLIENT, paths.CLIENT_MODS_DIR)
    adopt_unmanaged_mods(paths.STAGED_SERVER, paths.SERVER_MODS_DIR)
    mods_map = {}

    client_items = [i for i in paths.STAGED_CLIENT.iterdir() if i.name not in SPT_CORE_PLUGINS] if paths.STAGED_CLIENT.exists() else []
    server_items = list(paths.STAGED_SERVER.iterdir()) if paths.STAGED_SERVER.exists() else []

    def get_mod_group_key(item):
        meta = load_mod_meta(item) or {}
        tracked = meta.get("check_updates", True)
        # Mods switched off for update checks are never looked up on the Forge, so they can't be mis-matched.
        original = original_entry(meta) if tracked else None
        if original:  # what was saved since is about the other mod
            meta = {k: v for k, v in meta.items() if k not in ("link", "forge", "skip_version", "skip_latest")}
            meta.update({k: original[k] for k in ("category", "fika_status") if original.get(k)})
        matched = original or (installed_entry(meta, item.name) if tracked else None)
        changed = bool(original)

        if matched and matched.get("title"):
            official_title = matched.get("title").strip()
            if meta.get("title") != official_title or not meta.get("link"):
                meta["title"] = official_title
                meta["link"] = matched.get("link", meta.get("link", ""))
                meta["author"] = matched.get("creator", meta.get("author", ""))
                changed = True
        # Never stamp the catalog's *latest* version as installed (hides updates); read what is really there.
        if not meta.get("version"):
            version = detect_version(item, item.name)
            if version:
                meta["version"] = version
                changed = True
        # Self-repair: an installed copy can't be newer than the Forge's latest release. When it claims to be (an old
        # install stamped a bundle's version on a part, e.g. Project Refresh "5.0.4"), trust the plugin's own version.
        exact = find_exact_catalog_match(item.name) if tracked else None
        same = exact and mod_id_from_link(exact.get("link")) == mod_id_from_link(meta.get("link"))
        if same and meta.get("version") and is_version_newer(meta["version"], exact.get("version", "")):
            read = detect_version(item, "")
            if read and read != meta["version"]:
                meta["version"] = read
                changed = True
        if changed:
            save_mod_meta(item, meta)

        if meta.get("title"):
            return meta["title"].strip().lower(), meta["title"].strip()

        clean = re.sub(r"(\.dll|\.Server|ServerMod|Server|\.Client|Client)$", "", item.name, flags=re.I).strip()
        return clean.lower(), item.name

    for item in client_items:
        if item.name.startswith("."):
            continue
        key, display_name = get_mod_group_key(item)
        live_link = paths.CLIENT_MODS_DIR / item.name
        is_enabled = live_link.is_symlink() or live_link.exists()

        if key not in mods_map:
            mods_map[key] = {
                "name": display_name,
                "has_client": True,
                "has_server": False,
                "client_items": [(item, live_link, is_enabled)],
                "server_items": [],
            }
        else:
            mods_map[key]["has_client"] = True
            mods_map[key]["client_items"].append((item, live_link, is_enabled))

    for item in server_items:
        if item.name.startswith("."):
            continue
        key, display_name = get_mod_group_key(item)
        live_link = paths.SERVER_MODS_DIR / item.name
        is_enabled = live_link.is_symlink() or live_link.exists()

        if key not in mods_map:
            mods_map[key] = {
                "name": display_name,
                "has_client": False,
                "has_server": True,
                "client_items": [],
                "server_items": [(item, live_link, is_enabled)],
            }
        else:
            mods_map[key]["has_server"] = True
            mods_map[key]["server_items"].append((item, live_link, is_enabled))

    mods = []
    for key in sorted(list(mods_map.keys())):
        m = mods_map[key]
        # Client + server halves of one mod share a version; a half that can't read its own borrows its sibling's.
        parts = [it[0] for it in m["client_items"] + m["server_items"]]
        metas = [(p, load_mod_meta(p) or {}) for p in parts]
        known = next((mm["version"] for _, mm in metas if mm.get("version")), "")
        for p, mm in metas:
            if known and not mm.get("version"):
                mm["version"] = known
                save_mod_meta(p, mm)
        m["track_updates"] = all(mm.get("check_updates", True) for _, mm in metas)
        m["bundled_in"] = next((mm["bundled_in"] for _, mm in metas if mm.get("bundled_in")), None)
        c_on = any(p[2] for p in m["client_items"]) if m["has_client"] else False
        s_on = any(p[2] for p in m["server_items"]) if m["has_server"] else False

        if m["has_client"] and m["has_server"]:
            m_type = "Client/Server"
            disabled = not (c_on or s_on)
        elif m["has_client"]:
            m_type = "Client"
            disabled = not c_on
        else:
            m_type = "Server"
            disabled = not s_on

        m["type"] = m_type
        m["disabled"] = disabled

        first_client = m["client_items"][0][0] if m["client_items"] else None
        first_server = m["server_items"][0][0] if m["server_items"] else None

        m["client_staged"] = first_client
        m["server_staged"] = first_server
        m["staged_path"] = first_client or first_server
        m["live_path"] = (m["client_items"][0][1] if m["client_items"] else None) or (
            m["server_items"][0][1] if m["server_items"] else None
        )
        mods.append(m)

    self.all_installed_mods = mods
    _compute_updates(self)
    self.filter_installed_mods(self.installed_search.text())

    if getattr(self, "remote_mods", None) and hasattr(self, "list_remote"):
        self.filter_remote_mods()

    if hasattr(self, "list_presets") and self.list_presets.currentItem():
        self.on_preset_selected()


def render_installed_mods(self, mods):
    self.table_mods.setRowCount(0)

    # Update dynamic summary header label
    total_pkgs = len(getattr(self, "all_installed_mods", []))
    enabled_pkgs = sum(1 for m in getattr(self, "all_installed_mods", []) if not m.get("disabled", False))
    if hasattr(self, "lbl_installed_summary"):
        self.lbl_installed_summary.setText(f"{total_pkgs} packages · {enabled_pkgs} enabled")

    self.row_checkboxes = []

    for mod in mods:
        row = self.table_mods.rowCount()
        self.table_mods.insertRow(row)
        self.table_mods.setRowHeight(row, 48)

        # Col 0: Selection Checkbox (for bulk actions)
        chk_sel_widget = QWidget()
        chk_sel_layout = QHBoxLayout(chk_sel_widget)
        chk_sel_layout.setContentsMargins(6, 0, 0, 0)
        chk_sel_layout.setAlignment(Qt.AlignCenter)
        chk_sel = CheckBox()
        chk_sel.setChecked(mod["name"] in getattr(self, "selected_mod_keys", set()))
        chk_sel.toggled.connect(lambda checked, m=mod: self._on_mod_row_checked(m, checked))
        chk_sel_layout.addWidget(chk_sel)
        self.table_mods.setCellWidget(row, 0, chk_sel_widget)
        self.row_checkboxes.append((chk_sel, mod))

        # Col 1: Toggle Switch
        chk_widget = QWidget()
        chk_layout = QHBoxLayout(chk_widget)
        chk_layout.setContentsMargins(4, 0, 4, 0)
        chk_layout.setAlignment(Qt.AlignCenter)
        chk = ToggleSwitch()
        chk.setChecked(not mod["disabled"])
        chk.setToolTip("Toggle mod on/off" if not mod["disabled"] else "Enable mod")
        chk.toggled.connect(lambda checked, m=mod: self.toggle_mod(m))
        chk_layout.addWidget(chk)
        self.table_mods.setCellWidget(row, 1, chk_widget)

        # Col 2: Mod Name + Author (two lines)
        meta = load_mod_meta(mod["staged_path"]) or {}
        author_str = meta.get("author")
        if not author_str or author_str == "Community":
            matched = installed_entry(meta, mod["name"])
            if matched and matched.get("creator"):
                author_str = matched.get("creator")
        if not author_str:
            author_str = "Community"

        name_widget = QWidget()
        name_layout = QVBoxLayout(name_widget)
        name_layout.setContentsMargins(4, 4, 4, 4)
        name_layout.setSpacing(1)
        name_layout.addStretch()  # and one below: in the middle of the row, like the other columns

        lbl_name = ClickableLabel(mod["name"])
        if mod["disabled"]:
            lbl_name.setStyleSheet(f"font-weight: 600; font-size: 13px; color: {DISABLED_TEXT};")
        else:
            lbl_name.setStyleSheet(f"font-weight: 600; font-size: 13px; color: {TEXT};")
        lbl_name.clicked.connect(lambda _m=mod: self.show_installed_mod_detail(_m))
        name_row = QHBoxLayout()
        name_row.setSpacing(6)
        name_row.addWidget(lbl_name)
        if mod.get("bundled_in"):
            chip = ClickableLabel("Bundled")
            chip.setProperty("pill", "muted")
            chip.setToolTip(f"Installed as part of {mod['bundled_in'].get('title', 'a bundle')}. Click for details.")
            chip.clicked.connect(lambda _m=mod: show_bundle_info(self, _m))
            name_row.addWidget(chip)
        if not mod.get("track_updates", True):
            chip = QLabel("Pinned")
            chip.setProperty("pill", "warn")
            chip.setToolTip("Not checked for updates. Right-click the mod to turn update checks back on.")
            name_row.addWidget(chip)
        near = near_yours(self, catalog_entry(meta.get("link")) or {})
        if near:
            chip = QLabel(f"For {near[-1]}")
            chip.setProperty("pill", "warn")
            chip.setToolTip(f"Its author hasn't marked it for SPT {forge_version(self.installed_spt_ver)}, only for {', '.join(near)}. It may still work.")
            name_row.addWidget(chip)
        lacks = self.missing_files.get(mod["name"])
        if lacks:
            chip = QLabel("Missing files")
            chip.setProperty("pill", "warn")
            more = f"\nand {len(lacks) - 10} more" if len(lacks) > 10 else ""
            chip.setToolTip("Its download has these, and your stash doesn't. Files > Download again gets them:\n" + "\n".join(lacks[:10]) + more)
            name_row.addWidget(chip)
        extra = sorted({f for item, *_ in mod.get("client_items", []) + mod.get("server_items", []) for f in mod_game_files(item)})
        if extra:
            chip = QLabel("Game files")
            chip.setProperty("pill", "muted")
            more = f"\nand {len(extra) - 10} more" if len(extra) > 10 else ""
            chip.setToolTip("Also puts these in the game folder. They stay there while the mod is off, and go when you delete it:\n" + "\n".join(extra[:10]) + more)
            name_row.addWidget(chip)
        dep_entry = getattr(self, "dep_issues", {}).get(mod["name"])
        if dep_entry:
            n = active_count(dep_entry)
            pill = ClickableLabel(f"Needs {n}" if n else f"{len(dep_entry['ignored'])} ignored")
            pill.setProperty("pill", "warn" if n else "muted")
            pill.setToolTip(
                "Dependencies this mod needs. Click to install, enable or ignore them."
                if n
                else "Dependencies you chose to ignore. Click to stop ignoring them."
            )
            pill.clicked.connect(lambda _n=mod["name"]: self.show_dependency_popup(_n))
            name_row.addWidget(pill)
        name_row.addStretch()
        name_layout.addLayout(name_row)

        if author_str and author_str != "Community":
            if mod["disabled"]:
                lbl_author = LinkButton(f"by {author_str}", color=TEXT_MUTED, underline=False)
            else:
                lbl_author = LinkButton(f"by {author_str}", color=ACCENT, underline=True)
            lbl_author.setToolTip(f"Open {author_str}'s profile on sp-mod.com")
            lbl_author.clicked.connect(lambda _m=mod: self.open_author_profile(_m))
            name_layout.addWidget(lbl_author)
        name_layout.addStretch()

        hidden_item = QTableWidgetItem(mod["name"])
        hidden_item.setData(Qt.UserRole, mod)
        self.table_mods.setItem(row, 2, hidden_item)
        self.table_mods.setCellWidget(row, 2, name_widget)

        # Col 3: Version
        ver_str = meta.get("version")
        if not ver_str and mod.get("has_server") and mod.get("server_staged"):
            server_meta = load_mod_meta(mod["server_staged"]) or {}
            ver_str = server_meta.get("version")
        if not ver_str:
            ver_str = "unknown"

        display_ver = f"v{ver_str}" if str(ver_str)[:1].isdigit() else str(ver_str)
        item_ver = QTableWidgetItem(display_ver)
        item_ver.setForeground(QColor(TEXT_MUTED))
        item_ver.setTextAlignment(Qt.AlignCenter)
        info = getattr(self, "update_info", {}).get(mod["name"])
        if info:
            item_ver.setText("")  # the cell widget below draws both versions
            self.table_mods.setRowHeight(row, 66)  # two lines: the current version and the badge under it
            ver_widget = QWidget()
            ver_layout = QVBoxLayout(ver_widget)
            ver_layout.setContentsMargins(4, 2, 4, 2)
            ver_layout.setSpacing(2)
            ver_layout.setAlignment(Qt.AlignCenter)
            lbl_cur = QLabel(display_ver)
            lbl_cur.setAlignment(Qt.AlignCenter)
            lbl_cur.setStyleSheet(f"color: {TEXT_MUTED}; background: transparent;")
            ver_layout.addWidget(lbl_cur)
            badge = QPushButton(f"\u2192 v{info['latest']}")
            badge.setCursor(Qt.PointingHandCursor)
            badge.setFixedHeight(22)
            badge.setToolTip("A newer release is on the Forge. Click to update or skip this version.")
            badge.setStyleSheet(
                f"QPushButton {{ color: {SUCCESS}; background: {SUCCESS_DIM}; border: 1px solid {SUCCESS}; "
                f"border-radius: 6px; padding: 1px 8px; font-weight: 600; font-size: 12px; }}"
                f"QPushButton:hover {{ background: rgba(74, 222, 128, 0.25); }}"
            )
            badge.clicked.connect(lambda _checked=False, m=mod, b=badge: show_update_menu(self, m, b))
            ver_layout.addWidget(badge, 0, Qt.AlignCenter)
            self.table_mods.setCellWidget(row, 3, ver_widget)
        self.table_mods.setItem(row, 3, item_ver)

        # Col 4: Type
        item_type = QTableWidgetItem(mod["type"])
        item_type.setForeground(QColor(TEXT_MUTED))
        item_type.setTextAlignment(Qt.AlignCenter)
        self.table_mods.setItem(row, 4, item_type)

        # Col 5: Fika Status Pill
        f_stat = meta.get("fika_status")
        if not f_stat and mod.get("has_server") and mod.get("server_staged"):
            server_meta = load_mod_meta(mod["server_staged"]) or {}
            f_stat = server_meta.get("fika_status")
        if not f_stat or f_stat == "Unknown":
            matched = installed_entry(meta, mod["name"])
            if matched and matched.get("fika_status") and matched.get("fika_status") != "Unknown":
                f_stat = matched.get("fika_status")
                meta["fika_status"] = f_stat
                if mod.get("client_staged"):
                    save_mod_meta(mod["client_staged"], meta)
                if mod.get("server_staged"):
                    save_mod_meta(mod["server_staged"], meta)

        if not f_stat:
            f_stat = "Unknown"

        fika_widget = QWidget()
        fika_layout = QHBoxLayout(fika_widget)
        fika_layout.setContentsMargins(2, 0, 2, 0)
        fika_layout.setAlignment(Qt.AlignCenter)

        lbl_fika_pill = QLabel()
        lbl_fika_pill.setProperty("pill", "true")
        if "Compatible" in f_stat or f_stat == "Yes":
            lbl_fika_pill.setText("Compatible")
            lbl_fika_pill.setProperty("pill", "success")
        elif "Incompatible" in f_stat or f_stat == "No":
            lbl_fika_pill.setText("Issues")
            lbl_fika_pill.setProperty("pill", "warn")
        else:
            lbl_fika_pill.setText("Unknown")
            lbl_fika_pill.setProperty("pill", "muted")

        fika_layout.addWidget(lbl_fika_pill)
        self.table_mods.setCellWidget(row, 5, fika_widget)

        # Col 6: Action Buttons
        actions_widget = QWidget()
        actions_layout = QHBoxLayout(actions_widget)
        actions_layout.setContentsMargins(2, 2, 2, 2)
        actions_layout.setSpacing(4)
        actions_layout.setAlignment(Qt.AlignCenter)

        btn_folder = QPushButton()
        btn_folder.setIcon(QIcon(_nav_pixmap("folder", size=14, color=TEXT_MUTED)))
        btn_folder.setIconSize(QSize(14, 14))
        btn_folder.setToolTip("Open mod folder in File Manager")
        btn_folder.setProperty("iconBtn", "true")
        btn_folder.clicked.connect(lambda _, m=mod: self.open_mod_folder(m))
        actions_layout.addWidget(btn_folder)

        btn_web = QPushButton()
        btn_web.setIcon(QIcon(_nav_pixmap("external", size=14, color=TEXT_MUTED)))
        btn_web.setIconSize(QSize(14, 14))
        btn_web.setToolTip("Open its source code, or its Forge page when the author linked none")
        btn_web.setProperty("iconBtn", "true")
        btn_web.clicked.connect(lambda _, m=mod: self.open_mod_web(m))
        actions_layout.addWidget(btn_web)

        btn_del = QPushButton()
        btn_del.setIcon(QIcon(_nav_pixmap("trash", size=14, color=DANGER)))
        btn_del.setIconSize(QSize(14, 14))
        btn_del.setToolTip("Delete mod from Stash")
        btn_del.setProperty("iconBtn", "true")
        btn_del.setProperty("danger", "true")
        btn_del.clicked.connect(lambda _, m=mod: self.delete_mod(m))
        actions_layout.addWidget(btn_del)

        self.table_mods.setCellWidget(row, 6, actions_widget)

    self.update_bulk_actions_bar()


def _on_mod_row_checked(self, mod, checked):
    if not hasattr(self, "selected_mod_keys"):
        self.selected_mod_keys = set()
    if checked:
        self.selected_mod_keys.add(mod["name"])
    else:
        self.selected_mod_keys.discard(mod["name"])
    self.update_bulk_actions_bar()


def update_bulk_actions_bar(self):
    selected_mods = self.get_selected_installed_mods()
    cnt = len(selected_mods)
    total_pkgs = len(getattr(self, "all_installed_mods", []))
    if hasattr(self, "lbl_bulk_count"):
        self.lbl_bulk_count.setText(f"{cnt} of {total_pkgs} selected")

    if hasattr(self, "btn_bulk_update"):
        n_upd = sum(1 for m in selected_mods if m["name"] in getattr(self, "update_info", {}))
        self.btn_bulk_update.setText(f"Update ({n_upd})" if n_upd else "Update")
        self.btn_bulk_update.setEnabled(n_upd > 0)

    if hasattr(self, "btn_bulk_enable"):
        self.btn_bulk_enable.setEnabled(cnt > 0)
        self.btn_bulk_disable.setEnabled(cnt > 0)
        self.btn_bulk_delete.setEnabled(cnt > 0)
        self.btn_bulk_files.setEnabled(cnt > 0 or getattr(self, "dep_bulk", False) or bool(self.about_queue))
        exporting = getattr(self, "export_thread", None) is not None
        self.btn_bulk_export.setText("Stop Export" if exporting else "Export Zips")
        self.btn_bulk_export.setEnabled(exporting or cnt > 0)


def _selected_releases(self):
    """{(mod id, version): [name of each selected mod that came in it]}, and the selected mods the Forge can't be asked about."""
    by_part = {part: key for key, parts in stash_by_release().items() for part in parts}
    releases, unknown = {}, []
    for m in self.get_selected_installed_mods():
        keys = {by_part[i[0]] for i in m["client_items"] + m["server_items"] if i[0] in by_part}
        for key in keys:
            releases.setdefault(key, []).append(m["name"])
        if not keys:
            unknown.append(m["name"])
    return releases, unknown


def _name_list(names):
    return html.escape(", ".join(names[:10])) + (f" and {len(names) - 10} more" if len(names) > 10 else "")


def check_files(self):
    """Compare the selected mods with the Forge's list of what their downloads contain, and mark those missing something."""
    if getattr(self, "installing", None):
        self.toast.info("An install is still running. Try again when it is done")
        return
    releases, unknown = _selected_releases(self)
    if not releases:
        self.toast.info("None of these came from the Forge")
        return
    parts, spt = stash_by_release(), forge_version(getattr(self, "installed_spt_ver", None))
    progress = QProgressDialog("Asking the Forge what these mods contain...", "Cancel", 0, len(releases), self)
    progress.setWindowTitle("Check for Missing Files")
    progress.setWindowModality(Qt.WindowModal)
    progress.setMinimumDuration(0)
    progress.setValue(0)
    step = [0]

    def look(stop):
        missing, no_list, error = {}, [], ""
        try:
            found = find_releases(releases, spt, stop)
            for key in releases:
                if stop():
                    break
                files = file_list(key[0], found[key]["id"]) if key in found else []
                if files:
                    missing[key] = missing_files(files, parts[key])
                else:
                    no_list.append(key)
                step[0] += 1
        except Exception as e:  # keep what is known so far
            error = str(e) or "The Forge can't be reached"
        return missing, no_list, error

    def answered(got):
        timer.stop()
        progress.reset()
        if not got or progress.wasCanceled():
            return
        missing, no_list, error = got
        for key, files in missing.items():
            for name in releases[key]:
                self.missing_files.pop(name, None)
                if files:
                    self.missing_files[name] = files
        self.filter_installed_mods(self.installed_search.text())
        lacking = [n for key, files in missing.items() if files for n in releases[key]]
        lines = [f"<b>{len(lacking)}</b> missing files: {_name_list(lacking)}." if lacking else "No missing files found."]
        if no_list:
            lines.append(f"The Forge has no file list for: {_name_list([n for k in no_list for n in releases[k]])}.")
        if unknown:
            lines.append(f"Not from the Forge: {_name_list(unknown)}.")
        if error:
            lines.append(f"Not all were checked. {html.escape(error)}")
        text = "<br><br>".join(lines)
        if not lacking:
            QMessageBox.information(self, "Files Checked", text)
        elif QMessageBox.question(self, "Files Checked", f"{text}<br><br>Download {'it' if len(lacking) == 1 else 'them'} again?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            download_again(self, {k: releases[k] for k, files in missing.items() if files})

    thread = self.run_forge(look, answered)
    timer = QTimer(progress)
    timer.timeout.connect(lambda: progress.setValue(min(step[0], len(releases) - 1)))
    timer.start(200)
    progress.canceled.connect(thread.requestInterruption)


def save_descriptions(self):
    """Keep the author's whole description of each selected mod, or stop doing that. Only when asked to: it is a request per mod."""
    if self.about_queue:
        self.about_queue = []
        _descriptions_done(self, "Stopped.")
        return
    releases, _ = _selected_releases(self)
    parts = stash_by_release()
    queue = list(without_description({k: parts[k] for k in releases}).items())
    if not queue:
        self.toast.info("Their descriptions are already saved" if releases else "None of these came from the Forge")
        return
    minutes = max(1, round(len(queue) / PER_MINUTE))
    if QMessageBox.question(
        self, "Save Full Descriptions?",
        f"This asks the Forge about {len(queue)} mod{'s' if len(queue) != 1 else ''}, one at a time, and takes about {minutes} minute{'s' if minutes != 1 else ''}.<br><br>"
        "You can keep using the app. To stop, open <b>Files</b> again. What is saved stays saved, and the next time goes on from there.",
        QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes,
    ) != QMessageBox.Yes:
        return
    self.about_queue, self.about_total, self.about_saved = queue, len(queue), 0
    self.update_bulk_actions_bar()
    _next_description(self)


def _next_description(self):
    queue = self.about_queue
    if not queue:
        return
    if not getattr(self, "installing", None) and getattr(self, "export_thread", None) is None:  # those show their own progress
        n = self.about_total - len(queue)
        self.show_download_progress(f"Saving descriptions ({n + 1} of {self.about_total})...", 100 * n // self.about_total)
    key, parts = queue[0]

    def look(stop):
        try:
            return fetch_about(f"https://sp-mod.com/mod/{key[0]}", tries=2), ""
        except Exception as e:
            return None, "" if getattr(e, "code", None) == 404 else str(e) or "The Forge can't be reached"  # 404: not there anymore

    def answered(got):
        if self.about_queue is not queue or not got:  # stopped, or another profile now
            return
        found, error = got
        if error:
            self.about_queue = []
            _descriptions_done(self, f"{error} The rest can be saved another time.")
            return
        if found is not None:
            save_description(key, parts, found)
            self.about_saved += 1
        queue.pop(0)
        if queue:
            QTimer.singleShot(500, lambda: _next_description(self) if self.about_queue is queue else None)  # lets a click go first
        else:
            _descriptions_done(self, "")

    self.run_forge(look, answered)


def _descriptions_done(self, why):
    if not getattr(self, "installing", None) and getattr(self, "export_thread", None) is None:
        self.hide_download_progress()
    self.update_bulk_actions_bar()
    gone = self.about_total - self.about_saved if not why else 0
    self.toast.info(f"{self.about_saved} description{'s' if self.about_saved != 1 else ''} saved. {why or (f'{gone} no longer on the Forge.' if gone else '')}".strip())


def download_again(self, releases=None):
    """Get the same versions once more: files the stash never kept come along, and your edited settings stay."""
    if getattr(self, "installing", None):
        self.toast.info("An install is still running. Try again when it is done")
        return
    unknown = []
    if releases is None:
        releases, unknown = _selected_releases(self)
    if not releases:
        self.toast.info("None of these came from the Forge")
        return
    spt = forge_version(getattr(self, "installed_spt_ver", None))
    self.show_download_progress("Looking up these versions...")

    def found_them(found):
        self.hide_download_progress()
        if found is None:
            QMessageBox.warning(self, "Download Again", "The Forge can't be reached right now.")
            return
        gone = [n for k in releases if k not in found for n in releases[k]]
        queue, parts = [], stash_by_release()
        for key, r in found.items():
            metas = [load_mod_meta(p) or {} for p in parts.get(key, ())]
            meta = next((m for m in metas if not m.get("bundled_in")), None) or (metas[0]["bundled_in"] if metas else None)
            if meta:
                queue.append({**meta, "creator": meta.get("author", ""), "download_url": r["link"], "version": key[1], "resolved": True})
        lines = [f"Download {len(queue)} mod{'s' if len(queue) != 1 else ''} again, in the same version? That is about {human_size(sum(r['size'] for r in found.values()))}."
                 if queue else "None of these versions are on the Forge anymore."]
        if gone and queue:
            lines.append(f"These versions are not on the Forge anymore, so they stay as they are: {_name_list(gone)}.")
        if unknown:
            lines.append(f"Not from the Forge: {_name_list(unknown)}.")
        if not queue:
            QMessageBox.information(self, "Download Again", "<br><br>".join(lines))
            return
        lines.append("Settings you changed stay, and mods that are off stay off.")
        if QMessageBox.question(self, "Download Again", "<br><br>".join(lines), QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        for key in found:
            for name in releases[key]:
                self.missing_files.pop(name, None)
        self.dep_bulk = True
        self.start_dependency_queue_download(queue, None, enable=False)
        self.dep_said = "Downloaded again"
        self.update_bulk_actions_bar()

    def look(stop):
        try:
            return find_releases(releases, spt, stop)
        except Exception:
            return None

    self.run_forge(look, found_them)


def remember_needs(self):
    """Save what the installed mods need while the Forge can still say. Asks only about mods where that isn't known."""
    spt = forge_version(getattr(self, "installed_spt_ver", None))
    asked = self.__dict__.setdefault("needs_asked", set())  # the Forge didn't know these, so don't ask all day
    if getattr(self, "installing", None) or getattr(self, "export_thread", None) is not None or getattr(self, "needs_running", False):
        return
    if not spt or not stash_by_release():
        self.show_info("")
        return
    save_sources()
    stash = paths.STAGED_CLIENT
    releases = {k: p for k, p in unknown_needs().items() if k not in asked}
    if not releases:
        _show_saved(self)
        return
    self.needs_running = True
    self.show_info("wait")
    self.show_activity()
    answer = []

    def look(stop):
        try:
            return fetch_needs(releases, spt, stop)
        except Exception:
            return None  # try again later

    def answered(needs):
        if needs is not None and stash == paths.STAGED_CLIENT:  # still the same profile
            save_needs(releases, needs)
            asked.update(releases.keys() - needs.keys())
            answer.append(needs)

    def ended():
        self.needs_running = False
        self.show_activity()
        if stash == paths.STAGED_CLIENT:
            _show_saved(self) if answer else self.show_info("failed")

    self.run_forge(look, answered).finished.connect(ended)


def _show_saved(self):
    """Say that the mods' info is saved, unless the mod list, which has their source links, is still loading."""
    thread = getattr(self, "rss_thread", None)
    if thread is not None and thread.isRunning() and not thread.dropped:
        self.show_info("wait")  # its end starts remember_needs again
        return
    if not has_links(forge_version(self.installed_spt_ver)):
        self.show_info("links")
        return
    gone = sorted({(load_mod_meta(parts[0]) or {}).get("title") or parts[0].name for parts in unknown_needs().values()})
    names = ", ".join(gone[:10]) + (f" and {len(gone) - 10} more" if len(gone) > 10 else "")
    self.show_info("saved", f"You can export them now. The Forge doesn't say what these need: {names}" if gone else "You can export them now")


def export_selected(self):
    """Save the selected mods as .zip files in a folder the user picks, in a subfolder named after the profile."""
    if getattr(self, "export_thread", None) is not None:
        self.export_thread.requestInterruption()
        self.btn_bulk_export.setEnabled(False)
        return
    mods = [(m["name"], [i[0] for i in m["client_items"] + m["server_items"]]) for m in self.get_selected_installed_mods()]
    mods = [(name, parts) for name, parts in mods if not all(map(is_leftover, parts))]
    cfg = load_config()
    folder = QFileDialog.getExistingDirectory(self, "Where should the .zip files go?", cfg.get("export_dir") or str(Path.home())) if mods else ""
    if not folder:
        return
    cfg["export_dir"] = folder
    save_config(cfg)
    spt = forge_version(getattr(self, "installed_spt_ver", None)) or ""
    target = profile_folder(folder, cfg.get("active_profile") or "Default")
    self.export_thread = ExportThread(mods, target, spt, self)
    self.export_thread.progress.connect(lambda n, title: self.show_download_progress(f"Exporting {title} ({n + 1} of {len(mods)})...", 100 * n // len(mods)))
    self.export_thread.done.connect(lambda n, failed, unsure: _exported(self, n, failed, unsure, len(mods), target))
    self.update_bulk_actions_bar()
    self.show_download_progress("Reading what these mods need...")
    self.export_thread.start()


def _exported(self, written, failed, unsure, total, target):
    self.export_thread.wait()
    self.export_thread = None
    self.hide_download_progress()
    self.update_bulk_actions_bar()
    if failed:
        lines = "<br>".join(f"- {html.escape(t)}: {html.escape(why)}" for t, why in failed[:15])
        more = f"<br>- and {len(failed) - 15} more" if len(failed) > 15 else ""
        QMessageBox.warning(self, "Some Mods Were Not Exported", f"{written} of {total} exported to {html.escape(str(target))}.<br><br>{lines}{more}")
    elif written < total:
        self.toast.info(f"Stopped. {written} of {total} exported to {target}")
    elif unsure:
        QMessageBox.warning(
            self,
            "Exported Without Some Dependencies",
            f"{written} exported to {html.escape(str(target))}.<br><br>The Forge didn't say what {unsure} of them need, so that isn't in their "
            ".zip files. They still install. Export them again while the Forge is online to add it.",
        )
    else:
        self.toast.success(f"{written} exported to {target}")


def get_selected_installed_mods(self):
    selected_keys = getattr(self, "selected_mod_keys", set())
    return [m for m in getattr(self, "all_installed_mods", []) if m["name"] in selected_keys]


def select_all_installed_mods(self):
    self.selected_mod_keys = set(m["name"] for m in getattr(self, "all_installed_mods", []))
    if hasattr(self, "row_checkboxes"):
        for chk, _ in self.row_checkboxes:
            chk.blockSignals(True)
            chk.setChecked(True)
            chk.blockSignals(False)
    self.update_bulk_actions_bar()


def deselect_all_installed_mods(self):
    self.selected_mod_keys = set()
    if hasattr(self, "row_checkboxes"):
        for chk, _ in self.row_checkboxes:
            chk.blockSignals(True)
            chk.setChecked(False)
            chk.blockSignals(False)
    self.update_bulk_actions_bar()


def bulk_enable_selected(self):
    selected = self.get_selected_installed_mods()
    if not selected:
        return

    enabled_count = 0
    for mod in selected:
        if mod.get("disabled", False):
            client_items = mod.get("client_items", [])
            server_items = mod.get("server_items", [])
            for item, live_link, _ in client_items:
                create_relative_symlink(item, live_link)
            for item, live_link, _ in server_items:
                create_relative_symlink(item, live_link)
            enabled_count += 1

    self.load_installed_mods()
    if hasattr(self, "toast"):
        self.toast.success(f"Enabled {enabled_count} mod package(s)!")
    else:
        QMessageBox.information(self, "Bulk Enable Complete", f"Enabled <b>{enabled_count}</b> mod package(s)!")


def bulk_disable_selected(self):
    selected = self.get_selected_installed_mods()
    if not selected:
        return

    disabled_count = 0
    for mod in selected:
        if not mod.get("disabled", False):
            client_items = mod.get("client_items", [])
            server_items = mod.get("server_items", [])
            for _, live_link, _ in client_items:
                remove_path(live_link)
            for _, live_link, _ in server_items:
                remove_path(live_link)
            disabled_count += 1

    self.load_installed_mods()
    if hasattr(self, "toast"):
        self.toast.info(f"⏸ Disabled {disabled_count} mod package(s)!")
    else:
        QMessageBox.information(self, "Bulk Disable Complete", f"⏸ Disabled <b>{disabled_count}</b> mod package(s)!")


def bulk_delete_selected(self):
    selected = self.get_selected_installed_mods()
    if not selected:
        return

    names = "\n".join(f"• {m['name']}" for m in selected[:15])
    extra = f"\n...and {len(selected) - 15} more" if len(selected) > 15 else ""
    reply = QMessageBox.question(
        self,
        "Delete Selected Mods?",
        f"Are you sure you want to PERMANENTLY delete <b>{len(selected)} selected mod package(s)</b>?\n\n"
        f"{names}{extra}\n\n"
        f"This will delete all staged files and live symlinks.",
        QMessageBox.Yes | QMessageBox.No,
    )
    if reply == QMessageBox.Yes:
        for mod in selected:
            purge_mod_files_and_symlinks(mod)

        self.selected_mod_keys = set()
        self.load_installed_mods()
        if hasattr(self, "toast"):
            self.toast.error(f"Deleted {len(selected)} mod package(s)!")
        else:
            QMessageBox.information(self, "Bulk Delete Complete", f"Deleted <b>{len(selected)}</b> mod package(s)!")


def open_author_profile(self, mod):
    _with_author_url(self, mod, lambda url: QDesktopServices.openUrl(QUrl(url)))


def _with_author_url(self, mod, use):
    """Call use(url) with the author's profile page (or a search for them): at once if known, else when the Forge answers."""
    name = mod["name"]
    if name in self.author_urls:
        return use(self.author_urls[name])

    def got(url):
        if url and "/user/" in url:  # the search page is only a stand-in: ask again next time
            self.author_urls[name] = url
        if url:
            use(url)

    asked = {"name": name, "staged_path": mod.get("staged_path")}
    self.run_forge(lambda stop: resolve_author_profile_url(asked), got)


def open_mod_folder(self, mod):
    staged_p = mod.get("staged_path")
    if staged_p and staged_p.exists():
        folder_to_open = staged_p if staged_p.is_dir() else staged_p.parent
        try:
            subprocess.Popen(["xdg-open", str(folder_to_open)], env=external_env())
        except Exception as e:
            QMessageBox.warning(self, "Open Folder Error", f"Could not open file manager: {e}")


def open_mod_web(self, mod):
    meta = load_mod_meta(mod.get("staged_path")) or {}
    matched = installed_entry(meta, mod["name"])
    link = source_link(matched, meta.get("forge")) or meta.get("link") or (matched.get("link") if matched else None)
    if not link:
        query = urllib.parse.quote(mod["name"])
        link = f"https://sp-mod.com/mods?query={query}"
    QDesktopServices.openUrl(QUrl(link))


def _render_installed_detail_html(self, mod, matched, desc_html):
    meta = load_mod_meta(mod.get("staged_path")) or {}
    author = meta.get("author") or "Community"
    if matched:
        if not author or author == "Community":
            author = matched.get("creator") or author

    ver = meta.get("version") or "unknown"
    spt_ver = meta.get("spt_version") or (matched.get("spt_version") if matched else "")
    cat = matched.get("category", "Other") if matched else "Other"

    disabled = mod.get("disabled", False)
    status_text = "Disabled" if disabled else "Enabled"
    status_color = DANGER if disabled else SUCCESS

    mod_type = "Client/Server"
    if mod.get("has_client") and not mod.get("has_server"):
        mod_type = "Client"
    elif mod.get("has_server") and not mod.get("has_client"):
        mod_type = "Server"

    fika = meta.get("fika_status", "Unknown")
    if "Compatible" in fika:
        fika_color = SUCCESS
    elif "Incompatible" in fika:
        fika_color = DANGER
    else:
        fika_color = WARNING

    web_url = self.author_urls.get(mod["name"], "") if author != "Community" else ""
    mod_link = (matched or meta).get("link") or ""

    saved = meta.get("forge") or {}
    source, license_name = source_link(matched, saved), (matched or {}).get("license") or saved.get("license")

    open_page_html = (
        f"<a href=\"{html.escape(source or mod_link)}\" style=\"display:inline-block; background-color:rgba(124,140,255,0.10); border:1px solid rgba(124,140,255,0.25); border-radius:6px; padding:6px 12px; color:{ACCENT}; text-decoration:none; font-weight:600; font-size:12px; margin-bottom:14px;\">{'Source Code' if source else 'Forge Page'}</a>"
        if source or mod_link else ""
    )

    spt_row = f"<tr><td style=\"color:{TEXT_MUTED};\"><b>SPT Version:</b></td><td>{html.escape(spt_ver)}</td></tr>" if spt_ver else ""

    def row(name, value):
        return f"<tr><td style=\"color:{TEXT_MUTED};\"><b>{name}:</b></td><td>{value}</td></tr>"

    source_row = ""
    if source:
        shown = html.escape(re.sub(r"^https?://(www\.)?", "", source))
        source_row = row("Source", f"<a href=\"{html.escape(source)}\" style=\"color:{ACCENT};\">{shown}</a>")
        if mod_link:
            source_row += row("Forge", f"<a href=\"{html.escape(mod_link)}\" style=\"color:{TEXT_MUTED};\">Mod page</a>")
    if isinstance(license_name, str):
        source_row += row("License", html.escape(license_name))
    author_link = f"| <a href=\"{html.escape(web_url)}\" style=\"color:{ACCENT};\">Author profile</a>" if web_url else ""

    return f"""<div style=\"color:{TEXT}; font-size:13px; line-height:1.5;\">
        <h2 style=\"margin:0 0 6px 0; font-size:17px;\">{html.escape(mod['name'])} <span style=\"color:{ACCENT};\">v{html.escape(ver)}</span></h2>
        <p style=\"color:{TEXT_MUTED}; margin:0 0 10px 0;\">by <span style=\"color:{ACCENT};\">{html.escape(author)}</span> {author_link}</p>
        {open_page_html}
        <div style=\"background-color:{BG}; border:1px solid {SURFACE_2}; border-radius:8px; padding:10px; margin:12px 0 12px 0;\">
            <table style=\"width:100%; font-size:12px; color:{TEXT}; border-collapse:collapse;\">
                <tr><td style=\"color:{TEXT_MUTED}; width:100px;\"><b>Status:</b></td><td><span style=\"color:{status_color}; font-weight:600;\">{status_text}</span></td></tr>
                <tr><td style=\"color:{TEXT_MUTED};\"><b>Type:</b></td><td>{html.escape(mod_type)}</td></tr>
                <tr><td style=\"color:{TEXT_MUTED};\"><b>Category:</b></td><td>{html.escape(cat)}</td></tr>
                {spt_row}
                <tr><td style=\"color:{TEXT_MUTED};\"><b>Fika:</b></td><td><span style=\"color:{fika_color}; font-weight:600;\">{html.escape(fika)}</span></td></tr>
                {source_row}
            </table>
        </div>
        {desc_html}
    </div>"""


def _on_full_description_fetched(self, mod_name, full_desc):
    if not self._installed_detail_popup or not self._installed_detail_popup.isVisible():
        return
    current = getattr(self, "current_selected_installed_mod", None)
    if not current or current.get("name") != mod_name:
        return
    if not full_desc:
        return  # the summary stays
    matched = installed_entry(load_mod_meta(current.get("staged_path")), mod_name)
    self._detail_body = full_desc
    self.installed_detail.setHtml(self._render_installed_detail_html(current, matched, self._detail_body))


def show_installed_mod_detail(self, mod):
    matched = installed_entry(load_mod_meta(mod.get("staged_path")), mod["name"])
    desc_html = matched.get("description", "") if matched else ""

    # Strip the cached catalog wrapper (image, title, author, hr) and leave only the body excerpt.
    desc_html = re.sub(r'<img[^>]*>', '', desc_html, flags=re.IGNORECASE)
    desc_html = re.sub(r"<div[^>]*margin-bottom:\s*12px[^>]*>[\\s\\S]*?</div>", '', desc_html, count=1, flags=re.IGNORECASE)
    desc_html = re.sub(r'<div[^>]*>\s*</div>', '', desc_html, flags=re.IGNORECASE)
    desc_html = re.split(r'<hr\s*/?>', desc_html, maxsplit=1, flags=re.IGNORECASE)[-1]
    desc_html = re.sub(r'<p[^>]*>\s*<a[^>]*href=[^>]*sp-mod\.com[^>]*>.*?</a>\s*</p>', '', desc_html, count=1, flags=re.IGNORECASE | re.DOTALL)
    text = html.unescape(re.sub(r"<[^>]+>", "", desc_html)).strip()
    self._detail_body = f"<p>{html.escape(text)}</p>" if text else ""
    own = load_mod_meta(mod.get("staged_path")) or {}
    saved = (own.get("forge") or {}).get("about") if not own.get("bundled_in") else None
    if saved and isinstance(saved, str):
        self._detail_body = clean_author_html(saved)  # again: it may come from someone else's .zip

    mod_link = matched.get("link", "") if matched else ""

    if not self._installed_detail_popup:
        self._installed_detail_popup = QFrame(self.tab_installed)
        self._installed_detail_popup.setObjectName("modDetailPopup")
        self._installed_detail_popup.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint)
        self._installed_detail_popup.setStyleSheet(f"""
            QFrame#modDetailPopup {{
                background-color: {SURFACE};
                border: 1px solid {BORDER};
                border-radius: 12px;
            }}
            QFrame#modDetailPopup QLabel {{
                background: transparent;
                border: none;
            }}
        """)
        self._installed_detail_popup.setFixedSize(420, 520)
        popup_layout = QVBoxLayout(self._installed_detail_popup)
        popup_layout.setContentsMargins(12, 12, 12, 12)
        popup_layout.setSpacing(0)

        self.installed_detail = DetailBrowser(self._installed_detail_popup)
        self.installed_detail.setOpenExternalLinks(True)
        self.installed_detail.setStyleSheet(f"background-color: transparent; border: none; color: {TEXT}; padding: 0px;")
        popup_layout.addWidget(self.installed_detail)

    self.installed_detail.setHtml(self._render_installed_detail_html(mod, matched, self._detail_body))

    cursor_pos = QCursor.pos()
    self._installed_detail_popup.move(cursor_pos.x() + 16, cursor_pos.y() + 12)
    self._installed_detail_popup.show()
    self._installed_detail_popup.raise_()
    self._installed_detail_popup.activateWindow()

    self.current_selected_installed_mod = mod

    if mod_link and not saved:
        self.run_forge(lambda stop: fetch_about(mod_link).get("about"), lambda about: self._on_full_description_fetched(mod["name"], about))

    def show_author(_url):
        if self._installed_detail_popup.isVisible() and self.current_selected_installed_mod is mod:
            self.installed_detail.setHtml(self._render_installed_detail_html(mod, matched, self._detail_body))

    if mod["name"] not in self.author_urls:
        _with_author_url(self, mod, show_author)



def show_installed_table_context_menu(self, pos):
    item = self.table_mods.itemAt(pos)
    if not item:
        return
    row = item.row()
    mod_item = self.table_mods.item(row, 2)
    if not mod_item:
        return
    mod = mod_item.data(Qt.UserRole)
    if not mod:
        return

    menu = QMenu(self)
    menu.setStyleSheet(f"""
        QMenu {{ background-color: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 8px; padding: 6px; }}
        QMenu::item {{ padding: 8px 24px; border-radius: 4px; font-weight: 500; }}
        QMenu::item:selected {{ background-color: {SURFACE_2}; color: {ACCENT}; }}
        QMenu::separator {{ height: 1px; background-color: {BORDER}; margin: 4px 0px; }}
    """)

    act_open_folder = menu.addAction("Open Folder in File Manager")
    act_open_web = menu.addAction("Open Source Code or Web Page")

    meta = load_mod_meta(mod["staged_path"]) or {}
    author_str = meta.get("author")
    if not author_str or author_str == "Community":
        matched = installed_entry(meta, mod["name"])
        if matched:
            author_str = matched.get("creator")

    act_author_search = None
    if author_str and author_str != "Community":
        act_author_search = menu.addAction(f"Open {author_str}'s Profile on sp-mod.com")

    menu.addSeparator()

    is_disabled = mod.get("disabled", False)
    act_toggle = menu.addAction("Enable Mod" if is_disabled else "Disable Mod")
    act_check_upd = menu.addAction("Check for Updates")
    tracked = mod.get("track_updates", True)
    act_track = menu.addAction("Stop Checking This Mod for Updates" if tracked else "Check This Mod for Updates Again")
    menu.addSeparator()

    act_copy_path = menu.addAction("Copy Path to Clipboard")
    menu.addSeparator()

    act_delete = menu.addAction("Delete Mod Package")

    global_pos = self.table_mods.viewport().mapToGlobal(pos)
    action = menu.exec(global_pos)
    if not action:
        return

    if action == act_open_folder:
        self.open_mod_folder(mod)
    elif action == act_open_web:
        self.open_mod_web(mod)
    elif act_author_search and action == act_author_search:
        self.open_author_profile(mod)
    elif action == act_toggle:
        self.toggle_mod(mod)
    elif action == act_check_upd:
        self.check_installed_mod_updates(sync=True)
    elif action == act_track:
        set_update_tracking(self, mod, not tracked)
    elif action == act_copy_path:
        staged_p = mod.get("staged_path")
        if staged_p:
            QApplication.clipboard().setText(str(staged_p))
            if hasattr(self, "toast"):
                self.toast.info("Path copied to clipboard")
            else:
                QMessageBox.information(self, "Copied Path", f"Path copied to clipboard:\n\n{staged_p}")
    elif action == act_delete:
        self.delete_mod(mod)


def set_update_tracking(self, mod, track):
    """Turn Forge lookups and update checks on or off for every part of an installed mod."""
    for item in mod.get("client_items", []) + mod.get("server_items", []):
        staged = item[0]
        meta = load_mod_meta(staged) or {}
        if track:
            meta.pop("check_updates", None)
        else:
            meta["check_updates"] = False
        save_mod_meta(staged, meta)
    if hasattr(self, "toast"):
        self.toast.info(f"{mod['name']}: update checks {'on' if track else 'off (pinned)'}")
    self.load_installed_mods()


def show_bundle_info(self, mod):
    b = mod.get("bundled_in") or {}
    meta = load_mod_meta(mod["staged_path"]) or {}
    box = QMessageBox(self)
    box.setIcon(QMessageBox.Information)
    box.setWindowTitle("Part of a bundle")
    ver = f" v{html.escape(str(b.get('version')))}" if b.get("version") else ""
    box.setText(
        f"<b>{html.escape(mod['name'])}</b> came inside <b>{html.escape(str(b.get('title', 'another mod')))}</b>{ver}.<br><br>"
        "The bundle ships its own copy of this mod, so its version can differ from the standalone release on the "
        "Forge. It is not checked for updates on its own; it updates when its bundle does."
    )
    open_bundle = open_standalone = None
    if b.get("link"):
        open_bundle = box.addButton("Open the bundle's page", QMessageBox.ActionRole)
    if meta.get("link") and meta.get("link") != b.get("link"):
        open_standalone = box.addButton("Open its own Forge page", QMessageBox.ActionRole)
    box.addButton("Close", QMessageBox.RejectRole)
    box.exec()
    clicked = box.clickedButton()
    if open_bundle is not None and clicked is open_bundle:
        QDesktopServices.openUrl(QUrl(b["link"]))
    elif open_standalone is not None and clicked is open_standalone:
        QDesktopServices.openUrl(QUrl(meta["link"]))


def _compute_updates(self):
    """Find which installed mods have a newer release (offline), show that, then narrow it down with the Forge."""
    result = find_mod_updates(getattr(self, "all_installed_mods", []), getattr(self, "installed_spt_ver", None))
    self.offline_updates, self.update_summary = result["updates"], result
    self.offline_skipped, self.offline_hidden = result["skipped"], result["hidden"]
    _apply_forge_releases(self)
    _start_forge_refine(self)


def _forge_releases(self, info):
    """The Forge's compatible releases (newest first) for an update candidate if it ever answered, else None.

    An expired answer is still used: it keeps showing until the refresh that replaces it finishes (or fails)."""
    mod_id, spt = mod_id_from_link(info["link"]), getattr(self, "installed_spt_ver", None)
    answer = update_answer(mod_id, info.get("compare_current"), spt, self.update_summary.get("installed", {}))
    return last_releases(mod_id, spt) if answer is None else answer


def _apply_forge_releases(self):
    """update_info = the offline updates, retargeted to the newest compatible release wherever the Forge has answered.

    A mod whose newest release the offline rule hid (its badge is below your SPT) is offered too when the Forge has an
    older release that fits and is newer than the installed one. Reads only what is already cached, so redrawing never
    asks the Forge anything."""
    updates, no_compat, blocked = {}, [], {}
    for name, info in {**self.offline_skipped, **self.offline_hidden, **self.offline_updates}.items():
        releases = _forge_releases(self, info)
        if releases is None:  # not answered (yet, or it failed): keep the offline result (a skipped or hidden one stays so)
            if name in self.offline_updates:
                updates[name] = info
            continue
        best = releases[0] if releases else None
        if best is None:
            if name in self.offline_updates:
                no_compat.append(name)
        elif is_version_newer(best["version"], info.get("compare_current", info["current"])) and info.get("skip_version") != best["version"]:
            if best.get("blocked_by"):
                blocked[name] = f"{name} {best['version']} would break {', '.join(b['name'] for b in best['blocked_by'])}"
            else:
                updates[name] = dict(info, latest=best["version"], download_url=best["link"], resolved=True)
    self.update_info = updates
    self.update_summary["no_compatible"] = no_compat
    self.update_summary["needs_other_spt"] = [n for n in self.offline_hidden if n not in updates and n not in blocked]
    self.update_summary["blocked"] = list(blocked.values())
    result, n = self.update_summary, len(updates)
    if hasattr(self, "chip_updates"):
        self.chip_updates.setText(f"Updates {n}" if n else "Updates")
        notes = []
        if result["unknown"]:
            notes.append(f"{len(result['unknown'])} mod(s) have no readable version and are not compared.")
        if result["pinned"]:
            notes.append(f"{result['pinned']} pinned mod(s) are not checked.")
        if result["bundled"]:
            notes.append(f"{result['bundled']} bundled mod(s) update with their bundle.")
        if result["needs_other_spt"]:
            notes.append(_other_spt_note(result["needs_other_spt"]))
        if result["no_compatible"]:
            notes.append(_other_spt_note(result["no_compatible"], "not compatible with your SPT version"))
        if result["blocked"]:
            notes.append(_blocked_note(result["blocked"]))
        self.chip_updates.setToolTip("\n".join(notes) or "Mods with a newer release on the Forge")
    if hasattr(self, "btn_update_all"):
        self.btn_update_all.setText(f"Update All ({n})" if n else "Update All")
        self.btn_update_all.setEnabled(n > 0)


def _start_forge_refine(self):
    """When a mod has a newer release (offered, skipped or hidden by the offline rule), ask the Forge in the background
    which updates fit: one request for all installed mods, and one more for each such mod it left out."""
    spt = forge_version(getattr(self, "installed_spt_ver", None))
    installed = self.update_summary.get("installed", {})
    newer = {(mod_id_from_link(u["link"]), u.get("compare_current")) for u in (*self.offline_updates.values(), *self.offline_skipped.values(), *self.offline_hidden.values())}

    pending = [i for i, v in newer if spt and i is not None and update_answer(i, v, spt, installed, fresh=True) is None and cached_releases(i, spt) is None]
    if not pending:
        return
    if getattr(self, "forge_refining", False):
        self.forge_refine_again = True  # something changed while asking: look again when it is done
        return
    self.forge_refining = True
    self.show_activity()

    def ask(stop):
        answered = check_updates(installed, spt, stop=stop)
        if answered is None:
            return  # the offline result stays, rather than asking mod by mod
        for mod_id in sorted(set(pending) - answered):
            if stop():
                break
            compatible_releases(mod_id, spt, stop=stop)

    def done(_):
        self.forge_refining = False
        before = dict(self.update_info)
        _apply_forge_releases(self)
        if self.update_info != before:  # redrawing rebuilds the table: keep the scroll position
            bar = self.table_mods.verticalScrollBar()
            pos = bar.value()
            self.filter_installed_mods(self.installed_search.text())
            self.table_mods.doItemsLayout()  # so the scroll range is back before the position is
            bar.setValue(pos)
        if self.__dict__.pop("forge_refine_again", False):
            _start_forge_refine(self)
        self.show_activity()

    self.run_forge(ask, done)


def _blocked_note(blocked):
    return "Held back: " + "; ".join(blocked[:5]) + (f"; +{len(blocked) - 5} more" if len(blocked) > 5 else "") + "."


def _other_spt_note(names, why="not listed for your SPT version"):
    shown = ", ".join(names[:5]) + (f" +{len(names) - 5} more" if len(names) > 5 else "")
    return (
        f"Not offered, {why}: {shown}. "
        'To install one by hand, pick another SPT version in Browse; it asks first.'
    )


def refresh_update_badges(self):
    """Recompute updates (e.g. after the catalog synced) and redraw the table."""
    _compute_updates(self)
    self.filter_installed_mods(self.installed_search.text())


def _updates_message(self):
    n = len(self.update_info)
    msg = f"{n} update(s) available" if n else "All mods with a known version are up to date"
    if self.update_summary["needs_other_spt"]:
        msg += ". " + _other_spt_note(self.update_summary["needs_other_spt"])
    if self.update_summary["no_compatible"]:
        msg += ". " + _other_spt_note(self.update_summary["no_compatible"], "not compatible with your SPT version")
    if self.update_summary.get("blocked"):
        msg += ". " + _blocked_note(self.update_summary["blocked"])
    return msg


def check_installed_mod_updates(self, *args, sync=False):
    """Say which updates are available. When the user asked for it (sync), first read the Forge's newest listing pages:
    the catalog only knows the releases it last synced, and updates are judged against it."""
    if not getattr(self, "all_installed_mods", None):
        self.load_installed_mods()
    else:
        refresh_update_badges(self)
    if not sync:
        self.toast.info(_updates_message(self))
        return
    self.toast.info("Checking the Forge for new releases...")
    failed = []
    self.fetch_remote_mods()
    self.rss_thread.error.connect(failed.append)
    # `fetched` (which redraws the badges) is delivered before `finished`
    self.rss_thread.finished.connect(
        lambda: self.toast.info(("Couldn't reach the Forge, so this is what the catalog already knew. " if failed else "") + _updates_message(self))
    )


def update_mods(self, mods):
    """Queue the given installed mods for update. Reuses the download queue that presets use (no dialog per mod)."""
    queue = []
    for m in mods:
        info = self.update_info.get(m["name"])
        if info and info["download_url"]:
            queue.append({"title": info["title"], "download_url": info["download_url"], "link": info["link"],
                          "version": info["latest"], "resolved": info.get("resolved", False)})
    if not queue:
        self.toast.info("No updates to install")
        return
    self.start_dependency_queue_download(queue, None)


def update_all_mods(self):
    update_mods(self, [m for m in self.all_installed_mods if m["name"] in self.update_info])


def update_selected_mods(self):
    update_mods(self, [m for m in self.get_selected_installed_mods() if m["name"] in self.update_info])


def skip_update_version(self, mod):
    """Stop offering the current latest release of this mod (it comes back when a newer one appears)."""
    info = self.update_info.get(mod["name"])
    if not info:
        return
    for item in mod.get("client_items", []) + mod.get("server_items", []):
        meta = load_mod_meta(item[0]) or {}
        meta["skip_version"] = info["latest"]
        meta["skip_latest"] = {**self.offline_skipped, **self.offline_hidden, **self.offline_updates}[mod["name"]]["latest"]  # what the catalog said, if the Forge can't be asked
        save_mod_meta(item[0], meta)
    self.toast.info(f"Skipped v{info['latest']} of {mod['name']}")
    refresh_update_badges(self)


def show_update_menu(self, mod, anchor):
    info = self.update_info.get(mod["name"])
    if not info:
        return
    menu = QMenu(self)
    menu.setStyleSheet(f"""
        QMenu {{ background-color: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 8px; padding: 6px; }}
        QMenu::item {{ padding: 8px 24px; border-radius: 4px; font-weight: 500; }}
        QMenu::item:selected {{ background-color: {SURFACE_2}; color: {ACCENT}; }}
    """)
    act_update = menu.addAction(f"Update to v{info['latest']}")
    act_skip = menu.addAction("Skip this version")
    act_skip.setToolTip("Some plugins report an older version inside the file than the release they shipped in.")
    action = menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))
    if action == act_update:
        update_mods(self, [mod])
    elif action == act_skip:
        skip_update_version(self, mod)


def filter_installed_mods(self, text=None):
    query = (text if text is not None else self.installed_search.text()).lower().strip()
    mode = getattr(self, "current_filter_mode", "all")

    filtered = []
    for m in getattr(self, "all_installed_mods", []):
        if query and query not in m["name"].lower() and query not in m["type"].lower():
            continue

        if mode == "enabled" and m.get("disabled", False):
            continue
        elif mode == "client" and not m.get("has_client", False):
            continue
        elif mode == "server" and not m.get("has_server", False):
            continue
        elif mode == "updates" and m["name"] not in getattr(self, "update_info", {}):
            continue
        elif mode == "fika":
            meta = load_mod_meta(m.get("staged_path")) if m.get("staged_path") else {}
            f_stat = meta.get("fika_status", "")
            if not ("Compatible" in f_stat or f_stat == "Yes" or "fika" in m["name"].lower()):
                continue

        filtered.append(m)

    self.render_installed_mods(filtered)


def toggle_mod(self, mod):
    """Disable a mod, or enable it once the Forge has said which dependencies it needs."""
    name = mod["name"]
    if name in self.enabling:
        return
    meta = load_mod_meta(mod.get("staged_path")) or {}
    matched = mod["disabled"] and installed_entry(meta, name)
    saved = saved_dependencies(meta) if mod["disabled"] else None
    if not matched:
        return _toggle_mod(self, mod, saved or [])
    self.enabling.add(name)

    def fetched(deps):
        self.enabling.discard(name)
        _toggle_mod(self, mod, deps or [])

    def look(stop):
        errors = []
        deps = fetch_mod_dependencies_sync({"link": matched["link"], "version": meta.get("version")}, errors)
        return saved if errors else deps

    self.run_forge(look, fetched)


def _toggle_mod(self, mod, deps):
    try:
        if mod["disabled"]:
            if deps:
                staged_disabled_deps = [d for d in deps if d.get("status") == "STAGED_DISABLED"]
                if staged_disabled_deps:
                    dep_names = "\n".join(f"• {d['title']}" for d in staged_disabled_deps)
                    reply = QMessageBox.question(
                        self,
                        "Enable Required Dependencies?",
                        f"<b>{mod['name']}</b> requires the following dependency mod(s) which are currently disabled in your Stash:\n\n"
                        f"{dep_names}\n\n"
                        f"Would you like to enable these dependencies as well?",
                        QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
                    )
                    if reply == QMessageBox.Cancel:
                        return
                    if reply == QMessageBox.Yes:
                        for d in staged_disabled_deps:
                            dep_p = d["path"]
                            is_srv = "server" in str(dep_p).lower()
                            link_p = (paths.SERVER_MODS_DIR if is_srv else paths.CLIENT_MODS_DIR) / dep_p.name
                            remove_path(link_p)
                            create_relative_symlink(dep_p, link_p)

            client_items = mod.get("client_items", [])
            server_items = mod.get("server_items", [])

            for item, live_link, _ in client_items + server_items:
                if item.exists():  # it may have been deleted while the Forge was asked
                    create_relative_symlink(item, live_link)

            if hasattr(self, "toast"):
                self.toast.success(f"Enabled {mod['name']}")
        else:
            client_items = mod.get("client_items", [])
            server_items = mod.get("server_items", [])

            for _, live_link, _ in client_items:
                remove_path(live_link)

            for _, live_link, _ in server_items:
                remove_path(live_link)

            if hasattr(self, "toast"):
                self.toast.info(f"Disabled {mod['name']}")

        self.load_installed_mods()
    except Exception as e:
        QMessageBox.critical(self, "Error", f"Failed to toggle mod: {e}")


AUDIT_BATCH = 50  # mods asked about in one request: keeps the address a sane length


def audit_installed_dependencies(self):
    if not hasattr(self, "all_installed_mods") or not self.all_installed_mods:
        if hasattr(self, "toast"):
            self.toast.info("No installed mods found to audit.")
        else:
            QMessageBox.information(self, "Audit Dependencies", "No installed mods found to audit.")
        return

    saved = {}  # {mod: what it needs, from the .zip it was restored from}
    wanted, newest = {}, {}  # {mod: (Forge id, installed version)}, {mod: (Forge id, newest version)}
    for mod in self.all_installed_mods:
        if not mod.get("track_updates", True):
            continue  # pinned: never looked up on the Forge
        meta = load_mod_meta(mod["staged_path"]) or {}
        matched = installed_entry(meta, mod["name"])
        if matched or meta.get("link"):
            saved[mod["name"]] = saved_dependencies(meta)
        if matched:
            mod_id = mod_id_from_link(matched["link"])
            newest[mod["name"]] = (mod_id, matched["version"])
            wanted[mod["name"]] = (mod_id, meta.get("version") or matched["version"])
        elif mod_id_from_link(meta.get("link")) is not None and meta.get("version"):  # not in the saved list, e.g. made for another SPT
            wanted[mod["name"]] = newest[mod["name"]] = (mod_id_from_link(meta["link"]), meta["version"])

    known, mine = spt_versions(), forge_version(getattr(self, "installed_spt_ver", None))
    spt = mine if mine in known or not known else known[0]  # which mods are needed is the same whatever the version
    found, unanswered = {}, []
    progress = QProgressDialog("Asking the Forge what your mods need...", "Cancel", 0, len(wanted), self)
    progress.setWindowModality(Qt.WindowModal)
    progress.show()

    def ask(pairs):
        """One request for each AUDIT_BATCH pairs, with the window kept alive; the progress dialog blocks clicks on it."""
        pairs = list(dict.fromkeys(pairs))
        for i in range(0, len(pairs), AUDIT_BATCH):
            if progress.wasCanceled():
                return
            loop = QEventLoop()
            batch = pairs[i : i + AUDIT_BATCH]

            def answered(got, batch=batch):
                found.update(got or {})
                unanswered.extend(batch if got is None else ())

            self.run_forge(lambda stop, b=batch: fetch_dependencies_of(b, spt), answered).finished.connect(loop.quit)
            progress.canceled.connect(loop.quit)
            loop.exec()
            progress.setValue(min(len(wanted), progress.value() + len(batch)))

    if spt:
        ask(wanted.values())
    if spt and not unanswered:
        ask(newest[n] for n in wanted if wanted[n] not in found and newest[n] != wanted[n])  # installed from elsewhere
    unknown = unknown_needs()
    answers = {k: found[k] for k in unknown if k in found}
    for n, key in wanted.items():
        if key in unknown and key not in answers and newest[n] in found:
            answers[key] = found[newest[n]]
    save_needs(unknown, answers)
    canceled = progress.wasCanceled()
    progress.setValue(len(wanted))
    progress.close()

    issues, failed = [], []  # failed: the Forge didn't answer, or has no such release; those mods were NOT checked
    for name, from_zip in saved.items():
        deps = found.get(wanted[name], found.get(newest[name])) if name in wanted else None
        deps = from_zip if deps is None else deps
        if deps is None:
            failed.append(name)
            continue
        missing = [d for d in deps if d["status"] == "MISSING"]
        disabled = [d for d in deps if d["status"] == "STAGED_DISABLED"]
        if missing or disabled:
            issues.append({"mod_name": name, "missing": missing, "disabled": disabled})
    if canceled and not issues:
        return

    if failed and not issues and (unanswered or not spt or len(failed) == len(saved)):
        QMessageBox.warning(
            self,
            "Audit Incomplete",
            f"The Forge didn't say what {len(failed)} mod(s) need, so those mods were not checked. It may be busy or offline. "
            "Wait a minute and run the audit again.",
        )
        return
    self.dep_issues = issues_by_mod(issues, ignored_deps())
    self.load_installed_mods()  # draws a "Needs N" pill beside each mod with a problem
    needing = [n for n, e in self.dep_issues.items() if active_count(e)]
    note = f" ({len(failed)} mod(s) could not be checked)" if failed else ""
    unsaved = [m["name"] for m in self.all_installed_mods if saved_dependencies(load_mod_meta(m["staged_path"])) is None]
    if unsaved:
        QMessageBox.information(
            self,
            "Dependencies Saved",
            f"What they need is saved for <b>{len(self.all_installed_mods) - len(unsaved)} of {len(self.all_installed_mods)}</b> mods, "
            f"so it is still known once the Forge is gone.<br><br>Not for: {_name_list(unsaved)}. "
            + ("The Forge didn't answer. Try again later." if unanswered or not spt else "The Forge doesn't know these, or not this version."),
        )
    else:
        note += " What they need is saved for all of them."
    if not needing:
        if hasattr(self, "toast"):
            self.toast.success(f"All dependencies satisfied!{note}")
        else:
            QMessageBox.information(
                self, "Audit Complete", "All installed mods have their required dependencies installed and enabled!"
            )
        return
    self.toast.info(f"{len(needing)} mod(s) need dependencies. Click the orange pill beside each one.{note}")


def show_dependency_popup(self, mod_name):
    """One row per dependency, each with its own Install (or Enable), Forge and Ignore: nothing is all-or-nothing.
    Ignored ones stay listed, dimmed, with 'Stop ignoring' so the choice can be undone."""
    entry = getattr(self, "dep_issues", {}).get(mod_name)
    if not entry:
        return
    pop = QDialog(self, Qt.Popup)
    pop.setObjectName("dep_popup")
    box = QVBoxLayout(pop)
    n = active_count(entry)
    box.addWidget(QLabel(f"<b>{html.escape(mod_name)}</b> needs {n} more mod{'s' if n != 1 else ''}" if n else f"<b>{html.escape(mod_name)}</b>: ignored dependencies"))

    def finish(dep, kind, action):
        pop.close()
        if action == "ignore":
            ignore_dep(dep)
            entry[kind].remove(dep)
            entry["ignored"].append({"kind": kind, "dep": dep})
        elif action == "unignore":
            unignore_dep(dep)
            entry["ignored"] = [i for i in entry["ignored"] if i["dep"] is not dep]
            entry[kind].append(dep)
        else:
            entry[kind].remove(dep)
        if not (active_count(entry) or entry["ignored"]):
            self.dep_issues.pop(mod_name, None)
        self.load_installed_mods()

    def add_row(dep, kind, actions, dim=False):
        row = QHBoxLayout()
        label = html.escape(dep["title"]) + ("  (installed, turned off)" if kind == "disabled" else "")
        lbl = QLabel(label)
        if dim:
            lbl.setStyleSheet(f"color: {TEXT_MUTED};")
        row.addWidget(lbl, 1)
        for text, action in actions:
            btn = QPushButton(text)
            btn.setProperty("dep_action", action)
            btn.setProperty("dep_title", dep["title"])
            btn.clicked.connect(lambda _=False, d=dep, k=kind, a=action: _dep_action(self, d, k, a, finish))
            row.addWidget(btn)
        box.addLayout(row)

    for kind in ("missing", "disabled"):
        for dep in entry[kind]:
            add_row(dep, kind, (("Install" if kind == "missing" else "Enable", "fix"), ("Forge", "forge"), ("Ignore", "ignore")))
    for item in entry["ignored"]:
        add_row(item["dep"], item["kind"], (("Stop ignoring", "unignore"),), dim=True)
    self.dep_popup = pop
    pop.move(QCursor.pos())
    pop.show()


def _dep_action(self, dep, kind, action, finish):
    if action == "forge":
        if dep.get("link"):
            QDesktopServices.openUrl(QUrl(dep["link"]))
        return
    if action == "fix" and kind == "disabled":
        is_srv = "server" in str(dep["path"]).lower()
        create_relative_symlink(dep["path"], (paths.SERVER_MODS_DIR if is_srv else paths.CLIENT_MODS_DIR) / dep["path"].name)
    elif action == "fix":
        self.start_dependency_queue_download([dep], None)
    finish(dep, kind, action)


def delete_mod(self, mod):
    reply = QMessageBox.question(
        self,
        "Confirm Delete",
        f"Are you sure you want to permanently delete '{mod['name']}' from your staged library?",
        QMessageBox.Yes | QMessageBox.No,
    )
    if reply == QMessageBox.Yes:
        try:
            purge_mod_files_and_symlinks(mod)
            self.selected_mod_keys.discard(mod["name"])
            self.load_installed_mods()
            if hasattr(self, "toast"):
                self.toast.error(f"Deleted '{mod['name']}'")
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to delete mod: {e}")
