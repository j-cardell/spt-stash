#!/usr/bin/env python3
"""SPT Stash — main application window with V4 modern sidebar navigation."""

import html
import os
import subprocess
import time
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import config, paths
from ..catalog import dependencies
from ..catalog.http import pause_note
from ..catalog.updates import AppUpdateChecker
from ..catalog.workers import spt_release_url, spt_versions
from ..config import load_config
from ..paths import apply_spt_root, ensure_dirs, find_app_icon, find_spt_root
from ..presetfiles import spt_major
from ..staging.winpaths import create_backslash_aliases, find_backslash_failures
from ..system.hardware import detect_installed_spt_version
from ..system.process import (
    is_server_running,
    launch_spt_launcher,
    log_tail,
    perf_launch_spec,
    read_http_config,
    running_client_apps,
    server_accepts_connections,
    stop_server,
)
from ..version import __version__, newer_spt_patch
from .dialogs import SettingsDialog
from .greed import ready_for_server
from .styles import get_app_stylesheet
from .tabs import browse as browse_tab
from .tabs import installed as installed_tab
from .tabs import installer as installer_tab
from .tabs import performance as performance_tab
from .tabs import presets as presets_tab
from .theme import (
    ACCENT,
    BG,
    BORDER,
    DANGER,
    SUCCESS,
    SUCCESS_DIM,
    SURFACE_2,
    TEXT,
    TEXT_MUTED,
    TOAST_BG,
    TOAST_BORDER,
    TOAST_TEXT,
    WARNING,
)
from .toast import ToastManager
from .widgets import ThemedComboBox, _nav_pixmap


class SPTModManagerWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SPT Stash — Mod Manager for Single-Player Tarkov")
        self.resize(1180, 760)

        # Set Global Theme Stylesheet
        self.setStyleSheet(get_app_stylesheet())

        # Toast notification engine
        self.toast = ToastManager(self)

        icon_path = find_app_icon()
        if icon_path and icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self.remote_mods = []

        self.init_ui()
        self.check_server_status()

        # Timer for server status check
        self.status_timer = QTimer()
        self.status_timer.timeout.connect(self.check_server_status)
        self.status_timer.start(3000)

        self._check_for_app_update()

    def _check_for_app_update(self):
        if not load_config().get("check_app_updates", True):  # opt out: set to false in config.json
            return
        self.update_checker = AppUpdateChecker(self)
        self.update_checker.found.connect(self._on_app_update_found)
        self.update_checker.start()

    def _on_app_update_found(self, tag, url):
        self.btn_update.setText(f"SPT Stash {tag} is out\nYou have v{__version__}")
        self.btn_update.setToolTip(f"You have v{__version__}. Click to open the {tag} release page.")
        self.btn_update.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(url)))
        self.update_banner.show()

    def show_spt_update(self):
        """Show the banner when SPT has an update for this install that the user didn't ignore."""
        ver = getattr(self, "installed_spt_ver", None)
        new = newer_spt_patch(ver, spt_versions())
        self.new_spt = new
        if new:
            self.btn_spt_update.setText(f"SPT {new} is out\nYou have {ver.removeprefix('SPT ')}")
            self.btn_spt_update.setToolTip(f"It goes over your current install. Click to open the SPT {new} release page.")
        self.spt_banner.setVisible(bool(new) and new != load_config().get("ignored_spt"))

    def ignore_spt_update(self):
        cfg = load_config()
        cfg["ignored_spt"] = self.new_spt
        config.save_config(cfg)
        self.show_spt_update()

    def _sidebar_banner(self):
        """A hidden banner that opens a page when clicked: (the banner, its button, its layout)."""
        banner = QFrame()
        banner.setObjectName("updateBanner")
        banner.setStyleSheet(
            f"QFrame#updateBanner {{ background: {SUCCESS_DIM}; border: 1px solid {SUCCESS}; border-radius: 8px; }} "
            f"QFrame#updateBanner QPushButton {{ background: transparent; border: none; color: {SUCCESS}; font-size: 11.5px; "
            "font-weight: 600; text-align: left; padding: 7px 8px; } "
            f"QFrame#updateBanner QPushButton:hover, QFrame#updateBanner QPushButton:focus {{ color: {TEXT}; }}"
        )
        row = QHBoxLayout(banner)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        button = QPushButton("")
        button.setCursor(Qt.PointingHandCursor)
        row.addWidget(button, 1)
        banner.hide()
        return banner, button, row

    def init_ui(self):
        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        root_layout = QHBoxLayout(main_widget)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(8, 16, 8, 8)
        sidebar_layout.setSpacing(4)

        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(6, 0, 6, 14)
        brand_row.setSpacing(10)
        icon_path = find_app_icon()
        if icon_path and icon_path.exists():
            lbl_icon = QLabel()
            pix = QPixmap(str(icon_path)).scaled(28, 28, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            lbl_icon.setPixmap(pix)
            brand_row.addWidget(lbl_icon)
        lbl_name = QLabel("SPT Stash")
        lbl_name.setObjectName("brandName")
        brand_row.addWidget(lbl_name)
        brand_row.addStretch()
        sidebar_layout.addLayout(brand_row)

        # Profile switcher: one named bundle of paths per SPT install
        profile_row = QHBoxLayout()
        profile_row.setContentsMargins(2, 0, 2, 0)
        profile_row.setSpacing(4)
        self.combo_profile = ThemedComboBox()
        self.combo_profile.setToolTip("The SPT install SPT Stash is working on")
        self.combo_profile.activated.connect(lambda _i: self.switch_profile(self.combo_profile.currentText()))
        profile_row.addWidget(self.combo_profile, 1)
        self.btn_profile_menu = QPushButton("Manage")
        self.btn_profile_menu.setProperty("role", "ghost")
        self.btn_profile_menu.setProperty("size", "sm")
        self.btn_profile_menu.setToolTip("New, rename or delete a profile")
        profile_menu = QMenu(self.btn_profile_menu)
        self.act_profile_new = profile_menu.addAction("New profile\u2026")
        self.act_profile_rename = profile_menu.addAction("Rename\u2026")
        self.act_profile_delete = profile_menu.addAction("Delete\u2026")
        self.act_profile_new.triggered.connect(lambda: self.new_profile())
        self.act_profile_rename.triggered.connect(lambda: self.rename_profile())
        self.act_profile_delete.triggered.connect(lambda: self.delete_profile())
        self.btn_profile_menu.setMenu(profile_menu)
        profile_row.addWidget(self.btn_profile_menu)
        sidebar_layout.addLayout(profile_row)
        self.lbl_profile_spt = QLabel("")
        self.lbl_profile_spt.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11px; margin: 0 4px 10px 4px; background: transparent;")
        sidebar_layout.addWidget(self.lbl_profile_spt)

        # Navigation list (replaces QTabWidget)
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        nav_items = [
            ("installed", "Installed", "tab_installed"),
            ("presets", "Presets", "tab_presets"),
            ("browse", "Browse Forge", "tab_browse"),
            ("install", "Install", "tab_installer"),
            ("performance", "Performance", "tab_performance"),
        ]
        self.nav_buttons = []
        for idx, (icon_name, label, _attr) in enumerate(nav_items):
            btn = QPushButton(label)
            btn.setProperty("nav", "true")
            btn.setIcon(QIcon(_nav_pixmap(icon_name, size=16, color=TEXT_MUTED)))
            btn.setIconSize(QSize(16, 16))
            btn.setCheckable(True)
            if idx == 0:
                btn.setChecked(True)
            self.nav_group.addButton(btn)
            sidebar_layout.addWidget(btn)
            self.nav_buttons.append(btn)

        # Apply accent icon color to checked nav buttons after stylesheet is known.
        def _refresh_nav_icons():
            for b, (icon_name, _, _) in zip(self.nav_buttons, nav_items):
                color = ACCENT if b.isChecked() else TEXT_MUTED
                b.setIcon(QIcon(_nav_pixmap(icon_name, size=16, color=color)))
        for b in self.nav_buttons:
            b.toggled.connect(_refresh_nav_icons)
        _refresh_nav_icons()

        sidebar_layout.addStretch()

        # What is being asked of the Forge right now, visible from every tab (see show_activity)
        self.activity = QWidget()
        self.activity.setStyleSheet("background: transparent;")
        activity_layout = QVBoxLayout(self.activity)
        activity_layout.setContentsMargins(6, 0, 6, 8)
        activity_layout.setSpacing(6)
        self.lbl_activity = QLabel("")
        self.lbl_activity.setWordWrap(True)
        self.lbl_activity.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11px; background: transparent;")
        activity_layout.addWidget(self.lbl_activity)
        self.activity_bar = QProgressBar()
        self.activity_bar.setTextVisible(False)
        self.activity_bar.setFixedHeight(4)
        self.activity_bar.setStyleSheet(
            f"QProgressBar {{ background: {BORDER}; border: none; border-radius: 2px; }} "
            f"QProgressBar::chunk {{ background: {ACCENT}; border-radius: 2px; }}"
        )
        activity_layout.addWidget(self.activity_bar)
        self.activity.hide()
        sidebar_layout.addWidget(self.activity)
        self.lbl_info = QLabel("")  # whether what the Forge knows about the installed mods is saved yet (see show_info)
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setContentsMargins(6, 0, 6, 8)
        self.lbl_info.hide()
        sidebar_layout.addWidget(self.lbl_info)
        self.lbl_pause = QLabel("")  # why the Forge isn't being asked anything right now
        self.lbl_pause.setWordWrap(True)
        self.lbl_pause.setTextFormat(Qt.PlainText)
        self.lbl_pause.setContentsMargins(6, 0, 6, 8)
        self.lbl_pause.setStyleSheet(f"color: {WARNING}; font-size: 11px; background: transparent;")
        self.lbl_pause.hide()
        sidebar_layout.addWidget(self.lbl_pause)
        self.pause_timer = QTimer(self)
        self.pause_timer.timeout.connect(self.show_pause)
        self.pause_timer.start(1000)

        # A newer SPT for this install (see show_spt_update), and a newer SPT Stash (see _check_for_app_update)
        self.new_spt = None
        self.spt_banner, self.btn_spt_update, row = self._sidebar_banner()
        self.btn_spt_update.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(spt_release_url(self.new_spt))))
        self.btn_spt_ignore = QPushButton("\u2715")
        self.btn_spt_ignore.setToolTip("Don't show this version again for this profile")
        self.btn_spt_ignore.setAccessibleName("Ignore this SPT version")
        self.btn_spt_ignore.setFixedWidth(30)
        self.btn_spt_ignore.setCursor(Qt.PointingHandCursor)
        self.btn_spt_ignore.clicked.connect(lambda: self.ignore_spt_update())
        row.addWidget(self.btn_spt_ignore)
        self.update_banner, self.btn_update, _ = self._sidebar_banner()
        sidebar_layout.addWidget(self.spt_banner)
        sidebar_layout.addSpacing(2)
        sidebar_layout.addWidget(self.update_banner)

        # Server Control Panel at bottom of sidebar
        server_panel = QFrame()
        server_panel.setObjectName("serverPanel")
        server_layout = QVBoxLayout(server_panel)
        server_layout.setContentsMargins(8, 10, 8, 8)
        server_layout.setSpacing(8)

        status_row = QHBoxLayout()
        status_row.setSpacing(6)
        self.server_dot = QLabel("\u25cf")  # plain geometric dot, colored by the stylesheet: no emoji font needed
        self.server_dot.setStyleSheet(f"color: {DANGER}; font-size: 13px; background: transparent;")
        status_row.addWidget(self.server_dot)
        self.server_status_lbl = QLabel("Server: Stopped")
        self.server_status_lbl.setObjectName("serverStatus")
        status_row.addWidget(self.server_status_lbl)
        status_row.addStretch()
        server_layout.addLayout(status_row)

        self.btn_launch = QPushButton("Launch SPT")
        self.btn_launch.setProperty("role", "primary")
        self.btn_launch.setProperty("size", "lg")
        self.btn_launch.clicked.connect(self.launch_spt)
        server_layout.addWidget(self.btn_launch)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.btn_server_control = QPushButton("Start")
        self.btn_server_control.setProperty("role", "success")
        self.btn_server_control.setProperty("size", "sm")
        self.btn_server_control.clicked.connect(self.toggle_server_control)
        btn_row.addWidget(self.btn_server_control, 1)

        btn_settings = QPushButton("Settings")
        btn_settings.setProperty("role", "ghost")
        btn_settings.setProperty("size", "sm")
        btn_settings.clicked.connect(self.open_settings_dialog)
        btn_row.addWidget(btn_settings, 1)

        server_layout.addLayout(btn_row)
        sidebar_layout.addWidget(server_panel)

        root_layout.addWidget(sidebar)

        #  Right Side (Stacked Tab Pages)
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        root_layout.addWidget(right_widget, 1)

        self.tabs = QStackedWidget()
        right_layout.addWidget(self.tabs)

        # Global download strip: visible from every tab (presets/updates download while you're elsewhere).
        self.dl_frame = QFrame()
        self.dl_frame.setStyleSheet(f"QFrame {{ background: {SURFACE_2}; border-top: 1px solid {BORDER}; }}")
        dl_layout = QHBoxLayout(self.dl_frame)
        dl_layout.setContentsMargins(16, 6, 16, 6)
        self.dl_label = QLabel("")
        self.dl_label.setStyleSheet(f"color: {TEXT}; font-size: 12px; border: none;")
        dl_layout.addWidget(self.dl_label, 1)
        self.dl_bar = QProgressBar()
        self.dl_bar.setRange(0, 100)
        self.dl_bar.setFixedWidth(260)
        self.dl_bar.setStyleSheet(
            f"QProgressBar {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 4px; "
            f"text-align: center; color: {TEXT}; }} QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}"
        )
        dl_layout.addWidget(self.dl_bar)
        self.dl_frame.hide()
        right_layout.addWidget(self.dl_frame)

        self.tab_installed = QWidget()
        self.tab_presets = QWidget()
        self.tab_browse = QWidget()
        self.tab_installer = QWidget()
        self.tab_performance = QWidget()

        self.tabs.addWidget(self.tab_installed)
        self.tabs.addWidget(self.tab_presets)
        self.tabs.addWidget(self.tab_browse)
        self.tabs.addWidget(self.tab_installer)
        self.tabs.addWidget(self.tab_performance)

        installed_tab.setup_installed_tab(self)
        # Bind installed-tab helpers into MainWindow namespace before cell widgets wire their signals
        self.show_installed_mod_detail = installed_tab.show_installed_mod_detail.__get__(self, type(self))
        self.on_installed_table_cell_clicked = getattr(
            installed_tab, "on_installed_table_cell_clicked", lambda r, c: None
        ).__get__(self, type(self))
        presets_tab.setup_presets_tab(self)
        browse_tab.setup_browse_tab(self)
        # Bind installer helpers into MainWindow namespace before setup wires buttons
        self.start_local_install = installer_tab.start_local_install.__get__(self, type(self))
        self.clear_local_install = installer_tab.clear_local_install.__get__(self, type(self))
        self.set_install_archive = installer_tab.set_install_archive.__get__(self, type(self))
        self._on_install_drop = installer_tab._on_install_drop.__get__(self, type(self))
        installer_tab.setup_installer_tab(self)
        performance_tab.setup_performance_tab(self)

        # Wire navigation buttons to switch stacked widget
        for idx, btn in enumerate(self.nav_buttons):
            btn.clicked.connect(lambda _checked, i=idx: self.tabs.setCurrentIndex(i))
        self._refresh_profile_ui()

    # ------------------ Process & Server Controls ------------------

    def show_download_progress(self, label, percent=None):
        """percent=None shows a busy (indeterminate) bar, used while archives are being extracted/staged."""
        self.dl_label.setText(label)
        if percent is None:
            self.dl_bar.setRange(0, 0)
        else:
            self.dl_bar.setRange(0, 100)
            self.dl_bar.setValue(max(0, min(100, int(percent))))
        self.dl_frame.show()

    def hide_download_progress(self):
        self.dl_frame.hide()

    def show_pause(self):
        note = pause_note()
        if note != self.lbl_pause.text():
            self.lbl_pause.setText(note)
            self.lbl_pause.setVisible(bool(note))

    def show_activity(self, text="Checking the Forge for updates\u2026", done=0, total=0):
        """Say what the Forge is being asked, or hide it when nothing is. Without a total the bar just moves."""
        thread = getattr(self, "rss_thread", None)
        syncing = thread is not None and thread.isRunning() and not thread.dropped
        busy = syncing or getattr(self, "forge_refining", False)
        saving = getattr(self, "needs_running", False)
        if saving and not busy:
            text, done, total = "Saving what your mods need\u2026", 0, 0
        self.lbl_activity.setText(text)
        self.activity_bar.setRange(0, total)
        self.activity_bar.setValue(done)
        self.activity.setVisible(busy or saving)
        self.btn_check_updates.setEnabled(not busy)
        self.btn_check_updates.setText("Checking\u2026" if busy else "Check Updates")

    def show_info(self, state, tip=""):
        """Tell whether the Forge's info about the installed mods is saved: "wait", "failed", "links", "saved" or "" for nothing to say."""
        text, color = {
            "wait": ("Getting your mods' info from the Forge. Keep Stash open until this says it's saved", TEXT_MUTED),
            "failed": ("Couldn't get all of your mods' info. Stash tries again every 5 minutes while it's open", WARNING),
            "links": ("Your mods' source links aren't saved yet, because the mod list didn't load. Press Refresh in Browse Forge to try again", WARNING),
            "saved": ("\u2713 Your mods' info is saved", SUCCESS),
        }.get(state, ("", TEXT_MUTED))
        self.lbl_info.setText(text)
        self.lbl_info.setToolTip(tip)
        self.lbl_info.setStyleSheet(f"color: {color}; font-size: 11px; background: transparent;")
        self.lbl_info.setVisible(bool(text))

    def check_server_status(self):
        running = is_server_running()
        if running:
            ip, port = read_http_config(Path(load_config().get("spt_path", str(find_spt_root()))).resolve())
            server_ip_port = f"{ip}:{port}"

            if hasattr(self, "server_dot"):
                self.server_dot.setStyleSheet(f"color: {SUCCESS}; font-size: 13px; background: transparent;")
            if hasattr(self, "server_status_lbl"):
                self.server_status_lbl.setText(f"Running ({server_ip_port})")
                self.server_status_lbl.setStyleSheet(f"color: {SUCCESS}; font-weight: 600; background: transparent;")
            if hasattr(self, "btn_server_control"):
                self.btn_server_control.setText("Stop")
                self.btn_server_control.setProperty("role", "danger")
                self.btn_server_control.style().unpolish(self.btn_server_control)
                self.btn_server_control.style().polish(self.btn_server_control)
        else:
            if hasattr(self, "server_dot"):
                self.server_dot.setStyleSheet(f"color: {DANGER}; font-size: 13px; background: transparent;")
            if hasattr(self, "server_status_lbl"):
                self.server_status_lbl.setText("Stopped")
                self.server_status_lbl.setStyleSheet(f"color: {DANGER}; font-weight: 600; background: transparent;")
            if hasattr(self, "btn_server_control"):
                self.btn_server_control.setText("Start")
                self.btn_server_control.setProperty("role", "success")
                self.btn_server_control.style().unpolish(self.btn_server_control)
                self.btn_server_control.style().polish(self.btn_server_control)

    def _await_server_stop(self, attempts):
        """Poll every 250ms until the server process is gone, then refresh the badge and confirm."""
        self.check_server_status()
        if not is_server_running():
            self.toast.success("SPT Server stopped")
        elif attempts > 0:
            QTimer.singleShot(250, lambda: self._await_server_stop(attempts - 1))
        else:
            self.toast.error("Server did not stop in 10s")

    def _stop_server(self, message="Stopping SPT Server..."):
        self._server_stop_requested = True  # so the crash dialog does not treat this as a failure
        stop_server()
        self.toast.error(message)
        self._await_server_stop(attempts=40)

    def toggle_server_control(self):
        if is_server_running():
            open_apps = running_client_apps()
            if open_apps:
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Warning)
                box.setWindowTitle("Close the Launcher First")
                box.setText(
                    f"<b>{' and '.join(open_apps)}</b> is still open and connected to the server.<br><br>"
                    "Close it before stopping the server, otherwise the server can hang while shutting down "
                    "and may have to be force-killed, which can lose unsaved profile progress."
                )
                box.addButton("Stop Anyway", QMessageBox.DestructiveRole)
                cancel = box.addButton("Cancel", QMessageBox.RejectRole)
                box.setDefaultButton(cancel)
                box.exec()
                if box.clickedButton() is cancel:
                    return
            self._stop_server()
        else:
            self.start_server()

    def start_server(self):
        """Start the SPT server. Returns the process, or None if it wasn't started (a dialog says why)."""
        cfg = load_config()
        spt_root = Path(cfg.get("spt_path", str(find_spt_root()))).resolve()
        server_script = Path(cfg.get("server_script", str(spt_root / "server.sh")))
        server_binary = spt_root / "SPT_Runtime" / "SPT.Server.Linux"
        if server_script.suffix.lower() == ".exe" and server_binary.exists():
            server_script = server_binary
        if not ready_for_server(self, spt_root, spt_major(detect_installed_spt_version(spt_root))):
            return None

        env = os.environ.copy()
        env.pop("LD_LIBRARY_PATH", None)
        pfx, extra_env = perf_launch_spec(cfg, "server")
        env.update(extra_env)

        self._server_stop_requested = False
        log = open(paths.SERVER_LOG, "wb")
        popen_kw = {"env": env, "start_new_session": True, "stdin": subprocess.DEVNULL, "stdout": log, "stderr": log}
        proc = None
        launched = False
        if server_script.exists():
            try:
                proc = subprocess.Popen([*pfx, str(server_script)], cwd=str(server_script.parent), **popen_kw)
                launched = True
            except Exception as e:
                print(f"Failed launching server.sh: {e}")

        if not launched and server_binary.exists():
            try:
                proc = subprocess.Popen([*pfx, str(server_binary)], cwd=str(server_binary.parent), **popen_kw)
                launched = True
            except Exception as e:
                print(f"Failed launching SPT.Server.Linux directly: {e}")

        log.close()  # the child keeps its own handle
        if launched:
            self.toast.success("Starting SPT Server...")
            self._watch_server_start(proc)
        else:
            self.show_missing_script_dialog(server_script.name, server_script)

        QTimer.singleShot(1500, self.check_server_status)
        return proc if launched else None

    def _watch_server_start(self, proc, attempts=20):
        """If the server we just started dies within ~20s (and we didn't stop it), show why."""
        if proc.poll() is None:
            if attempts > 0:
                QTimer.singleShot(1000, lambda: self._watch_server_start(proc, attempts - 1))
            return
        if getattr(self, "_server_stop_requested", False):
            return
        log_text = log_tail(paths.SERVER_LOG, lines=400)
        fixes = find_backslash_failures(log_text)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Critical)
        box.setWindowTitle("SPT Server stopped right after starting")
        text = (
            f"The server exited (code {proc.returncode}). Last lines of its output:<br><br>"
            f"<pre>{html.escape(log_tail(paths.SERVER_LOG))}</pre><br>"
            f"Full log: <code>{paths.SERVER_LOG}</code><br>"
        )
        fix_btn = None
        if fixes:
            mods = ", ".join(sorted({d.name for d, _ in fixes}))
            text += (
                f"<br><b>{html.escape(mods)}</b> looks for its files with Windows-style paths (<code>folder\\file</code>), "
                "which don't resolve on Linux. SPT Stash can add small compatibility links next to the mod's real "
                "files so it finds them. Nothing in the mod is edited."
            )
            fix_btn = box.addButton("Add links and restart", QMessageBox.AcceptRole)
        else:
            text += "A mod that fails to load is the usual cause. Disable the mod named in the error and start again."
        box.setText(text)
        box.addButton("Close", QMessageBox.RejectRole)
        box.exec()
        if fix_btn is not None and box.clickedButton() is fix_btn:
            made = sum(create_backslash_aliases(d, rest) for d, rest in fixes)
            self.toast.success(f"Added {made} compatibility link(s), restarting server...")
            self.toggle_server_control()

    def launch_spt(self):
        cfg = load_config()
        if getattr(self, "_launch_pending", False):
            self.toast.info("Already waiting for the server, the launcher opens as soon as it is ready")
            return
        if cfg.get("start_server_with_launch", True) and not is_server_running():
            proc = self.start_server()
            if proc is None:
                return  # a dialog already said why
            self._launch_pending = True
            self.btn_launch.setEnabled(False)
            self.btn_launch.setText("Starting server...")
            self._launch_when_server_ready(proc)
            return
        self._open_launcher(cfg)

    def _launch_when_server_ready(self, proc, attempts=120):
        """Open the launcher once the server accepts connections (it can take a minute with many mods)."""
        ip, port = read_http_config(Path(load_config().get("spt_path", str(find_spt_root()))).resolve())
        if proc.poll() is not None:
            self._finish_pending_launch()  # it died: the crash dialog from _watch_server_start says why
        elif server_accepts_connections(ip, port):
            self._finish_pending_launch()
            self._open_launcher(load_config())
            self._watch_launcher_session(proc)
        elif attempts <= 0:
            self._finish_pending_launch()
            self.toast.info("The server is slow to start, opening the launcher anyway")
            self._open_launcher(load_config())
            self._watch_launcher_session(proc)
        else:
            QTimer.singleShot(1000, lambda: self._launch_when_server_ready(proc, attempts - 1))

    _session_poll_ms = 2000

    def _watch_launcher_session(self, proc, seen=False, quiet=0, waited=0):
        """Launch SPT started this server, so stop it again (gracefully) once the launcher and the game are both closed.

        Stopping while either is still connected can make the server hang in shutdown, which is why the sidebar button
        warns first. Only a server Launch SPT started is stopped: one that was already running, or that was started from
        the sidebar, is left alone. If the launcher never shows up the server is left running too.
        """
        if proc.poll() is not None or not is_server_running():
            return  # already gone: it crashed, or the user stopped it
        if running_client_apps():
            seen, quiet = True, 0
        elif seen:
            quiet += 1
            if quiet >= 3:  # closed for a few polls in a row, not the gap between the launcher closing and the game opening
                self._stop_server("Launcher closed, stopping the SPT Server...")
                return
        else:
            waited += 1
            if waited >= 90:  # the launcher never appeared: leave the server alone
                return
        QTimer.singleShot(self._session_poll_ms, lambda: self._watch_launcher_session(proc, seen, quiet, waited))

    def _finish_pending_launch(self):
        self._launch_pending = False
        self.btn_launch.setEnabled(True)
        self.btn_launch.setText("Launch SPT")

    def _open_launcher(self, cfg):
        spt_root = Path(cfg.get("spt_path", str(find_spt_root()))).resolve()
        launcher_script = Path(cfg.get("launcher_script", str(spt_root / "launcher.sh")))
        native = spt_root / "SPT_Runtime" / "SPT.Launcher.Linux"
        unset = launcher_script.resolve() == spt_root / "launcher.sh" and not launcher_script.exists()  # SPT does not ship one
        if (unset or launcher_script.suffix.lower() == ".exe") and native.exists():
            launcher_script = native
        if not launcher_script.is_file():
            self.show_missing_script_dialog(launcher_script.name, launcher_script)
            return
        pfx, env = perf_launch_spec(cfg, "client")
        try:
            if not os.access(launcher_script, os.X_OK):  # behind mangohud or taskset this would fail without a word
                raise PermissionError("The file is not marked as executable.")
            proc = launch_spt_launcher(launcher_script, env_overrides=env, cmd_prefix=pfx)
        except OSError as e:
            QMessageBox.warning(
                self,
                "Launcher Could Not Be Started",
                f"<code>{html.escape(str(launcher_script))}</code><br><br>{html.escape(e.strerror or str(e))}",
            )
            return
        self.toast.success(f"Launching SPT via {launcher_script.name}...")
        QTimer.singleShot(5000, lambda: self._check_launcher_started(proc, launcher_script.name))

    def _check_launcher_started(self, proc, name):
        if proc.poll():  # still running, or closed normally: nothing to say
            self.toast.error(f"{name} stopped right after starting (code {proc.returncode})")

    def open_settings_dialog(self):
        dialog = SettingsDialog(self)
        if dialog.exec() == QDialog.Accepted:
            self._apply_active_profile()
            self.toast.success("Settings saved and applied!")

    # ------------------ Profiles ------------------

    def _refresh_profile_ui(self):
        names, active = config.profile_names(), config.active_profile_name()
        self.combo_profile.blockSignals(True)
        self.combo_profile.clear()
        self.combo_profile.addItems(names)
        self.combo_profile.setCurrentText(active)
        self.combo_profile.blockSignals(False)
        ver = getattr(self, "installed_spt_ver", None)
        self.lbl_profile_spt.setText(ver or "SPT version unknown")

    def _profile_switch_blocker(self):
        """Why the SPT install cannot be changed right now, or None."""
        if is_server_running():
            return "The SPT server is running. Stop it before switching profiles."
        apps = running_client_apps()
        if apps:
            return f"{' and '.join(apps)} is still open. Close it before switching profiles."
        threads = ("installer_thread", "downloader_thread", "dep_downloader", "dep_installer", "export_thread")
        if (
            any(getattr(self, t, None) is not None and getattr(self, t).isRunning() for t in threads)
            or getattr(self, "dep_queue", None)
            or getattr(self, "installing", None)
            or getattr(self, "target_mod_after_deps", None)
            or getattr(self, "_launch_pending", False)
        ):
            return "A download, install or export is still running. Wait for it to finish before switching profiles."
        return None

    def _drop_forge_lookups(self):
        """Forget every Forge question that was asked for the previous install: its answer must not land in the new one."""
        for t in list(getattr(self, "forge_threads", ())):
            try:
                t.done.disconnect()
            except (RuntimeError, TypeError):
                pass
            t.requestInterruption()  # the thread removes itself when it ends
        self.forge_refining = False
        self.forge_refine_again = False
        self.show_activity()
        self.install_lookup = None
        self.enabling = set()

    def _apply_active_profile(self):
        """Point everything at the active profile's install and redraw every tab that depends on it."""
        cfg = load_config()
        spt_root = Path(cfg["spt_path"]).resolve()
        apply_spt_root(spt_root, cfg.get("staged_dir"))
        ensure_dirs()
        dependencies._index_cache = (0.0, {})  # the 'installed by Forge id' index belongs to the previous install
        self._drop_forge_lookups()
        if self.about_queue:
            self.about_queue = []
            self.hide_download_progress()
        self.dep_issues = {}
        self.picked = {}
        self.selected_mod_keys = set()  # ticked rows are matched by name: the other install's same-named mods must not look ticked
        self.current_selected_installed_mod = None
        self.current_selected_preset = None
        self._installed_detail_popup.hide()
        self.clear_local_install()
        self.set_installed_spt_ver(detect_installed_spt_version(spt_root), refresh=False)  # the reload below redoes it
        self.load_installed_mods()
        self.load_presets_list()
        self._refresh_profile_ui()
        self.check_server_status()
        if getattr(self, "needs_timer", None):
            self.needs_timer.start(3000)  # this profile's mods may not have been asked about yet
            self.show_info("wait")

    def switch_profile(self, name):
        """Make `name` the active profile. Returns whether it is now active; says why if not."""
        active = config.active_profile_name()
        if name == active:
            return True
        reason = self._profile_switch_blocker()
        target = config.profile_settings(name)
        if not reason and target is None:
            reason = f"There is no profile named '{name}'."
        elif not reason and not Path(target["spt_path"]).expanduser().is_dir():
            reason = (
                f"The SPT folder of '{name}' was not found:\n\n{target['spt_path']}\n\n"
                "Connect the drive or fix the path, or delete the profile."
            )
        if not reason:
            try:
                config.set_active_profile(name)
            except config.ProfileError as e:
                reason = str(e)
        if not reason:
            try:
                self._apply_active_profile()
            except Exception as e:  # e.g. its staging folder is on an unmounted drive: go back to the install that works
                config.set_active_profile(active)
                self._apply_active_profile()
                reason = f"'{name}' could not be opened: {e}"
        if reason:
            self._refresh_profile_ui()  # puts the dropdown back on the profile that is still in use
            QMessageBox.warning(self, "Cannot Switch Profile", reason)
            return False
        self.toast.success(f"Switched to profile '{name}'")
        return True

    def new_profile(self):
        reason = self._profile_switch_blocker()  # creating a profile switches to it
        if reason:
            QMessageBox.warning(self, "Cannot Switch Profile", reason)
            return
        name, ok = QInputDialog.getText(self, "New Profile", "Name for the new profile:")
        if not ok:
            return
        folder = QFileDialog.getExistingDirectory(self, "Select the SPT folder for this profile", str(Path.home()))
        if not folder:
            return
        ver = detect_installed_spt_version(folder)
        reply = QMessageBox.question(
            self,
            "New Profile",
            f"Create profile <b>{html.escape(name.strip())}</b> for <code>{html.escape(folder)}</code>?<br><br>"
            f"Detected: <b>{html.escape(ver or 'version unknown')}</b>.<br>"
            "Its staging folder and scripts are set up next to that SPT folder, and SPT Stash switches to it.",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        try:
            created = config.add_profile(name, folder)
        except config.ProfileError as e:
            QMessageBox.warning(self, "Cannot Create Profile", str(e))
            return
        self._refresh_profile_ui()
        self.switch_profile(created)

    def rename_profile(self):
        old = config.active_profile_name()
        new, ok = QInputDialog.getText(self, "Rename Profile", f"New name for '{old}':", text=old)
        if not ok or new.strip() == old:
            return
        try:
            config.rename_profile(old, new)
        except config.ProfileError as e:
            QMessageBox.warning(self, "Cannot Rename Profile", str(e))
            return
        self._refresh_profile_ui()
        self.toast.success(f"Renamed to '{new.strip()}'")

    def delete_profile(self):
        active = config.active_profile_name()
        others = [n for n in config.profile_names() if n != active]
        if not others:
            QMessageBox.warning(self, "Cannot Delete Profile", "The last profile cannot be deleted.")
            return
        name, ok = QInputDialog.getItem(self, "Delete Profile", "Profile to delete (the one in use cannot be):", others, 0, False)
        if not ok:
            return
        reply = QMessageBox.question(
            self,
            "Delete Profile",
            f"Delete profile <b>{html.escape(name)}</b>?<br><br>Only the profile is removed. Its mods, staging folder and "
            "SPT install are not touched.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        also = QMessageBox.question(
            self,
            "Delete Profile",
            "Also delete this profile's saved presets?<br><br>If you keep them, they stay in the presets folder.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        ) == QMessageBox.Yes
        try:
            config.delete_profile(name, delete_presets=also)
        except config.ProfileError as e:
            QMessageBox.warning(self, "Cannot Delete Profile", str(e))
            return
        self._refresh_profile_ui()
        self.toast.success(f"Deleted profile '{name}'")

    def show_toast(
        self,
        text,
        duration_ms=2500,
        bg_color=TOAST_BG,
        border_color=TOAST_BORDER,
        text_color=TOAST_TEXT,
    ):
        """Compatibility wrapper for toast notifications."""
        self.toast._show(text, border_color, duration_ms)

    def show_missing_script_dialog(self, script_name, script_path):
        QMessageBox.warning(
            self,
            "Script Not Found",
            f"The script <code>{script_name}</code> could not be found at:\n\n"
            f"<code>{script_path}</code>\n\n"
            f"Please update your paths in Settings.",
        )

    def closeEvent(self, event):
        """Stop background timers/threads so the process exits cleanly."""
        self.status_timer.stop()
        self.hide()  # a request in progress can take seconds to end; nobody needs to watch that
        rss_thread = getattr(self, "rss_thread", None)
        if rss_thread and rss_thread.isRunning():
            rss_thread.requestInterruption()  # it checks between pages; never terminate() a thread running Python
            rss_thread.wait(9000)  # its requests time out in 8s
        if getattr(self, "export_thread", None):
            self.export_thread.requestInterruption()  # it checks at every megabyte, and removes its unfinished file
            self.export_thread.wait(9000)
        lookups = list(getattr(self, "forge_threads", ()))  # Forge compatibility lookups
        for t in lookups:
            t.requestInterruption()  # they check between pages and requests
        end = time.monotonic() + 2  # one budget for all of them; a Qt thread must never be destroyed while running
        for t in lookups:
            t.wait(max(1, int((end - time.monotonic()) * 1000)))
        for t in lookups:
            if t.isRunning():  # stuck in a socket call: we are quitting anyway, only these are cut off
                t.terminate()
                t.wait(500)
        event.accept()

    # installed_tab bindings
    _set_chip_filter = installed_tab._set_chip_filter
    _on_mod_row_checked = installed_tab._on_mod_row_checked
    load_installed_mods = installed_tab.load_installed_mods
    render_installed_mods = installed_tab.render_installed_mods
    _render_installed_detail_html = installed_tab._render_installed_detail_html
    _on_full_description_fetched = installed_tab._on_full_description_fetched

    show_installed_table_context_menu = installed_tab.show_installed_table_context_menu
    check_installed_mod_updates = installed_tab.check_installed_mod_updates
    refresh_update_badges = installed_tab.refresh_update_badges
    update_all_mods = installed_tab.update_all_mods
    update_selected_mods = installed_tab.update_selected_mods
    update_bulk_actions_bar = installed_tab.update_bulk_actions_bar
    get_selected_installed_mods = installed_tab.get_selected_installed_mods
    select_all_installed_mods = installed_tab.select_all_installed_mods
    deselect_all_installed_mods = installed_tab.deselect_all_installed_mods
    bulk_enable_selected = installed_tab.bulk_enable_selected
    bulk_disable_selected = installed_tab.bulk_disable_selected
    bulk_delete_selected = installed_tab.bulk_delete_selected
    filter_installed_mods = installed_tab.filter_installed_mods
    toggle_mod = installed_tab.toggle_mod
    audit_installed_dependencies = installed_tab.audit_installed_dependencies
    show_dependency_popup = installed_tab.show_dependency_popup
    open_author_profile = installed_tab.open_author_profile
    open_mod_folder = installed_tab.open_mod_folder
    open_mod_web = installed_tab.open_mod_web
    delete_mod = installed_tab.delete_mod

    # presets_tab bindings
    export_stash_manifest = presets_tab.export_stash_manifest
    import_stash_manifest = presets_tab.import_stash_manifest
    load_presets_list = presets_tab.load_presets_list
    on_preset_selected = presets_tab.on_preset_selected
    create_preset_from_stash = presets_tab.create_preset_from_stash
    apply_selected_preset = presets_tab.apply_selected_preset
    export_selected_preset = presets_tab.export_selected_preset
    export_preset_file = presets_tab.export_preset_file
    import_preset_file = presets_tab.import_preset_file
    delete_selected_preset = presets_tab.delete_selected_preset

    # browse_tab bindings
    run_forge = browse_tab.run_forge
    fetch_remote_mods = browse_tab.fetch_remote_mods
    on_remote_mods_fetched = browse_tab.on_remote_mods_fetched
    filter_remote_mods = browse_tab.filter_remote_mods
    set_installed_spt_ver = browse_tab.set_installed_spt_ver
    render_mod_detail_html = browse_tab.render_mod_detail_html
    on_remote_mod_selected = browse_tab.on_remote_mod_selected
    on_dependencies_fetched = browse_tab.on_dependencies_fetched
    start_mod_download = browse_tab.start_mod_download
    execute_single_mod_download = browse_tab.execute_single_mod_download
    start_dependency_queue_download = browse_tab.start_dependency_queue_download
    _spt_mismatch = browse_tab._spt_mismatch
    process_next_dependency_in_queue = browse_tab.process_next_dependency_in_queue
    on_dependency_downloaded = browse_tab.on_dependency_downloaded
    on_dependency_installed = browse_tab.on_dependency_installed
    on_mod_downloaded = browse_tab.on_mod_downloaded
    on_remote_mod_installed = browse_tab.on_remote_mod_installed
    open_mod_in_browser = browse_tab.open_mod_in_browser

    # installer_tab bindings
    open_file_installer = installer_tab.open_file_installer
    on_mod_installed = installer_tab.on_mod_installed

    # performance_tab bindings
    save_and_apply_performance_settings = performance_tab.save_and_apply_performance_settings
    auto_detect_cpu_allocation_ui = performance_tab.auto_detect_cpu_allocation_ui


def main():
    """Application entry point."""
    import sys

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    # High-DPI scaling
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)

    cfg = load_config()
    apply_spt_root(cfg.get("spt_path") or find_spt_root(), cfg.get("staged_dir"))
    ensure_dirs()

    app = QApplication(sys.argv)
    app.setStyleSheet(get_app_stylesheet())
    window = SPTModManagerWindow()
    window.show()
    window.needs_timer = QTimer(window)  # asks the Forge only while something in the stash is still unknown
    window.needs_timer.timeout.connect(lambda: (window.needs_timer.start(5 * 60 * 1000), installed_tab.remember_needs(window)))
    window.needs_timer.start(20000)
    window.show_info("wait")
    sys.exit(app.exec())
