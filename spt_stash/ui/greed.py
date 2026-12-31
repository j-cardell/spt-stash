#!/usr/bin/env python3
"""SPT Stash — open Greed.exe, the Server Value Modifier (SVM) configurator, and help a first-time SVM user set it up."""

import re
import shutil
import subprocess
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox

from ..config import load_config
from ..paths import find_spt_root
from ..system.hardware import find_umu_run, find_wine_prefix, get_available_proton_versions, prefix_proton
from ..system.procenv import external_env
from ..system.process import running_client_apps
from ..system.svm import DOTNET_FAILED, find_svm, launch_command, missing_dotnet, needs_preset, refresh_greed

HOW_TO = "In Greed, choose your settings, then click <b>Save Preset</b> and <b>Apply</b>."
_open = None  # the Greed.exe we started last


def open_greed(parent, spt_root, svm_dir, prefix_setting="", runner="auto"):
    """Start Greed.exe. Returns (process, whether it installs .NET first), or None if it wasn't started (the user was told)."""
    global _open
    if _open is not None and _open.poll() is None:
        QMessageBox.information(parent, "Greed.exe", "Greed.exe is already open or starting.")
        return None
    if "Escape From Tarkov" in running_client_apps():
        QMessageBox.warning(parent, "Close the Game First", "Greed.exe runs in the same prefix as the game. Close <b>Escape From Tarkov</b>, then try again.")
        return None
    prefix = find_wine_prefix(spt_root, prefix_setting)
    umu = find_umu_run()
    # DXVK garbles Greed's text. Proton sets this up again at every start, so the game still gets DXVK.
    env = {**external_env(), "WINEPREFIX": str(prefix), "GAMEID": "umu-default", "PROTON_USE_WINED3D": "1"}
    if runner == "wine" or not umu:
        run, winetricks = ["wine"], ["winetricks"]
        if not shutil.which("wine"):
            QMessageBox.warning(parent, "Greed.exe Needs Wine", "Install <b>umu-launcher</b> or <b>Wine</b> to run Greed.exe, then try again.")
            return None
    else:
        run, winetricks = [str(umu)], [str(umu), "winetricks"]
        installed = {p["id"]: p["path"] for p in get_available_proton_versions()}
        # A prefix made by one Proton can fail in another, so auto stays with the one that made it.
        proton = (prefix_proton(prefix) if runner == "auto" else None) or installed.get(runner)
        if proton and Path(proton).exists():
            env["PROTONPATH"] = str(proton)
    try:
        greed = refresh_greed(spt_root, svm_dir)
        dotnet = missing_dotnet(greed, prefix)
        if dotnet:
            need = f"Greed.exe needs the .NET Desktop Runtime {dotnet}, which isn't in this prefix yet:<br><br><code>{prefix}</code><br><br>"
            if winetricks == ["winetricks"] and not shutil.which("winetricks"):
                QMessageBox.warning(parent, "Greed.exe Needs .NET", need + "Install <b>winetricks</b> or <b>umu-launcher</b>, then try again.")
                return None
            ask = need + "Install it now? It is downloaded from Microsoft and takes a minute or two. Greed.exe opens when it's done."
            if QMessageBox.question(parent, "Install .NET?", ask, QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
                return None
        _open = subprocess.Popen(launch_command(greed, prefix, run, winetricks, dotnet), env=env, cwd=str(spt_root))
    except OSError as e:
        QMessageBox.critical(parent, "Error Launching Greed.exe", f"Failed to launch Greed.exe: {e}")
        return None
    return _open, bool(dotnet)


def watch_greed(parent, proc, done, timeout_s=60):
    """Call done(whether Greed.exe is running) once it runs, its process ends, or time is up. Says so if .NET didn't install."""
    waited = {"s": 0.0}
    timer = QTimer(parent)

    def poll():
        waited["s"] += 0.5
        started = subprocess.run(["pgrep", "-x", "Greed.exe"], capture_output=True, env=external_env()).returncode == 0
        if not started and proc.poll() is None and waited["s"] < timeout_s:
            return
        timer.stop()
        done(started)
        if proc.poll() == DOTNET_FAILED:
            QMessageBox.warning(parent, "Greed.exe", "The .NET Desktop Runtime could not be installed. Check your connection and try again.")

    timer.timeout.connect(poll)
    timer.start(500)


def _open_from_window(window, spt_root, svm_dir):
    cfg = load_config()
    started = open_greed(window, spt_root, svm_dir, cfg.get("wine_prefix", ""), cfg.get("proton_runner", "auto"))
    if started:
        proc, installing = started
        window.toast.info("Installing .NET, then opening Greed.exe..." if installing else "Opening Greed.exe, this can take a while...")
        watch_greed(window, proc, lambda _running: None, 900 if installing else 60)


def offer_setup(window, installed_name):
    """After installing SVM: it does nothing until a preset is applied, so offer to open Greed.exe."""
    if not re.search(r"svm|server.?value.?modifier", installed_name, re.I):
        return
    root = Path(load_config().get("spt_path") or find_spt_root()).resolve()
    svm_dir = find_svm(root)
    if not svm_dir or not needs_preset(svm_dir):
        return
    text = f"<b>Server Value Modifier</b> needs a preset before it does anything.<br><br>{HOW_TO}<br><br>Open Greed.exe now?"
    if QMessageBox.question(window, "Set Up SVM", text, QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes:
        _open_from_window(window, root, svm_dir)


def ready_for_server(window, spt_root, spt_major):
    """False if the server must not be started: SVM stops an SPT 5 server when it has no preset, and the user chose to fix that."""
    svm_dir = find_svm(spt_root) if spt_major and spt_major >= 5 else None
    if not svm_dir or not needs_preset(svm_dir):
        return True
    box = QMessageBox(window)
    box.setIcon(QMessageBox.Warning)
    box.setWindowTitle("SVM Has No Preset")
    box.setText(f"The server can't start while <b>Server Value Modifier</b> is on without a preset.<br><br>{HOW_TO} Then start the server again.")
    greed = box.addButton("Open Greed.exe", QMessageBox.AcceptRole)
    off = box.addButton("Switch SVM Off", QMessageBox.DestructiveRole) if svm_dir.is_symlink() else None
    box.addButton("Cancel", QMessageBox.RejectRole)
    box.setDefaultButton(greed)
    box.exec()
    if box.clickedButton() is greed:
        _open_from_window(window, spt_root, svm_dir)
    elif off is not None and box.clickedButton() is off:
        svm_dir.unlink()  # only the link: the mod stays in the stash, like the switch in Installed
        window.load_installed_mods()
        return True
    return False
