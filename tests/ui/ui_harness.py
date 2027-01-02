"""End-to-end UI checks for SPT Stash. Run it with tests/ui/run.sh (Debian 13 container, Qt offscreen).

It drives the real main window the way a person would (Install tab, right-click menu, bulk actions, presets, server
Start/Stop, audits...) and checks the files, links and metadata that result. Dialogs are intercepted (recorded,
screenshotted, answered); the installer, matcher, update check, catalog code and process handling all run for real.

Everything it needs is generated here: archives with real [BepInPlugin] blobs, a small Forge catalog, and fake
servers. So it needs no network and none of anyone's real mods. UI_LIVE=1 adds a few checks against the real Forge.
"""

import faulthandler
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.dont_write_bytecode = True
sys.path.insert(0, "/repo")
faulthandler.dump_traceback_later(660, exit=True)  # a stuck step must never hang the run

LIVE = os.environ.get("UI_LIVE") == "1"
HOME, SPT, OUT, FX = Path.home(), Path("/spt"), Path("/out"), Path("/tmp/ui_fx")

RESULTS, DIALOGS, CLICKS, OPENED, MENU_PICK = [], [], [], [], []
ANSWER = {"question": None}


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS" if cond else "FAIL"), "-", name, (f"  [{str(detail)[:240]}]" if (detail and not cond) else ""), flush=True)
    if not cond:
        for d in DIALOGS[-3:]:
            print("      recent dialog:", d["title"], "|", d["text"][:160], flush=True)


def section(title):
    print(f"\n=== {title}", flush=True)


# ------------------------------------------------------------------------------------------------ fixtures
def ser(s):
    b = s.encode()
    return bytes([len(b)]) + b


def plugin_dll(guid, name, version):
    """Bytes with the [BepInPlugin(guid, name, version)] attribute blob in them, like a compiled plugin."""
    return b"MZ\x90\x00" + b"\x00" * 16 + b"\x01\x00" + ser(guid) + ser(name) + ser(version) + b"\x00" * 40


def entry(mod_id, slug, title, version, spt="SPT 4.1.6"):
    link = f"https://sp-mod.com/mod/{mod_id}/{slug}"
    return {
        "title": title, "link": link, "download_url": f"https://sp-mod.com/mod/download/{mod_id}/{slug}/{version}",
        "creator": "tester", "version": version, "spt_version": spt, "image_url": "", "downloads": 100 + mod_id % 50,
        "endorsements": mod_id % 7, "category": "Other", "description": f"<p>{title}</p>", "date": "",
    }


SAIN = entry(791, "sain-solarints-ai-modifications-full-ai-combat-system-replacement", "SAIN - Solarint's AI Modifications - Full AI Combat System Replacement", "4.5.1")
TACT = entry(3511, "tactical-selector", "Tactical Selector", "1.2.1")
EPIC = entry(1263, "epics-all-in-one", "Epic's All in One", "5.0.4")
PREF = entry(3456, "project-refresh", "Project Refresh", "1.0.0")
DYN = entry(1431, "dynamic-maps", "Dynamic Maps", "1.3.0")
COMMON = entry(2310, "wtt-commonlib", "WTT - CommonLib", "3.0.8")
BIGB = entry(22, "bigbrain", "BigBrain", "1.5.0")
WAYP = entry(827, "waypoints-expanded-navmesh", "Waypoints - Expanded Navmesh", "1.9.0")
FIKA = entry(3000, "project-fika", "Project Fika", "1.0.0")
FIKAS = entry(3001, "project-fika-server", "Project Fika - Server", "1.0.0")
PLUGINS = [entry(9000 + i, f"test-plugin-{i:02d}", f"Test Plugin {i:02d}", "2.0.0" if i >= 10 else "1.0.0") for i in range(1, 13)]
FILLER = [entry(5000 + i, f"filler-{i}", f"Filler Mod {i:02d}", "1.0.0", "SPT 4.1.3" if i % 2 else "SPT 4.1.6") for i in range(60)]
V5ONLY = entry(7001, "five-only", "Five Only Mod", "1.0.0", "SPT 5.0.0")
FITS = entry(7002, "fits-fine", "Fits Fine Mod", "1.0.0", "SPT 4.1.6")
OLDONLY = entry(7003, "old-only", "Old Only Mod", "1.0.0", "SPT 4.1.5")  # listed up to 4.1.5: not for a 4.1.6 install
CATALOG = [V5ONLY, FITS, OLDONLY, SAIN, TACT, EPIC, PREF, DYN, COMMON, BIGB, WAYP, FIKA, FIKAS, *PLUGINS, *FILLER]


def build_fixtures():
    shutil.rmtree(FX, ignore_errors=True)
    FX.mkdir(parents=True)

    def z(name, files):
        with zipfile.ZipFile(FX / name, "w") as f:
            for path, data in files.items():
                f.writestr(path, data)
        return FX / name

    z("SAIN.zip", {
        "BepInEx/plugins/SAIN/SAIN.dll": plugin_dll("me.sol.sain", "SAIN", "4.5.1"),
        "SPT_Runtime/user/mods/Solarint-SAIN-ServerMod/SAINServerMod.dll": b"MZ server",
        "SPT_Runtime/user/mods/Solarint-SAIN-ServerMod/wwwroot/css/sain.css": b"body{}",
        "SPT_Runtime/user/mods/Solarint-SAIN-ServerMod/Data/n.json": b"{}",
    })
    z("Pappy-TacticalSelector-1.2.1.zip", {
        "BepInEx/plugins/Pappy-TacticalSelector/Pappy.TacticalSelector.dll": plugin_dll("com.pappy.ts", "Tactical Selector", "1.2.1")})
    z("EpicBundle.zip", {
        "BepinEx/plugins/ProjectRefresh/ProjectRefresh.dll": plugin_dll("com.epicrangetime.projectrefresh", "Project Refresh", "1.0.0"),
        "SPT_Runtime/user/mods/EpicRangeTime-Epic's All In One/EpicsAIO.dll": b"MZ epic server"})
    z("DynamicMaps.zip", {
        "BepInEx/plugins/mpstark-dynamicmaps/DynamicMaps.dll": plugin_dll("com.mpstark.dynamicmaps", "Dynamic Maps", "1.3.0"),
        "SPT_Runtime/user/mods/mpstark-dynamicmaps/mpstark-dynamicmaps.dll": b"MZ dm server",
        "EscapeFromTarkov_Data/Managed/Unity.VectorGraphics.dll": b"MZ vg",
        "EscapeFromTarkov_Data/Managed/Unity.InternalAPIEngineBridge.003.dll": b"MZ from the mod"})
    z("WTT-CommonLib.zip", {
        "BepInEx/plugins/WTT-ClientCommonLib/WTT-ClientCommonLib.dll": plugin_dll("com.wtt.clientcommonlib", "WTT Client CommonLib", "3.0.8"),
        "SPT_Runtime/user/mods/WTT-ServerCommonLib/WTT-ServerCommonLib.dll": b"MZ wtt server"})
    z("WinPaths.zip", {"BepInEx\\plugins\\": b"", "BepInEx\\plugins\\WinMod\\WinMod.dll": b"MZ winmod"})
    src = FX / "seven_src/BepInEx/plugins/SevenMod"
    src.mkdir(parents=True)
    (src / "SevenMod.dll").write_bytes(b"MZ sevenmod")
    subprocess.run(["/usr/lib/7zip/7z", "a", str(FX / "SevenMod.7z"), "BepInEx"], cwd=FX / "seven_src", capture_output=True, check=True)
    (FX / "fakebin").mkdir()
    fake7z = FX / "fakebin/7z"  # records the environment 7z is started with, then runs the real one
    fake7z.write_text('#!/bin/sh\nprintf "%s" "$LD_LIBRARY_PATH" > /tmp/7z_ld_path\nexec /usr/lib/7zip/7z "$@"\n')
    fake7z.chmod(0o755)


def reset_sandbox():
    shutil.rmtree(SPT, ignore_errors=True)
    (SPT / "BepInEx/plugins").mkdir(parents=True)
    (SPT / "SPT_Runtime/user/mods").mkdir(parents=True)


reset_sandbox()
build_fixtures()
for d in (HOME / ".config/spt-mod-manager", HOME / ".cache/spt-mod-manager"):
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
json.dump(CATALOG, open(HOME / ".cache/spt-mod-manager/catalog.json", "w"))
CFG = {"spt_path": str(SPT), "staged_dir": str(SPT / ".staged"), "server_script": str(SPT / "SPT_Runtime/SPT.Server.Linux"),
       "launcher_script": str(SPT / "SPT_Runtime/SPT.Launcher.Linux"), "check_app_updates": False, "enable_cpu_pinning": False}
json.dump(CFG, open(HOME / ".config/spt-mod-manager/config.json", "w"))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QLabel, QMenu, QMessageBox  # noqa: E402

app = QApplication([])


def pump(sec=0.3):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def pick_spt(version):
    """Choose an entry of Browse's SPT version dropdown: "" is yours, "all" every version."""
    w.combo_version.setCurrentIndex(w.combo_version.findData(version))


def wait_for(cond, timeout=60, step=0.1):
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(step)
    return False


def plain(html_text):
    import html as _html

    return _html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html_text or "")).strip())


def shot(widget, name):
    try:
        widget.grab().save(str(OUT / f"{name}.png"))
    except Exception:
        pass


# ------------------------------------------------------------------------------------------------ interception
def fake_exec(self):
    DIALOGS.append({"title": self.windowTitle(), "text": plain(self.text()), "raw": self.text(), "buttons": [b.text() for b in self.buttons()]})
    shot(self, f"dialog_{len(DIALOGS):02d}")
    want = CLICKS.pop(0) if CLICKS else None
    self._chosen = next((b for b in self.buttons() if want and want.lower() in b.text().lower()), None)
    if self._chosen is None and self.buttons():
        self._chosen = self.buttons()[-1]
    return 0


def static_box(kind):
    def fn(parent, title, text, *a, **k):
        DIALOGS.append({"title": title, "text": plain(text), "raw": text, "buttons": [kind]})
        if kind == "question":
            if ANSWER.get("seq"):  # one answer per question, in order
                return ANSWER["seq"].pop(0)
            return ANSWER["question"] or QMessageBox.Yes
        return QMessageBox.Ok

    return staticmethod(fn)


QMessageBox.exec = fake_exec
QMessageBox.clickedButton = lambda self: getattr(self, "_chosen", None)
for _k in ("question", "information", "warning", "critical"):
    setattr(QMessageBox, _k, static_box(_k))


class FakeMenu(QMenu):
    def exec(self, *a):
        want = MENU_PICK.pop(0)
        for act in self.actions():
            if want.lower() in act.text().lower():
                return act
        raise AssertionError(f"menu has no {want!r}: {[x.text() for x in self.actions()]}")


from PySide6.QtCore import QUrl  # noqa: E402,F401
from PySide6.QtGui import QDesktopServices  # noqa: E402

QDesktopServices.openUrl = staticmethod(lambda url: OPENED.append(url.toString()) or True)

# ------------------------------------------------------------------------------------------------ the real app
from spt_stash import paths  # noqa: E402
from spt_stash.config import load_config  # noqa: E402

cfg = load_config()
paths.apply_spt_root(cfg["spt_path"], cfg["staged_dir"])
paths.ensure_dirs()
from spt_stash.staging.metadata import load_mod_meta  # noqa: E402
from spt_stash.staging.workers import ModInstallerThread  # noqa: E402
from spt_stash.ui import main_window as mw  # noqa: E402
from spt_stash.ui.tabs import installed as installed_tab  # noqa: E402

installed_tab.QMenu = FakeMenu
from spt_stash.catalog import forgecompat as _fc  # noqa: E402


def _forge_offline(*a, **k):
    raise OSError("the Forge API is not reachable here")  # sections before 20 never touch the network, not even to fail


_fc.urlopen_retry = _forge_offline
w = mw.SPTModManagerWindow()
w.resize(1274, 760)
w.show()
pump(1.5)


def go(i):
    w.nav_buttons[i].click()
    pump(0.3)


def _n(x):
    return re.sub(r"[^a-z0-9]", "", x.lower())


def rows():
    t = w.table_mods
    return [t.item(r, 2).text() for r in range(t.rowCount()) if t.item(r, 2)]


def row_of(substr):
    return next((r for r, n in enumerate(rows()) if _n(substr) in _n(n)), None)


def row_labels(r):
    cell = w.table_mods.cellWidget(r, 2)
    return [lb.text() for lb in cell.findChildren(QLabel)] if cell else []


def mod_named(substr):
    return next((m for m in w.all_installed_mods if _n(substr) in _n(m["name"])), None)


def meta_of(side, folder):
    return load_mod_meta((paths.STAGED_CLIENT if side == "client" else paths.STAGED_SERVER) / folder) or {}


def install_via_ui(archive, track=True):
    go(3)
    w.set_install_archive(Path(archive))
    pump(0.2)
    w.chk_track_updates.setChecked(track)
    w.btn_install_archive.click()
    ok = wait_for(lambda: getattr(w, "installer_thread", None) is not None and w.installer_thread.isFinished(), 90)
    pump(0.8)
    return ok


def install_with_info(archive, info):
    res = []
    t = ModInstallerThread(Path(archive), mod_info=dict(info))
    t.finished.connect(lambda ok, msg: res.append((ok, msg)))
    t.run()
    return res and res[0][0]


# ================================================================================================
section("1. Startup and tab navigation")
check("window shows 5 tabs", w.tabs.count() == 5 and len(w.nav_buttons) == 5)
check("download strip and update button hidden at start", not w.dl_frame.isVisible() and not w.btn_update.isVisible())
check("status dot has a glyph", bool(w.server_dot.text().strip()))
for i in range(5):
    go(i)
    check(f"tab {i} switches", w.tabs.currentIndex() == i)
go(0)

# ================================================================================================
section("2. SAIN-like client+server archive through the Install tab")
go(3)
w.set_install_archive(FX / "SAIN.zip")
check("a small archive shows a real size, not 0.0 MB", w.lbl_install_type.text().endswith((" B", " KB")), w.lbl_install_type.text())
w.clear_local_install()
_asked = []
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: _asked.append(a) or (str(FX / "SAIN.zip"), ""))
w.btn_choose_archive.click()
pump(0.4)
check("Choose file... opens the file chooser and loads the pick", len(_asked) == 1 and "SAIN" in w.lbl_install_file.text() and w.btn_install_archive.isEnabled(), (len(_asked), w.lbl_install_file.text()))
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: ("", ""))  # canceling changes nothing
w.btn_choose_archive.click()
pump(0.2)
check("canceling the chooser keeps the current pick", "SAIN" in w.lbl_install_file.text(), w.lbl_install_file.text())
pump(0.3)
check("install card shows the file", w.install_file_card.isVisible() and "SAIN" in w.lbl_install_file.text())
check("'check for updates' box ticked by default", w.chk_track_updates.isChecked())
shot(w, "install_tab_card")
check("install finished", install_via_ui(FX / "SAIN.zip"))
check("client part reachable", (SPT / "BepInEx/plugins/SAIN/SAIN.dll").is_file())
check("server part reachable", (SPT / "SPT_Runtime/user/mods/Solarint-SAIN-ServerMod/SAINServerMod.dll").is_file())
check("server subfolders arrived", (SPT / "SPT_Runtime/user/mods/Solarint-SAIN-ServerMod/wwwroot/css/sain.css").is_file())
check("both live entries are relative symlinks into .staged",
      all(os.readlink(p).startswith("../") for p in (SPT / "BepInEx/plugins/SAIN", SPT / "SPT_Runtime/user/mods/Solarint-SAIN-ServerMod")))
c, s = meta_of("client", "SAIN"), meta_of("server", "Solarint-SAIN-ServerMod")
check("client half: Forge title and version 4.5.1", c.get("version") == "4.5.1" and "SAIN" in c.get("title", ""), c)
check("server half: same version and Forge link", s.get("version") == "4.5.1" and s.get("link") == c.get("link"), s)
check("grouped into ONE row", sum(1 for n in rows() if "sain" in n.lower()) == 1, rows())
check("row shows v4.5.1", w.table_mods.item(row_of("SAIN"), 3).text() == "v4.5.1")
check("no Bundled/Pinned chip on a normal mod", not {"Bundled", "Pinned"} & set(row_labels(row_of("SAIN"))))

# ================================================================================================
section("3. Pinned install: 'check for updates' unticked")
check("install finished", install_via_ui(FX / "Pappy-TacticalSelector-1.2.1.zip", track=False))
m = meta_of("client", "Pappy-TacticalSelector")
check("recorded as pinned", m.get("check_updates") is False, m)
check("no Forge lookup: no link, local title", m.get("link", "") == "" and "Tactical" in m.get("title", ""), m)
check("version read from the plugin = 1.2.1", m.get("version") == "1.2.1", m)
r = row_of("Pappy")
check("row has a 'Pinned' chip", r is not None and "Pinned" in row_labels(r), row_labels(r) if r is not None else rows())
shot(w, "installed_with_pinned")

# ================================================================================================
section("4. Right-click toggle")
go(0)
pump(0.3)
r = row_of("Pappy")
MENU_PICK.append("Check This Mod for Updates Again")
w.show_installed_table_context_menu(w.table_mods.visualItemRect(w.table_mods.item(r, 2)).center())
pump(0.8)
m = meta_of("client", "Pappy-TacticalSelector")
check("flag cleared", m.get("check_updates", True) is True, m)
check("now matched on the Forge", m.get("title") == "Tactical Selector" and "3511" in m.get("link", ""), m)
r = row_of("Tactical Selector")
check("'Pinned' chip gone", r is not None and "Pinned" not in row_labels(r), rows())
MENU_PICK.append("Stop Checking This Mod")
w.show_installed_table_context_menu(w.table_mods.visualItemRect(w.table_mods.item(row_of("Tactical Selector"), 2)).center())
pump(0.8)
check("pinned again via the menu", meta_of("client", "Pappy-TacticalSelector").get("check_updates") is False)
check("a pinned mod is not re-matched on reload", meta_of("client", "Pappy-TacticalSelector").get("title") == "Tactical Selector")

# ================================================================================================
section("5. Bundled part: an archive that ships another Forge mod")
check("bundle installed", install_with_info(FX / "EpicBundle.zip", EPIC))
pr, ep = meta_of("client", "ProjectRefresh"), meta_of("server", "EpicRangeTime-Epic's All In One")
check("part keeps its OWN title/link", pr.get("title") == "Project Refresh" and "3456" in pr.get("link", ""), pr)
check("part's version comes from the plugin (1.0.0), not the bundle's 5.0.4", pr.get("version") == "1.0.0", pr.get("version"))
check("part remembers the bundle", (pr.get("bundled_in") or {}).get("title") == EPIC["title"], pr.get("bundled_in"))
check("the bundle's own part keeps the bundle's identity", ep.get("title") == EPIC["title"] and "bundled_in" not in ep, ep)
go(0)
w.load_installed_mods()
pump(0.6)
r = row_of("Project Refresh")
check("'Bundled' chip on the part", r is not None and "Bundled" in row_labels(r), row_labels(r) if r is not None else rows())
shot(w, "installed_with_bundled")
CLICKS.append("Open the bundle")
installed_tab.show_bundle_info(w, mod_named("Project Refresh"))
d = DIALOGS[-1]
check("bundle dialog names the bundle", EPIC["title"] in d["text"] and "bundle" in d["text"].lower(), d["text"])
check("dialog offers both pages", any("bundle's page" in b for b in d["buttons"]) and any("own Forge page" in b for b in d["buttons"]), d["buttons"])
check("'Open the bundle's page' opens it", OPENED and "1263" in OPENED[-1], OPENED)
CLICKS.append("own Forge page")
installed_tab.show_bundle_info(w, mod_named("Project Refresh"))
check("'Open its own Forge page' opens Project Refresh", "3456" in OPENED[-1], OPENED)

# ================================================================================================
section("6. Self-repair of a wrong recorded version")
from spt_stash.staging.metadata import save_mod_meta  # noqa: E402

bad = dict(meta_of("client", "ProjectRefresh"))
bad.pop("bundled_in", None)
bad["version"] = "5.0.4"  # what an old install stamped from the bundle
save_mod_meta(paths.STAGED_CLIENT / "ProjectRefresh", bad)
check("(setup) wrong version on disk", meta_of("client", "ProjectRefresh").get("version") == "5.0.4")
w.load_installed_mods()
pump(0.5)
check("a reload repairs it to 1.0.0", meta_of("client", "ProjectRefresh").get("version") == "1.0.0", meta_of("client", "ProjectRefresh").get("version"))
from spt_stash.catalog.matching import find_exact_catalog_match as exact6  # noqa: E402

pr6 = exact6("ProjectRefresh")
bad = {**meta_of("client", "ProjectRefresh"), "title": "SAIN", "link": exact6("SAIN")["link"] if exact6("SAIN") else meta_of("client", "SAIN")["link"], "description": f"<a href='{pr6['link']}'>page</a>", "forge": {"title": "SAIN"}}
save_mod_meta(paths.STAGED_CLIENT / "ProjectRefresh", bad)
w.load_installed_mods()
pump(0.5)
fixed6 = meta_of("client", "ProjectRefresh")
check("a reload gives a mod its own identity back", fixed6.get("link") == pr6["link"] and fixed6.get("title") == "Project Refresh" and "forge" not in fixed6, fixed6)

# ================================================================================================
section("7. Game-folder files, Windows paths, and .7z with the app's library path leaking in")
game = SPT / "EscapeFromTarkov_Data/Managed"
game.mkdir(parents=True, exist_ok=True)
(game / "Unity.InternalAPIEngineBridge.003.dll").write_bytes(b"ORIGINAL")
check("Dynamic Maps archive installs", install_via_ui(FX / "DynamicMaps.zip"))
check("Unity.VectorGraphics.dll added to the game folder", (game / "Unity.VectorGraphics.dll").is_file())
check("an existing game file was NOT overwritten", (game / "Unity.InternalAPIEngineBridge.003.dll").read_bytes() == b"ORIGINAL")
check("client and server parts staged", (paths.STAGED_CLIENT / "mpstark-dynamicmaps/DynamicMaps.dll").is_file() and (paths.STAGED_SERVER / "mpstark-dynamicmaps").is_dir())
check("parts share one version", meta_of("client", "mpstark-dynamicmaps").get("version") == meta_of("server", "mpstark-dynamicmaps").get("version") == "1.3.0")
check("Windows-path zip installs", install_via_ui(FX / "WinPaths.zip"))
check("backslash entries became real folders", (SPT / "BepInEx/plugins/WinMod/WinMod.dll").is_file(), os.listdir(SPT / "BepInEx/plugins"))

os.environ["PATH"] = f"{FX / 'fakebin'}:{os.environ['PATH']}"
os.environ["LD_LIBRARY_PATH"] = "/tmp/_MEIleak"  # what the AppImage's bootloader exports to its children
sys.frozen = True
ok7 = install_via_ui(FX / "SevenMod.7z")
leaked = Path("/tmp/7z_ld_path").read_text() if Path("/tmp/7z_ld_path").exists() else "?"
check(".7z installs", ok7 and (SPT / "BepInEx/plugins/SevenMod/SevenMod.dll").is_file(), [d["text"] for d in DIALOGS[-2:]])
check("7z was NOT started with the app's bundle on LD_LIBRARY_PATH (issue #16)", leaked == "", repr(leaked))
from spt_stash.ui.dialogs import StageInstallDialog  # noqa: E402

for archive in (FX / "SevenMod.7z", FX / "SAIN.zip"):
    dlg = StageInstallDialog(archive, {"title": "Preview Test", "version": "1.0"})
    rows_ = [(dlg.tree.topLevelItem(i).text(0), dlg.tree.topLevelItem(i).text(1)) for i in range(dlg.tree.topLevelItemCount())]
    kind = archive.suffix
    check(f"{kind} preview shows the real file paths, not 7-Zip's banner", rows_ and not any("7-Zip" in t or "Scanning" in t or "Listing archive" in t for _, t in rows_), rows_[:4])
    if kind == ".7z":
        check(".7z preview classifies the plugin as a client file like .zip does", ("Client (BepInEx/plugins)", "BepInEx/plugins/SevenMod/SevenMod.dll") in rows_, rows_)
        check(".7z preview marks folders with a trailing slash like .zip", ("Client (BepInEx/plugins)", "BepInEx/") in rows_, rows_)
        shot(dlg, "stage_dialog_7z")
    else:
        check(".zip preview splits client and server parts", {"Client (BepInEx/plugins)", "Server (user/mods)"} <= {t for t, _ in rows_}, rows_[:4])
os.environ["LD_LIBRARY_PATH_ORIG"] = "/opt/mine"
install_via_ui(FX / "SevenMod.7z")
check("the user's own LD_LIBRARY_PATH is restored for 7z", Path("/tmp/7z_ld_path").read_text() == "/opt/mine", Path("/tmp/7z_ld_path").read_text())
del os.environ["LD_LIBRARY_PATH"], os.environ["LD_LIBRARY_PATH_ORIG"]
del sys.frozen

# ================================================================================================
section("8. Installed tab: toggle, chips, search, bulk actions, delete")
go(0)
w.load_installed_mods()
pump(0.6)
n_rows = w.table_mods.rowCount()
check("several mods listed", n_rows >= 6, rows())
live = SPT / "BepInEx/plugins/WinMod"
inode = (paths.STAGED_CLIENT / "WinMod/WinMod.dll").stat().st_ino
mod = mod_named("WinMod")
check("(setup) found the mod to toggle", mod is not None, rows())
w.toggle_mod(mod)
pump(0.5)
check("disable removes only the link", not live.exists() and (paths.STAGED_CLIENT / "WinMod/WinMod.dll").is_file())
w.load_installed_mods()
w.toggle_mod(mod_named("WinMod"))
pump(0.5)
check("re-enable restores a relative link to the same file", live.is_symlink() and not os.path.isabs(os.readlink(live)) and (live / "WinMod.dll").stat().st_ino == inode)
w.installed_search.setText("sain")
pump(0.5)
vis = [r for r in range(w.table_mods.rowCount()) if not w.table_mods.isRowHidden(r)]
check("search narrows to SAIN", len(vis) == 1, [w.table_mods.item(r, 2).text() for r in vis])
w.installed_search.setText("")
pump(0.4)
w.chip_server.click()
pump(0.4)
vs = [r for r in range(w.table_mods.rowCount()) if not w.table_mods.isRowHidden(r)]
check("Server chip filters rows", 0 < len(vs) < n_rows, (len(vs), n_rows))
w.chip_all.click()
pump(0.4)
for name in ("WinMod", "SevenMod"):
    w._on_mod_row_checked(mod_named(name), True)
pump(0.2)
check("bulk bar counts the selection", "2" in w.lbl_bulk_count.text(), w.lbl_bulk_count.text())
w.btn_bulk_disable.click()
pump(0.6)
check("bulk disable removed both links", not (SPT / "BepInEx/plugins/WinMod").exists() and not (SPT / "BepInEx/plugins/SevenMod").exists())
w.load_installed_mods()
for name in ("WinMod", "SevenMod"):
    w._on_mod_row_checked(mod_named(name), True)
w.btn_bulk_enable.click()
pump(0.6)
check("bulk enable restored both", (SPT / "BepInEx/plugins/WinMod").is_symlink() and (SPT / "BepInEx/plugins/SevenMod").is_symlink())
w.load_installed_mods()
w._on_mod_row_checked(mod_named("SevenMod"), True)
w.btn_bulk_delete.click()
pump(0.8)
check("bulk delete removes the mod from stash and game", not (paths.STAGED_CLIENT / "SevenMod").exists() and not (SPT / "BepInEx/plugins/SevenMod").exists())

# ================================================================================================
section("9. Update check on hand-installed plugins (issue #15), a pinned mod, a bundled part")
shutil.rmtree(SPT / ".staged", ignore_errors=True)
for p in list((SPT / "BepInEx/plugins").iterdir()) + list((SPT / "SPT_Runtime/user/mods").iterdir()):
    p.unlink() if p.is_symlink() else shutil.rmtree(p) if p.is_dir() else p.unlink()
paths.ensure_dirs()
for i in range(1, 13):  # plugins put in by hand: real folders, no metadata anywhere
    d = SPT / f"BepInEx/plugins/TestPlugin{i:02d}"
    d.mkdir()
    (d / f"TestPlugin{i:02d}.dll").write_bytes(plugin_dll(f"com.test.plugin{i:02d}", f"Test Plugin {i:02d}", "1.0.0"))
(SPT / "BepInEx/plugins/DrakiaXYZ-BigBrain.dll").write_bytes(plugin_dll("xyz.drakia.bigbrain", "BigBrain", "1.5.0"))
(SPT / "BepInEx/plugins/DrakiaXYZ-Waypoints").mkdir()
(SPT / "BepInEx/plugins/DrakiaXYZ-Waypoints/Waypoints.dll").write_bytes(plugin_dll("xyz.drakia.waypoints", "Waypoints", "1.9.0"))
check("WTT CommonLib installed through the app (two halves)", install_with_info(FX / "WTT-CommonLib.zip", COMMON))
go(0)
w.load_installed_mods()
pump(0.8)
mods = w.all_installed_mods
check("all hand-installed plugins were adopted", len(mods) >= 15, len(mods))
check("adopted folders are now symlinks", all(p.is_symlink() for p in (SPT / "BepInEx/plugins").iterdir()))
unknown = [m["name"] for m in mods if not (load_mod_meta(m["staged_path"]) or {}).get("version")]
check("every adopted plugin has a version read from its DLL", not unknown, unknown)
shot(w, "installed_handinstalled")
from PySide6.QtWidgets import QPushButton  # noqa: E402


def badge_of(name):
    """The green '-> vX' button in a row's Version cell, or None."""
    r = row_of(name)
    cell = w.table_mods.cellWidget(r, 3) if r is not None else None
    return next((b for b in cell.findChildren(QPushButton)), None) if cell else None


def visible_rows():
    return [w.table_mods.item(r, 2).text() for r in range(w.table_mods.rowCount()) if not w.table_mods.isRowHidden(r)]


QUEUED = []
w.start_dependency_queue_download = lambda queue, target: QUEUED.append(queue)  # real downloads need the Forge
w.refresh_update_badges()
pump(0.3)
check("Updates chip counts the 3 plugins with a newer release", w.chip_updates.text() == "Updates 3", w.chip_updates.text())
check("Update All shows the same count and is enabled", w.btn_update_all.text() == "Update All (3)" and w.btn_update_all.isEnabled(), w.btn_update_all.text())
check("each outdated plugin shows its new version under the current one", [badge_of(f"Test Plugin {i}").text() if badge_of(f"Test Plugin {i}") else None for i in (10, 11, 12)] == ["\u2192 v2.0.0"] * 3)
check("up-to-date plugins have no badge", badge_of("Test Plugin 01") is None and badge_of("BigBrain") is None)
check("no 'v0' anywhere in the table", not any("v0 " in t or t == "v0" for t in rows()))
shot(w, "installed_with_update_badges")
w.chip_updates.click()
pump(0.4)
check("the Updates chip shows only those 3", len(visible_rows()) == 3 and all("Test Plugin 1" in n for n in visible_rows()), visible_rows())
w.chip_all.click()
pump(0.3)

MENU_PICK.append("Skip this version")
badge_of("Test Plugin 12").click()
pump(0.6)
check("Skip this version removes the badge and lowers the count", badge_of("Test Plugin 12") is None and w.chip_updates.text() == "Updates 2", w.chip_updates.text())
check("the skip is remembered in the mod's metadata", meta_of("client", "TestPlugin12").get("skip_version") == "2.0.0", meta_of("client", "TestPlugin12"))

w.btn_update_all.click()
pump(0.3)
check("Update All queues exactly the 2 remaining updates, with their Forge download links",
      len(QUEUED) == 1 and sorted(q["title"] for q in QUEUED[0]) == ["Test Plugin 10", "Test Plugin 11"] and all(q["download_url"] and q["version"] == "2.0.0" for q in QUEUED[0]), QUEUED)
QUEUED.clear()
check("Update Selected is disabled with nothing selected", not w.btn_bulk_update.isEnabled())
w._on_mod_row_checked(mod_named("BigBrain"), True)
pump(0.2)
check("a selected mod with no update does not enable it", not w.btn_bulk_update.isEnabled(), w.btn_bulk_update.text())
w._on_mod_row_checked(mod_named("Test Plugin 11"), True)
pump(0.2)
count_ = w.lbl_bulk_count.text()
w.lbl_bulk_count.setText("1091 of 1091 selected")
w.btn_bulk_update.setText("Update (34)")
pump(0.3)
shot(w, "bulk_bar")
bar_ = w.btn_bulk_update.parentWidget()
need_ = w.width() - bar_.width() + bar_.sizeHint().width()
check("bulk bar: its labels fit in a 1276 px window", need_ <= 1276, need_)
w.lbl_bulk_count.setText(count_)
w.update_bulk_actions_bar()
check("selecting an outdated mod enables 'Update (1)'", w.btn_bulk_update.isEnabled() and w.btn_bulk_update.text() == "Update (1)", w.btn_bulk_update.text())
w.btn_bulk_update.click()
pump(0.3)
check("Update Selected queues only the selected outdated mod", len(QUEUED) == 1 and [q["title"] for q in QUEUED[0]] == ["Test Plugin 11"], QUEUED)
QUEUED.clear()
w._on_mod_row_checked(mod_named("BigBrain"), False)
w._on_mod_row_checked(mod_named("Test Plugin 11"), False)

installed_tab.set_update_tracking(w, mod_named("Test Plugin 10"), False)
pump(0.6)
check("a pinned mod drops out: chip is down to 1 and its tooltip says why", w.chip_updates.text() == "Updates 1" and "pinned" in w.chip_updates.toolTip(), (w.chip_updates.text(), w.chip_updates.toolTip()))
check("the pinned mod has no badge", badge_of("Test Plugin 10") is None)
n_dialogs = len(DIALOGS)
w.check_installed_mod_updates()
pump(0.3)
check("'Check Updates' no longer opens a dialog", len(DIALOGS) == n_dialogs, DIALOGS[n_dialogs:])

# ================================================================================================
section("10. Browse tab (catalog loaded from the cache)")
go(2)
pick_spt("all")
ok = wait_for(lambda: w.list_remote.count() > 80, 30)
all_n = w.list_remote.count()
check("catalog list populated", ok, all_n)
pick_spt("")
pump(0.5)
w.set_installed_spt_ver("SPT 4.1.6")
pick_spt("all")
pick_spt("")
pump(0.5)
shown = [w.list_remote.item(i).data(Qt.UserRole)["title"] for i in range(w.list_remote.count())]
check("the filter keeps a mod listed for 4.1.6 on a 4.1.6 install, and drops a 5.0.0-only and a 4.1.5-only one", "Fits Fine Mod" in shown and "Five Only Mod" not in shown and "Old Only Mod" not in shown, shown[:5])
w.set_installed_spt_ver("SPT 4.1.3")  # an older 4.1 install still sees a release listed for 4.1.6 (a maybe)
pump(0.5)
shown3 = [w.list_remote.item(i).data(Qt.UserRole)["title"] for i in range(w.list_remote.count())]
check("a 4.1.3 install still lists a mod badged 4.1.6 (not exact string equality)", "Fits Fine Mod" in shown3 and "Five Only Mod" not in shown3, shown3[:5])
w.set_installed_spt_ver("SPT 4.1.6")
pump(0.5)
check("'filter for installed SPT version' narrows the list", 0 < w.list_remote.count() < all_n, (w.list_remote.count(), all_n))
pick_spt("all")
pump(0.5)
w.browse_search.setText("tactical selector")
pump(0.6)
check("search finds exactly Tactical Selector", w.list_remote.count() == 1, w.list_remote.count())
w.list_remote.setCurrentRow(0)
pump(1.5)
check("detail pane shows the mod", "Tactical" in plain(w.web_detail.toPlainText()), plain(w.web_detail.toPlainText())[:100])
shot(w, "browse_detail")
w.browse_search.setText("")
pump(0.4)
for i in range(w.combo_sort.count()):
    w.combo_sort.setCurrentIndex(i)
    pump(0.25)
check("all 5 sort modes keep the list intact", w.combo_sort.count() == 5 and w.list_remote.count() == all_n, (w.combo_sort.count(), w.list_remote.count(), all_n))

# ================================================================================================
section("11. Presets: save, apply, export, import round trip, delete")
go(0)
w.load_installed_mods()
pump(0.5)
import spt_stash.ui.tabs.presets as presets_tab  # noqa: E402


class _Dlg:
    def __init__(self, *a, **k):
        pass

    def exec(self):
        return QDialog.Accepted

    def get_data(self):
        return "UI Test Preset", "made by the harness"


presets_tab.SavePresetDialog = _Dlg
go(1)
w.create_preset_from_stash()
pump(0.6)
check("preset file written", any("UI Test Preset" in p.name for p in paths.PRESETS_DIR.glob("*.json")))
w.load_presets_list()
pump(0.4)
w.list_presets.setCurrentRow(0)
w.on_preset_selected()
pump(0.5)
detail = plain(w.web_preset_detail.toPlainText())
check("preset detail lists its mods", "Test Plugin" in detail, detail[:120])
check("status badges have no raw {braces}", "{" not in detail)
shot(w, "presets")
for p in (SPT / "BepInEx/plugins").iterdir():
    if p.is_symlink():
        p.unlink()
w.btn_apply_preset.click()
pump(1.0)
n_links = sum(1 for p in (SPT / "BepInEx/plugins").iterdir() if p.is_symlink())
check("applying the preset re-enabled its mods", n_links >= 14, n_links)
bar = w.web_preset_detail.verticalScrollBar()
bar.setValue(max(1, bar.maximum() // 2))
before = bar.value()
w.on_preset_selected()
pump(0.4)
check("preset list keeps its scroll position on re-render", abs(bar.value() - before) < 3, (before, bar.value()))
exp = OUT / "exported_preset.html"
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(exp), ""))
w.btn_export_preset.click()
pump(0.6)
check("preset exports as HTML", exp.exists() and exp.stat().st_size > 500, [d["text"][:120] for d in DIALOGS[-2:]])
html_text = exp.read_text(encoding="utf-8") if exp.exists() else ""
check("export has the manifest data block and leaks no local paths", "stash-manifest-data" in html_text and str(HOME) not in html_text and "file_path" not in html_text)
w.btn_delete_preset.click()
pump(0.6)
check("preset deleted", not any("UI Test Preset" in p.name for p in paths.PRESETS_DIR.glob("*.json")))
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(exp), ""))
w.import_preset_file()
pump(0.6)
check("importing the exported HTML brings the preset back", any("UI Test Preset" in p.name for p in paths.PRESETS_DIR.glob("*.json")), [d["text"][:100] for d in DIALOGS[-2:]])
stash_out = OUT / "stash_manifest.html"
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(stash_out), ""))
w.export_stash_manifest()
pump(0.6)
check("whole-stash manifest exports", stash_out.exists() and stash_out.stat().st_size > 500, [d["text"][:120] for d in DIALOGS[-2:]])

# ================================================================================================
section("12. Performance tab")
go(4)
w.chk_perf_fsr4.setChecked(True)
w.chk_perf_gamemode.setChecked(True)
w.chk_perf_cpu.setChecked(True)
w.txt_server_cores.setText("0-3")
w.txt_client_cores.setText("4-7")
w.save_and_apply_performance_settings()
pump(0.4)
saved = json.load(open(HOME / ".config/spt-mod-manager/config.json"))
check("settings saved to config", saved.get("enable_fsr4") and saved.get("enable_gamemode") and saved.get("server_cpu_cores") == "0-3", saved)
check("no launch scripts or binaries were rewritten", not (SPT / "launcher.sh").exists() and not (SPT / "server.sh").exists())
from spt_stash.system.process import perf_launch_spec  # noqa: E402

_, env = perf_launch_spec(load_config(), "client")
check("launch spec carries the env vars", env == {"PROTON_FSR4_UPGRADE": "1"}, env)
w.auto_detect_cpu_allocation_ui()
pump(0.3)
check("auto-detect fills the core fields", bool(w.txt_server_cores.text()) and bool(w.txt_client_cores.text()))
shot(w, "performance")

# ================================================================================================
section("13. Settings dialog")
from spt_stash.ui.dialogs import SettingsDialog  # noqa: E402

sd = SettingsDialog(w)
sd.txt_prefix.setText("/tmp/my-prefix")
sd.save_settings()
pump(0.3)
check("prefix saved", load_config().get("wine_prefix") == "/tmp/my-prefix")
from spt_stash.system.hardware import find_wine_prefix  # noqa: E402

check("configured prefix wins over auto-detect", str(find_wine_prefix(SPT, "/tmp/my-prefix")) == "/tmp/my-prefix")
old_proton, made_pfx = HOME / "protons/GE-Proton9-1", HOME / "made-pfx"
(old_proton).mkdir(parents=True)
(old_proton / "proton").touch()
(made_pfx / "drive_c").mkdir(parents=True)
(made_pfx / "config_info").write_text(f"GE-Proton9-1\n{old_proton}/files/share/fonts/\n")
check("auto names the newest Proton for a prefix that isn't there yet", sd.newest_proton in sd.combo_proton.itemText(0) and "made your prefix" not in sd.combo_proton.itemText(0), sd.combo_proton.itemText(0))
sd.txt_prefix.setText(str(made_pfx))
check("...and the Proton that made the prefix for one that is", "GE-Proton9-1, which made your prefix" in sd.combo_proton.itemText(0), sd.combo_proton.itemText(0))
sd.txt_spt.setText("")
n = len(DIALOGS)
sd.save_settings()
check("blank required paths are refused", len(DIALOGS) > n and "required" in DIALOGS[-1]["text"].lower(), DIALOGS[-1:])
shot(sd, "settings")
w.browse_search.setText("Server Value Modifier")
check("Browse search can be pre-filled (the SVM prompt does this)", w.browse_search.text() == "Server Value Modifier")
w.browse_search.setText("")
sd2 = SettingsDialog(w)
sleeper = subprocess.Popen(["sleep", "1.5"])
sd2._watch_greed_launch(sleeper, timeout_s=10)
check("Greed button shows Launching... and is disabled", "Launching" in sd2.btn_greed.text() and not sd2.btn_greed.isEnabled(), sd2.btn_greed.text())
wait_for(lambda: sd2.btn_greed.isEnabled(), 10)
check("Greed button restores when the process ends", sd2.btn_greed.isEnabled() and "Launching" not in sd2.btn_greed.text(), sd2.btn_greed.text())

# ================================================================================================
section("14. Server start/stop with fake servers")
mods_dir = SPT / "SPT_Runtime/user/mods/BoxesLike"
(mods_dir / "database").mkdir(parents=True, exist_ok=True)
(mods_dir / "database/itemsToAdd.json").write_text("{}")
(mods_dir / "database/crateContents.json").write_text("{}")
srv = SPT / "SPT_Runtime/SPT.Server.Linux"
srv.write_text(f"""#!/bin/sh
# fake SPT server: like BoxesAtRef it only works once the backslash-named files exist
if [ ! -e "{mods_dir}/database\\itemsToAdd.json" ]; then
  echo "Could not find file '{mods_dir}/database\\itemsToAdd.json'." >&2
  exit 1
fi
echo "Server has started, happy playing"
sleep 300
""")
srv.chmod(0o755)
DIALOGS.clear()
CLICKS.append("Add links")
check("server is not running", not mw.is_server_running())
w.btn_server_control.click()
ok = wait_for(lambda: any("stopped right after" in d["title"] for d in DIALOGS), 30)
check("crash dialog shown when the server dies at startup", ok, DIALOGS)
if ok:
    d = next(d for d in DIALOGS if "stopped right after" in d["title"])
    check("dialog shows the server's error", "Could not find file" in d["text"], d["text"][:200])
    check("dialog offers 'Add links and restart'", any("Add links" in b for b in d["buttons"]), d["buttons"])
check("clicking it created the backslash-named links", wait_for(lambda: (mods_dir / "database\\itemsToAdd.json").is_symlink(), 15), os.listdir(mods_dir))
check("every file in the folder got a link", (mods_dir / "database\\crateContents.json").is_symlink())
check("links are relative and resolve", os.readlink(mods_dir / "database\\itemsToAdd.json") == "database/itemsToAdd.json" and (mods_dir / "database\\itemsToAdd.json").exists())
check("server restarted and is running", wait_for(mw.is_server_running, 20))
w.check_server_status()  # the window also does this on a 3 second timer
check("status dot goes green when running", "Running" in w.server_status_lbl.text() and "#" in w.server_dot.styleSheet(), w.server_status_lbl.text())
shot(w, "server_running")
launcher = subprocess.Popen(["bash", "-c", "exec -a SPT.Launcher.Linux sleep 120"])
pump(0.5)
DIALOGS.clear()
CLICKS.append("Cancel")
w.btn_server_control.click()
pump(0.8)
warn = [d for d in DIALOGS if "Launcher" in d["title"]]
check("stopping with the launcher open warns first", bool(warn), DIALOGS)
check("warning offers Stop Anyway / Cancel", bool(warn) and any("Stop Anyway" in b for b in warn[0]["buttons"]) and any("Cancel" in b for b in warn[0]["buttons"]), warn)
check("Cancel leaves the server running", mw.is_server_running())
CLICKS.append("Stop Anyway")
w.btn_server_control.click()
check("Stop Anyway stops the server", wait_for(lambda: not mw.is_server_running(), 20))
launcher.kill()

# ================================================================================================
section("14a. SVM without a preset on SPT 5: the server isn't started, and Greed.exe gets what it needs")
core_dll = SPT / "SPT_Runtime/SPTarkov.Server.Core.dll"
old_dll = core_dll.read_bytes() if core_dll.exists() else None
svm_staged = paths.STAGED_SERVER / "[SVM] Server Value Modifier"
svm_live = SPT / "SPT_Runtime/user/mods" / svm_staged.name
(svm_staged / "Loader").mkdir(parents=True)
(svm_staged / "ServerValueModifier.dll").touch()
(svm_staged / "Greed.exe").write_bytes(b'{"name": "Microsoft.WindowsDesktop.App", "version": "10.0.0"}')
(svm_staged / "Loader/loader.json").write_text('{"CurrentlySelectedPreset":"null"}')
svm_live.symlink_to(svm_staged)
umu, umu_log = Path.home() / ".local/share/spt-additions/runtime/umu-run", Path("/tmp/ui_umu_log")
umu.parent.mkdir(parents=True, exist_ok=True)
umu.write_text(f'#!/bin/sh\necho "$WINEPREFIX $@" >> {umu_log}\n[ "$1" = winetricks ] && [ -e /tmp/ui_umu_fail ] && exit 1\nexit 0\n')
umu.chmod(0o755)
save_prefix = load_config().get("wine_prefix", "")
cfg = load_config()
cfg["wine_prefix"] = "/tmp/svm prefix"
mw.config.save_config(cfg)


def svm_start(click):
    DIALOGS.clear()
    CLICKS.append(click)
    w.btn_server_control.click()
    pump(0.5)
    return [d["title"] for d in DIALOGS]


core_dll.write_bytes(b"5.0.1-RELEASE+731d7a2\x00")
check("an SPT 5 server with SVM and no preset asks first", svm_start("Cancel") == ["SVM Has No Preset"], DIALOGS)
check("it offers Greed.exe and switching SVM off", ["Open Greed.exe", "Switch SVM Off", "Cancel"] == sorted(DIALOGS[0]["buttons"], key=["Open Greed.exe", "Switch SVM Off", "Cancel"].index), DIALOGS)
check("Cancel doesn't start the server", not mw.is_server_running())
CLICKS.append("Cancel")
w.launch_spt()
check("Launch SPT asks too, and isn't left waiting", not mw.is_server_running() and w.btn_launch.isEnabled())
game = subprocess.Popen(["EscapeFromTarkov.exe", "60"], executable="/usr/bin/sleep")
check("Greed.exe isn't opened while the game is running", svm_start("Open Greed") == ["SVM Has No Preset", "Close the Game First"] and not umu_log.exists(), DIALOGS)
game.kill()
game.wait()
titles = svm_start("Open Greed")
wait_for(lambda: umu_log.exists() and "Greed.exe" in umu_log.read_text().splitlines()[-1] and "reg" not in umu_log.read_text().splitlines()[-1], 10)
calls = umu_log.read_text().splitlines() if umu_log.exists() else []
check("Greed.exe asks before it installs .NET", titles == ["SVM Has No Preset", "Install .NET?"], titles)
check("then .NET, the Windows version for Greed.exe only, and Greed.exe itself, all in the chosen prefix",
      len(calls) == 3 and calls[0].endswith("winetricks -q dotnetdesktop10") and "AppDefaults" in calls[1] and calls[2].endswith(f"{SPT}/Greed.exe")
      and all(c.startswith("/tmp/svm prefix ") for c in calls), calls)
check("the server wasn't started", not mw.is_server_running())
wait_for(lambda: False, 1)
Path("/tmp/ui_umu_fail").touch()
umu_log.unlink(missing_ok=True)
svm_start("Open Greed")
check("a failed .NET install is reported", wait_for(lambda: any("could not be installed" in d["text"] for d in DIALOGS), 10), DIALOGS)
check("and Greed.exe isn't opened after it", len(umu_log.read_text().splitlines()) == 1, umu_log.read_text())
Path("/tmp/ui_umu_fail").unlink()
svm_start("Switch SVM Off")
check("switching SVM off starts the server", wait_for(mw.is_server_running, 15) and not svm_live.is_symlink() and (svm_staged / "Greed.exe").exists())
w._stop_server()
wait_for(lambda: not mw.is_server_running(), 20)
svm_live.symlink_to(svm_staged)
(svm_staged / "Presets").mkdir()
(svm_staged / "Presets/Mine.json").write_text("{}")
(svm_staged / "Loader/loader.json").write_text('{"CurrentlySelectedPreset":"Mine"}')
w.btn_server_control.click()
check("with a preset the server starts without asking", wait_for(mw.is_server_running, 15), DIALOGS[-1:])
w._stop_server()
wait_for(lambda: not mw.is_server_running(), 20)
(svm_staged / "Loader/loader.json").write_text('{"CurrentlySelectedPreset":"null"}')
core_dll.write_bytes(b"4.1.6-RELEASE+731d7a2\x00")
DIALOGS.clear()
w.btn_server_control.click()
check("SPT 4 starts without a preset, as before", wait_for(mw.is_server_running, 15) and not DIALOGS, DIALOGS)
w._stop_server()
wait_for(lambda: not mw.is_server_running(), 20)
DIALOGS.clear()
ANSWER["question"] = QMessageBox.No
w.on_remote_mod_installed(True, "", {"title": "Server Value Modifier [SVM]"})
w.on_remote_mod_installed(True, "", {"title": "Some Other Mod"})
ANSWER["question"] = None
check("installing SVM offers to set it up, other mods don't", [d["title"] for d in DIALOGS] == ["Set Up SVM"], DIALOGS)
svm_live.unlink()
shutil.rmtree(svm_staged)
shutil.rmtree(umu.parent.parent)
(SPT / "Greed.exe").unlink()
if old_dll is None:
    core_dll.unlink()
else:
    core_dll.write_bytes(old_dll)
cfg = load_config()
cfg["wine_prefix"] = save_prefix
mw.config.save_config(cfg)
w.load_installed_mods()
DIALOGS.clear()

# ================================================================================================
section("14b. Launch SPT starts the server (setting on by default) and stops it safely when the launcher closes")
import socket  # noqa: E402
import threading  # noqa: E402

from spt_stash.config import save_config  # noqa: E402

LOG = Path("/tmp/ui_launch_log")
w._session_poll_ms = 150  # the real app polls every 2 s


def write_server(body):
    srv.write_text("#!/bin/sh\n" + body)
    srv.chmod(0o755)


def write_launcher(life, game=0):
    """A launcher that stays open (a process named SPT.Launcher.*) for `life` seconds, and optionally a game that outlives it."""
    body = f'#!/bin/bash\necho "launcher $(date +%s.%N)" >> {LOG}\n'
    if game:
        body += f"(exec -a EscapeFromTarkov.exe sleep {game}) &\n"
    body += f"exec -a SPT.Launcher.Linux sleep {life}\n"
    (SPT / "SPT_Runtime/SPT.Launcher.Linux").write_text(body)
    (SPT / "SPT_Runtime/SPT.Launcher.Linux").chmod(0o755)


def events():
    return [ln.split()[0] for ln in LOG.read_text().splitlines()] if LOG.exists() else []


class Listener:
    """Stands in for a server that takes a moment after its process starts before it accepts connections."""
    sock = None

    def start_after(self, delay):
        def run():
            time.sleep(delay)
            sk = socket.socket()
            sk.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sk.bind(("127.0.0.1", 6969))
            sk.listen(5)
            Listener.sock = sk

        threading.Thread(target=run, daemon=True).start()

    def stop(self):
        if Listener.sock:
            Listener.sock.close()
            Listener.sock = None


lst = Listener()


def reset_world():
    if mw.is_server_running():
        mw.stop_server()
        wait_for(lambda: not mw.is_server_running(), 20)
    lst.stop()
    wait_for(lambda: not mw.running_client_apps(), 20)  # let leftover fake launchers and games exit
    LOG.unlink(missing_ok=True)


# --- A: on by default; server first, launcher second; stopped only after BOTH the launcher and the game are closed
reset_world()
write_server(f'echo "server $(date +%s.%N)" >> {LOG}\nsleep 300\n')
write_launcher(life=2, game=6)  # the launcher closes after 2 s, the game it started stays open for 6 s
cfg0 = load_config()
cfg0.pop("start_server_with_launch", None)
save_config(cfg0)
check("the setting defaults to on (no key saved)", load_config().get("start_server_with_launch", True) is True)
sd3 = SettingsDialog(w)
sd3.show()
pump(0.3)
shot(sd3, "settings_start_server")
check("Settings shows the option ticked by default", sd3.chk_start_server.isChecked() and "Launch SPT" in sd3.chk_start_server.text(), sd3.chk_start_server.text())
check("and says the server is stopped when the launcher closes", "stop it when the launcher closes" in sd3.chk_start_server.text(), sd3.chk_start_server.text())
sd3.close()

DIALOGS.clear()
lst.start_after(2.0)  # the server accepts connections 2 s after it is started
w.btn_launch.click()
check("Launch SPT starts the server", wait_for(lambda: mw.is_server_running() and "server" in events(), 10), events())
check("the launcher waits for the server to be ready", "launcher" not in events() and not w.btn_launch.isEnabled() and "server" in w.btn_launch.text().lower(), (events(), w.btn_launch.text()))
w.launch_spt()  # a second request while waiting must not open it twice
check("the launcher opens once the server accepts connections", wait_for(lambda: "launcher" in events(), 20), events())
check("the button is back to normal", wait_for(lambda: w.btn_launch.isEnabled() and w.btn_launch.text() == "Launch SPT", 5), w.btn_launch.text())
pump(0.5)
check("the server keeps running while the launcher is open", mw.is_server_running() and "SPT Launcher" in mw.running_client_apps(), mw.running_client_apps())
check("the launcher closes", wait_for(lambda: "SPT Launcher" not in mw.running_client_apps(), 10), mw.running_client_apps())
pump(1.2)  # well past the debounce, but the game is still open
check("the launcher is closed but the game is still open: the server is NOT stopped", mw.is_server_running() and "Escape From Tarkov" in mw.running_client_apps(), mw.running_client_apps())
check("once the game closes too, the server is stopped", wait_for(lambda: not mw.is_server_running(), 20), mw.running_client_apps())
pump(0.5)
check("server first, launcher second, launcher exactly once", events() == ["server", "launcher"], events())
check("the automatic stop is not reported as a crash", not any("stopped right after" in d["title"] for d in DIALOGS), [(d["title"], d["text"][:160]) for d in DIALOGS])

# --- B: a server that was already running (started from the sidebar) is never stopped by Launch SPT
reset_world()
write_launcher(life=1.5)
lst.start_after(0.5)
w.btn_server_control.click()
check("server started from the sidebar and listening", wait_for(lambda: mw.is_server_running() and Listener.sock is not None, 20))
w.btn_launch.click()
check("with the server already running it only opens the launcher (no second server)", wait_for(lambda: events().count("launcher") == 1, 10) and events() == ["server", "launcher"], events())
check("the launcher closes", wait_for(lambda: "SPT Launcher" not in mw.running_client_apps(), 10))
pump(1.5)
check("a server Launch SPT did not start is not stopped when the launcher closes", mw.is_server_running())

# --- C: off, Launch SPT only opens the launcher
reset_world()
cfg0 = load_config()
cfg0["start_server_with_launch"] = False
save_config(cfg0)
sd4 = SettingsDialog(w)
check("Settings shows the option unticked when it is off", not sd4.chk_start_server.isChecked())
write_launcher(life=1)
w.btn_launch.click()
check("with the option off, Launch SPT only opens the launcher", wait_for(lambda: events() == ["launcher"], 10) and not mw.is_server_running(), (events(), mw.is_server_running()))
pump(1.0)
check("and it did not start a server in the background", events() == ["launcher"] and not mw.is_server_running(), events())
sd4.chk_start_server.setChecked(True)
sd4.save_settings()
check("ticking it in Settings and saving turns it back on", load_config().get("start_server_with_launch") is True, load_config().get("start_server_with_launch"))

# --- C2: which launcher is opened (#46)
RT = SPT / "SPT_Runtime"
(RT / "SPT.Launcher.exe").write_bytes(b"MZ")
(RT / "SPT.Launcher.exe").chmod(0o644)


def launch_with(**settings):
    reset_world()
    DIALOGS.clear()
    save_config({**load_config(), "start_server_with_launch": False, **settings})
    w.btn_launch.click()
    pump(1.0)
    return LOG.read_text().strip() if LOG.exists() else ""


write_launcher(life=1)
got = launch_with(launcher_script=str(RT / "SPT.Launcher.exe"))
check("a chosen SPT.Launcher.exe opens SPT's Linux launcher", got.startswith("launcher ") and not DIALOGS, (got, DIALOGS))
got = launch_with(launcher_script=str(SPT / "launcher.sh"))
check("the default launcher.sh, which SPT does not ship, falls back to SPT's Linux launcher", got.startswith("launcher ") and not DIALOGS, (got, DIALOGS))
got = launch_with(launcher_script=str(RT / "gone.sh"))
check("a chosen launcher that is missing is named, and nothing else is opened", got == "" and len(DIALOGS) == 1 and "gone.sh" in DIALOGS[0]["text"] and "launcher.sh" not in DIALOGS[0]["text"], (got, DIALOGS))
(RT / "SPT.Launcher.Linux").chmod(0o644)
got = launch_with(launcher_script=str(RT / "SPT.Launcher.Linux"))
check("a launcher that is not executable says so", got == "" and len(DIALOGS) == 1 and "not marked as executable" in DIALOGS[0]["text"], (got, DIALOGS))
(RT / "SPT.Launcher.Linux").write_text("#!/bin/bash\nexit 3\n")
(RT / "SPT.Launcher.Linux").chmod(0o755)
errors46, real_error = [], w.toast.error
w.toast.error = lambda m, *a, **k: errors46.append(m)
launch_with()
check("a launcher that dies right away is reported", wait_for(lambda: errors46, 8) and "SPT.Launcher.Linux stopped right after starting (code 3)" in errors46[0], errors46)
w.toast.error = real_error
reset_world()
DIALOGS.clear()
(RT / "SPT.Server.exe").write_bytes(b"MZ")
(RT / "SPT.Server.exe").chmod(0o755)  # executable, as SPT ships it
write_server(f'echo "server $(date +%s.%N)" >> {LOG}\nsleep 300\n')
save_config({**load_config(), "server_script": str(RT / "SPT.Server.exe"), "enable_cpu_pinning": True, "server_cpu_cores": "0"})
w.btn_server_control.click()
check("a chosen SPT.Server.exe starts SPT's Linux server, also with CPU pinning", wait_for(lambda: events() == ["server"] and mw.is_server_running(), 6) and not DIALOGS, (events(), DIALOGS))
reset_world()
save_config({**load_config(), "server_script": str(RT / "SPT.Server.Linux"), "enable_cpu_pinning": False})
picked = []
real_pick = QFileDialog.getOpenFileName
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: picked.append(a[3]) or ("", ""))
sd46 = SettingsDialog(w)
sd46.browse_launcher_script()
sd46.browse_server_script()
check("the file pickers list SPT's Linux programs", len(picked) == 2 and all("*.Linux" in f and ".exe" not in f for f in picked), picked)
QFileDialog.getOpenFileName = real_pick
save_config({**load_config(), "launcher_script": str(RT / "SPT.Launcher.Linux"), "start_server_with_launch": True})

# --- D: a server that dies at startup is not followed by the launcher
reset_world()
write_server(f'echo "server $(date +%s.%N)" >> {LOG}\necho boom >&2\nexit 1\n')
DIALOGS.clear()
CLICKS.append("Close")
w.btn_launch.click()
check("a server that crashes at startup shows why", wait_for(lambda: any("stopped right after" in d["title"] for d in DIALOGS), 30), [d["title"] for d in DIALOGS])
pump(2.5)
check("and the launcher is not opened after a failed server start", events() == ["server"], events())
check("the button is usable again after the failure", w.btn_launch.isEnabled() and w.btn_launch.text() == "Launch SPT", w.btn_launch.text())

# --- E: the stop rules, driven by an exact sequence of what is open
reset_world()
write_server("sleep 300\n")
real_apps = mw.running_client_apps


def run_watch(sequence, **kw):
    reset_world()
    p = subprocess.Popen([str(srv)])
    wait_for(mw.is_server_running, 10)
    calls = []
    seq = iter(sequence)
    mw.running_client_apps = lambda: calls.append(1) or next(seq, [])
    try:
        w._watch_launcher_session(p, **kw)
        stopped = wait_for(lambda: (p.poll(), not mw.is_server_running())[1], 6)  # poll() reaps it, as the app's next spawn does
    finally:
        mw.running_client_apps = real_apps
    return p, stopped, len(calls)


p, stopped, n = run_watch([["SPT Launcher"], [], ["Escape From Tarkov"], [], [], [], []])
check("a blip between the launcher closing and the game opening does not stop the server (stops on the 6th look)", stopped and n == 6, (stopped, n))
p, stopped, n = run_watch([], waited=89)
check("a launcher that never appears leaves the server running", not stopped and mw.is_server_running(), (stopped, n))
reset_world()
p = subprocess.Popen([str(srv)])
wait_for(mw.is_server_running, 10)
mw.stop_server()
wait_for(lambda: not mw.is_server_running(), 10)
asked = []
mw.running_client_apps = lambda: asked.append(1) or []
try:
    w._watch_launcher_session(p)
    pump(0.5)
finally:
    mw.running_client_apps = real_apps
check("if the server is already gone the watch does nothing", asked == [], asked)
reset_world()

# ================================================================================================
section("15. Update-available button and download strip")
from spt_stash.catalog.updates import newer_release  # noqa: E402

check("newer release detected", bool(newer_release({"tag_name": "v9.9.9", "html_url": "u"})))
w._on_app_update_found("v9.9.9", "https://github.com/j-cardell/spt-stash/releases/tag/v9.9.9")
pump(0.3)
check("button appears with the version", w.btn_update.isVisible() and "v9.9.9" in w.btn_update.text(), w.btn_update.text())
OPENED.clear()
w.btn_update.click()
check("clicking it opens the release page", OPENED and "v9.9.9" in OPENED[-1], OPENED)
versions_file, releases_file = paths.CACHE_DIR / "spt_versions.json", paths.CACHE_DIR / "spt_releases.json"
old_versions = versions_file.read_text() if versions_file.exists() else None
real_ver = w.installed_spt_ver
SPT_PAGE = "https://github.com/SP-Tushonka/build/releases/tag/"
versions_file.write_text(json.dumps(["5.0.1", "5.0.0", "4.1.7", "4.1.6"]))
releases_file.write_text(json.dumps({v: SPT_PAGE + v for v in ("5.0.1", "5.0.0", "4.1.7", "4.1.6")}))
w.installed_spt_ver = "SPT 5.0.0"
w.show_spt_update()
pump(0.3)
check("an SPT update for this install shows, with both versions", w.spt_banner.isVisible() and "5.0.1" in w.btn_spt_update.text() and "5.0.0" in w.btn_spt_update.text(), w.btn_spt_update.text())
check("it sits right above the SPT Stash one, and both texts fit", 0 < w.update_banner.y() - w.spt_banner.geometry().bottom() < 16
      and all(b.sizeHint().width() <= b.width() for b in (w.btn_spt_update, w.btn_update)), (w.spt_banner.geometry(), w.update_banner.geometry()))
shot(w, "update_banners")
OPENED.clear()
w.btn_spt_update.click()
check("clicking it opens that SPT release", OPENED == [SPT_PAGE + "5.0.1"], OPENED)
w.btn_spt_ignore.click()
pump(0.2)
check("the x hides that version and leaves the SPT Stash banner", not w.spt_banner.isVisible() and w.update_banner.isVisible() and load_config().get("ignored_spt") == "5.0.1")
versions_file.write_text(json.dumps(["5.0.2", "5.0.1", "5.0.0", "4.1.7", "4.1.6"]))
w.show_spt_update()
check("the next version shows again", w.spt_banner.isVisible() and "5.0.2" in w.btn_spt_update.text(), w.btn_spt_update.text())
w.installed_spt_ver = "SPT 4.1.7"
w.show_spt_update()
check("4.1 is never told to move to 5.0", not w.spt_banner.isVisible())
w.installed_spt_ver = None
w.show_spt_update()
check("nothing shows when the SPT version is unknown", not w.spt_banner.isVisible())
w.installed_spt_ver = real_ver
releases_file.unlink()
if old_versions is None:
    versions_file.unlink()
else:
    versions_file.write_text(old_versions)
cfg = load_config()
cfg.pop("ignored_spt", None)
mw.config.save_config(cfg)
w.show_spt_update()
w.show_download_progress("(2/5) Some Mod: Downloading... 40%", 40)
pump(0.2)
check("download strip shows a determinate bar", w.dl_frame.isVisible() and w.dl_bar.maximum() == 100 and w.dl_bar.value() == 40)
w.show_download_progress("Installing Some Mod...")
check("busy bar while installing", w.dl_bar.maximum() == 0)
w.hide_download_progress()
check("strip hides", not w.dl_frame.isVisible())

# ================================================================================================
section("16. Audit Dependencies (issue #18): clean names, found by Forge id, honest when the Forge says no")
from spt_stash.catalog import dependencies as D  # noqa: E402


def dep_node(e):
    return {"id": int(e["link"].split("/")[4]), "name": e["title"], "slug": e["link"].rsplit("/", 1)[1], "detail_url": e["link"], "dependencies": []}


REFUSE = set()
P0_ID = PLUGINS[0]["link"].split("/")[4]
NEEDS = {P0_ID: [BIGB, WAYP, COMMON, FIKA, FIKAS]}  # Test Plugin 01 needs five mods; the others need none
DEP_ASKS = []


def fake_api(path, timeout=10, tries=1):
    DEP_ASKS.append(path)
    pairs = re.search(r"/mods/dependencies\?mods=([^&]+)", path).group(1).split(",")
    if REFUSE:
        import io
        import urllib.error

        raise urllib.error.HTTPError(path, 429, "Too Many Requests", {}, io.BytesIO(b""))
    return {p_: [dep_node(e) for e in NEEDS.get(p_.split(":")[0], [])] for p_ in pairs}


D.api_get = fake_api
D._index_cache = (0.0, {})
w.remote_mods = list(CATALOG)
go(0)
w.load_installed_mods()
pump(0.6)
DIALOGS.clear()
w.dep_issues = {}
w.audit_installed_dependencies()
pump(0.8)
issues = w.dep_issues
check("the audit asks about all mods in one request", len(DEP_ASKS) == 1, DEP_ASKS)
check("audit found the one mod with problems", list(issues) == [PLUGINS[0]["title"]], list(issues))
missing = sorted(d["title"] for d in issues.get(PLUGINS[0]["title"], {}).get("missing", []))
check("only the two Fika mods are reported missing", missing == ["Project Fika", "Project Fika - Server"], missing)
check("BigBrain, Waypoints and CommonLib (installed under different names) are found", all(x not in " ".join(missing) for x in ("BigBrain", "Waypoints", "CommonLib")), missing)
check("the audit no longer asks an all-or-nothing question", not any("dependency issues" in d["text"].lower() for d in DIALOGS), [d["title"] for d in DIALOGS])


def name_cell_pills(name):
    for r in range(w.table_mods.rowCount()):
        it = w.table_mods.item(r, 2)
        if it and it.data(Qt.UserRole)["name"] == name:
            return [lb.text() for lb in w.table_mods.cellWidget(r, 2).findChildren(QLabel)]
    return []


check("the mod shows a 'Needs 2' pill", "Needs 2" in name_cell_pills(PLUGINS[0]["title"]), name_cell_pills(PLUGINS[0]["title"]))
w.show_dependency_popup(PLUGINS[0]["title"])
pump(0.3)
w.dep_popup.grab().save(str(OUT / "dependency_popup.png"))
w.grab().save(str(OUT / "installed_with_needs_pill.png"))
btns = {(b.property("dep_title"), b.property("dep_action")) for b in w.dep_popup.findChildren(QPushButton)}
check("each dependency has its own Install, Forge and Ignore", {(t, a) for t in ("Project Fika", "Project Fika - Server") for a in ("fix", "forge", "ignore")} <= btns, btns)
for b in w.dep_popup.findChildren(QPushButton):
    if b.property("dep_title") == "Project Fika" and b.property("dep_action") == "ignore":
        b.click()
        break
pump(0.5)
left = sorted(d["title"] for d in w.dep_issues.get(PLUGINS[0]["title"], {}).get("missing", []))
check("Ignore removes just that dependency", left == ["Project Fika - Server"], left)
check("and the pill drops to 'Needs 1'", "Needs 1" in name_cell_pills(PLUGINS[0]["title"]), name_cell_pills(PLUGINS[0]["title"]))
check("the ignore is saved in config.json", load_config().get("ignored_deps") == [FIKA["link"]], load_config().get("ignored_deps"))
w.audit_installed_dependencies()
pump(0.8)
again = sorted(d["title"] for d in w.dep_issues.get(PLUGINS[0]["title"], {}).get("missing", []))
check("a later audit does not bring the ignored mod back", again == ["Project Fika - Server"], again)
QUEUES = []
w.start_dependency_queue_download = lambda deps, target: QUEUES.append([d["title"] for d in deps])
w.show_dependency_popup(PLUGINS[0]["title"])
for b in w.dep_popup.findChildren(QPushButton):
    if b.property("dep_action") == "fix":
        b.click()
        break
pump(0.5)
check("Install queues just that one dependency", QUEUES == [["Project Fika - Server"]], QUEUES)
check("and the mod no longer shows a pill", not any(t.startswith("Needs") for t in name_cell_pills(PLUGINS[0]["title"])), name_cell_pills(PLUGINS[0]["title"]))
T0 = PLUGINS[0]["title"]
check("only ignored dependencies left: a muted '1 ignored' pill and no 'Needs'", "1 ignored" in name_cell_pills(T0) and not any(t.startswith("Needs") for t in name_cell_pills(T0)), name_cell_pills(T0))
w.show_dependency_popup(T0)
w.dep_popup.grab().save(str(OUT / "dependency_popup_ignored.png"))
undo = [b for b in w.dep_popup.findChildren(QPushButton) if b.property("dep_action") == "unignore"]
check("the popup lists the ignored mod with a 'Stop ignoring' button", [b.property("dep_title") for b in undo] == ["Project Fika"], [b.property("dep_title") for b in undo])
undo[0].click()
pump(0.5)
check("Stop ignoring brings it back as a normal dependency", [d["title"] for d in w.dep_issues[T0]["missing"]] == ["Project Fika"], w.dep_issues[T0])
check("the pill is 'Needs 1' again", "Needs 1" in name_cell_pills(T0), name_cell_pills(T0))
check("config.json no longer lists it", load_config().get("ignored_deps") == [], load_config().get("ignored_deps"))
w.audit_installed_dependencies()
pump(0.8)
check("a later audit now reports Fika again", "Project Fika" in [d["title"] for d in w.dep_issues[T0]["missing"]], w.dep_issues[T0])
w.show_dependency_popup(T0)
for b in w.dep_popup.findChildren(QPushButton):
    if b.property("dep_title") == "Project Fika" and b.property("dep_action") == "ignore":
        b.click()
        break
pump(0.5)
# Fika Server is still missing (the Install click above only queued a download, nothing was fetched), so the pill stays 'Needs 1'
check("it can be ignored again (toggle works both ways)", load_config().get("ignored_deps") == [FIKA["link"]] and [i["dep"]["title"] for i in w.dep_issues[T0]["ignored"]] == ["Project Fika"] and "Needs 1" in name_cell_pills(T0), (w.dep_issues[T0], name_cell_pills(T0)))
for m_ in w.all_installed_mods:  # as if the earlier audits had saved nothing
    meta_ = load_mod_meta(m_["staged_path"])
    if meta_ and meta_.pop("forge", None):
        save_mod_meta(m_["staged_path"], meta_)
REFUSE.add(P0_ID)  # the Forge rate-limits the app
DIALOGS.clear()
w.audit_installed_dependencies()
pump(0.8)
inc = [d for d in DIALOGS if "Incomplete" in d["title"] or "could not be checked" in d["text"]]
check("a refused audit is reported, never 'all dependencies satisfied'", bool(inc), [(d["title"], d["text"][:80]) for d in DIALOGS])
check("no false 'all satisfied' message for the refused audit", not any("All installed mods have their required" in d["text"] for d in DIALOGS))
ANSWER["question"] = None

# ================================================================================================
section("18. The real download queue end to end (only the Forge is faked): Update All and the popup's Install")
import io  # noqa: E402

from spt_stash.staging import workers as SW  # noqa: E402

T10 = PLUGINS[9]  # "Test Plugin 10": catalog says 2.0.0
SERVER_DEP = FIKAS


FORGE_MODS = {7301: ("ForgeAlpha", "Forge Alpha"), 7302: ("ForgeBeta", "Forge Beta"), 7303: ("ForgeGamma", "Forge Gamma"),
              7304: ("ForgeDelta", "Forge Delta"), 7321: ("ForgeInstall", "Forge Install"), 7322: ("ForgeNone", "Forge None"),
              7323: ("ForgeNoneTwo", "Forge None Two"), 7324: ("ForgeStale", "Forge Stale"), 7325: ("ForgeDepFive", "Forge Dep Five"),
              7311: ("HiddenAlpha", "Hidden Alpha"), 7312: ("HiddenBeta", "Hidden Beta"), 7313: ("HiddenGamma", "Hidden Gamma"), 7314: ("HiddenDelta", "Hidden Delta")}
BREAK = {}  # url fragment -> "raise" (the download fails) or "corrupt" (it arrives, but is not a zip)


def archive_for(url):
    """What the Forge would send for these download links: a real zip with a real plugin inside."""
    if any(k in url and v == "corrupt" for k, v in BREAK.items()):
        return b"this is not a zip file"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        if "/9010/" in url:
            ver = url.rstrip("/").rsplit("/", 1)[-1]
            zf.writestr("BepInEx/plugins/TestPlugin10/TestPlugin10.dll", plugin_dll("com.test.plugin10", "Test Plugin 10", ver))
            zf.writestr("BepInEx/plugins/TestPlugin10/Old.dll" if ver == "1.0.0" else "BepInEx/plugins/TestPlugin10/New.txt", b"x")
            zf.writestr("BepInEx/plugins/TestPlugin10/settings.ini", f"default-{ver}")
            if ver == "1.0.0":
                zf.writestr("BepInEx/plugins/TestPlugin10/OldNotes.txt", b"notes only v1 ships")
        elif "/9011/" in url:  # a single bare .dll whose own version never moves (the release is the same file each time)
            zf.writestr("BepInEx/plugins/TestPlugin11.dll", plugin_dll("com.test.plugin11", "Test Plugin 11", "1.0.0"))
        elif "/9012/" in url:  # a single bare .exe with no version inside it at all
            ver = url.rstrip("/").rsplit("/", 1)[-1]
            zf.writestr("BepInEx/plugins/TestTool12.exe", b"MZ tool " + ver.encode())
        elif (fm := re.search(r"/(73\d\d)/", url)):  # section 20: one folder-style plugin per mod id, version from the link
            folder, title = FORGE_MODS[int(fm.group(1))]
            ver = url.rstrip("/").rsplit("/", 1)[-1]
            zf.writestr(f"BepInEx/plugins/{folder}/{folder}.dll", plugin_dll(f"com.test.{folder.lower()}", title, ver))
        elif "/7102/" in url:
            zf.writestr("BepInEx/plugins/FitsUpdateMod/FitsUpdateMod.dll", plugin_dll("com.test.fitsupdatemod", "Fits Update Mod", "2.0.0"))
        elif "/7101/" in url:
            zf.writestr("BepInEx/plugins/FiveUpdateMod.dll", plugin_dll("com.test.fiveupdate", "Five Update Mod", "2.0.0"))
        elif "/7002/" in url:
            zf.writestr("BepInEx/plugins/FitsFine.dll", plugin_dll("com.test.fits", "Fits Fine Mod", "1.0.0"))
        elif "/7001/" in url:
            zf.writestr("BepInEx/plugins/FiveOnly.dll", plugin_dll("com.test.five", "Five Only Mod", "1.0.0"))
        elif "/3001/" in url:
            zf.writestr("SPT_Runtime/user/mods/Project-Fika-Server/FikaServer.dll", b"MZ fika server")
        else:
            raise RuntimeError(f"unexpected download {url}")
    return buf.getvalue()


class FakeDownload:
    def __init__(self, url):
        self.url = url
        self._b = io.BytesIO(archive_for(url))
        self.headers = {"Content-Disposition": f'attachment; filename="{url.rstrip("/").rsplit("/", 2)[-2]}-{url.rstrip("/").rsplit("/", 1)[-1]}.zip"'}

    def read(self, n=-1):
        return self._b.read(n)


FETCHED = []


def fake_download(url, timeout=10, tries=1, on_wait=None, stop=None):
    FETCHED.append(url)
    if any(k in url and v == "raise" for k, v in BREAK.items()):
        raise OSError("connection reset by the Forge")
    return FakeDownload(url)


SW.urlopen_retry = fake_download
w.__dict__.pop("start_dependency_queue_download", None)  # earlier sections replaced it with a recorder: use the real one
reset_sandbox()
DIALOGS.clear()
w.dep_issues = {}
w.load_installed_mods()
pump(0.5)

# a v1.0.0 comes in through the real queue, while the catalog still advertised 1.0.0 (as it did when it was first installed)
old = dict(T10, download_url=T10["download_url"].replace("/2.0.0", "/1.0.0"), version="1.0.0")
w.remote_mods = [old if m is T10 else m for m in CATALOG]
w.start_dependency_queue_download([old], None)
pump(5)
w.remote_mods = list(CATALOG)  # the Forge has moved on to 2.0.0 since


def rows(title):
    return [m for m in w.all_installed_mods if m["name"] == title]


def staged_dirs():
    return sorted(p.name for p in (SPT / ".staged/client").glob("*") if "Test" in p.name or "Plugin10" in p.name)


check("the real queue downloaded and installed v1.0.0", len(rows("Test Plugin 10")) == 1, [m["name"] for m in w.all_installed_mods][:6])
check("the installed copy really is 1.0.0 before the update", any(b"\x051.0.0" in d.read_bytes() for d in (SPT / ".staged/client").rglob("TestPlugin10.dll")))
check("it is enabled (linked into BepInEx/plugins)", any(p.is_symlink() for p in (SPT / "BepInEx/plugins").glob("*Plugin10*")) or any(p.is_symlink() for p in (SPT / "BepInEx/plugins").glob("*Test*")), list((SPT / "BepInEx/plugins").glob("*")))
P10 = SPT / ".staged/client/TestPlugin10"
(P10 / "presets").mkdir()  # what a user (or the mod itself) adds after installing
(P10 / "config.json").write_text("my settings")
(P10 / "settings.ini").write_text("my edited settings")  # a file the release ships, edited by the user
from spt_stash.staging import shipped as SH  # noqa: E402

first_record = SH.read_manifest(P10) or {}
check("the install recorded what the release shipped", {"TestPlugin10.dll", "Old.dll", "OldNotes.txt", "settings.ini"} <= set(first_record), sorted(first_record))
check("the record holds only release files, not the user's", "config.json" not in first_record and not any(k.startswith("presets") for k in first_record), sorted(first_record))
(P10 / "presets" / "mine.json").write_text("my preset")
before_dirs = staged_dirs()
w.refresh_update_badges()
check("the catalog's 2.0.0 shows as an update for it", "Test Plugin 10" in getattr(w, "update_info", {}), getattr(w, "update_info", None))

FETCHED.clear()
w.update_all_mods()
pump(6)
check("Update All fetched the 2.0.0 download", any(u.endswith("/2.0.0") for u in FETCHED), FETCHED)
check("no error dialog during the update", not any("Error" in d["title"] for d in DIALOGS), [(d["title"], d["text"][:80]) for d in DIALOGS])
w.load_installed_mods()
pump(0.5)
cur = rows("Test Plugin 10")
check("still exactly one 'Test Plugin 10' (updated in place, not installed twice)", len(cur) == 1 and staged_dirs() == before_dirs, (staged_dirs(), before_dirs))
dll_versions = []
for dll in (SPT / ".staged/client").rglob("TestPlugin10.dll"):
    dll_versions.append(dll.read_bytes())
check("the file on disk is the new version", len(dll_versions) == 1 and b"\x052.0.0" in dll_versions[0] and b"\x051.0.0" not in dll_versions[0], [d[20:70] for d in dll_versions])
def read_or_none(path):
    return path.read_text() if path.is_file() else None


check("the update kept the user's config and presets", read_or_none(P10 / "config.json") == "my settings" and read_or_none(P10 / "presets/mine.json") == "my preset", [str(p.relative_to(P10)) for p in P10.rglob("*")])
check("the new release's file arrived and the old release's code is gone", (P10 / "New.txt").is_file() and not (P10 / "Old.dll").exists(), [str(p.relative_to(P10)) for p in P10.rglob("*")])
check("a non-code file the new release dropped is removed (it was the release's own)", not (P10 / "OldNotes.txt").exists(), [str(p.relative_to(P10)) for p in P10.rglob("*")])
check("a shipped file the user edited keeps the user's edit", read_or_none(P10 / "settings.ini") == "my edited settings", read_or_none(P10 / "settings.ini"))
second_record = SH.read_manifest(P10) or {}
check("the new record is the new release's only", "New.txt" in second_record and "OldNotes.txt" not in second_record and "config.json" not in second_record, sorted(second_record))
check("there is exactly one record in the folder", [p.name for p in P10.rglob(".manifest.json")] == [".manifest.json"])
check("it stayed enabled after the update", any(p.is_symlink() for p in (SPT / "BepInEx/plugins").glob("*")), list((SPT / "BepInEx/plugins").glob("*")))
w.refresh_update_badges()
check("the update badge is gone afterwards", "Test Plugin 10" not in w.update_info, w.update_info)
check("and the Updates chip says so", w.chip_updates.text().strip() in ("Updates", "Updates 0"), w.chip_updates.text())

# enable/disable only adds or removes the one link to the folder: the record is not duplicated, lost or left behind
live10 = SPT / "BepInEx/plugins/TestPlugin10"
record_before = read_or_none(P10 / ".manifest.json")
tp10 = mod_named("Test Plugin 10")
w.toggle_mod(tp10)
pump(0.5)
check("disabling removes the link and keeps the record in the stash", not live10.exists() and read_or_none(P10 / ".manifest.json") == record_before, live10.exists())
w.load_installed_mods()
w.toggle_mod(mod_named("Test Plugin 10"))
pump(0.5)
check("enabling links it again; the record is unchanged and still the only one", live10.is_symlink() and read_or_none(P10 / ".manifest.json") == record_before and len(list(P10.rglob(".manifest.json"))) == 1, str(record_before)[:60])
check("the game folder sees the record only inside the mod's folder", [p.name for p in (SPT / "BepInEx/plugins").glob(".manifest*")] == [], list((SPT / "BepInEx/plugins").glob(".*")))
ANSWER["question"] = QMessageBox.Yes
w.load_installed_mods()
w.delete_mod(mod_named("Test Plugin 10"))
pump(0.5)
ANSWER["question"] = None
check("deleting the mod leaves no record anywhere in the stash", not list((SPT / ".staged").rglob(".manifest.json")) and not P10.exists(), [str(p) for p in (SPT / ".staged").rglob(".manifest.json")])

# single-file mods (a bare .dll / .exe): the update must be recorded, or the badge never clears (found on a real install)
P11, P12 = PLUGINS[10], PLUGINS[11]
old11 = dict(P11, download_url=P11["download_url"].replace("/2.0.0", "/1.0.0"), version="1.0.0")
old12 = dict(P12, download_url=P12["download_url"].replace("/2.0.0", "/1.0.0"), version="1.0.0")
reset_sandbox()
paths.ensure_dirs()  # the app makes these at startup
w.remote_mods = [old11 if m is P11 else old12 if m is P12 else m for m in CATALOG]
w.start_dependency_queue_download([old11, old12], None)
pump(7)
w.remote_mods = list(CATALOG)
w.load_installed_mods()
pump(0.5)
check("single-file mods installed from the Forge", (SPT / ".staged/client/TestPlugin11.dll").is_file() and (SPT / ".staged/client/TestTool12.exe").is_file(), ([p.name for p in (SPT / ".staged/client").glob("*")], FETCHED[-4:], [(d["title"], d["text"][:160]) for d in DIALOGS[-3:]]))
m11 = load_mod_meta(SPT / ".staged/client/TestPlugin11.dll") or {}
check("a fresh single-file install records its Forge link and version", m11.get("link") == P11["link"] and m11.get("version") == "1.0.0", m11)
w.refresh_update_badges()
check("both show a 2.0.0 update", len(w.update_info) == 2, w.update_info)
w.update_all_mods()
pump(7)
w.load_installed_mods()
pump(0.5)
m11 = load_mod_meta(SPT / ".staged/client/TestPlugin11.dll") or {}
m12 = load_mod_meta(SPT / ".staged/client/TestTool12.exe") or {}
check("the .dll update is recorded even though the plugin still reports 1.0.0 inside", m11.get("version") == "2.0.0", m11)
check("the .exe update is recorded though it has no version inside", m12.get("version") == "2.0.0", m12)
check("the .exe file itself was replaced", b"2.0.0" in (SPT / ".staged/client/TestTool12.exe").read_bytes(), (SPT / ".staged/client/TestTool12.exe").read_bytes()[:30])
w.refresh_update_badges()
check("no update badges are left", not w.update_info, w.update_info)
check("and the chip is back to plain Updates", w.chip_updates.text().strip() in ("Updates", "Updates 0"), w.chip_updates.text())

# one item failing must not take the rest of the queue down with it (Update All used to stop at the first failure)
reset_sandbox()
paths.ensure_dirs()
DIALOGS.clear()
BREAK.update({"/9011/": "raise", "/9012/": "corrupt"})
w.remote_mods = list(CATALOG)
w.start_dependency_queue_download([PLUGINS[10], PLUGINS[9], PLUGINS[11]], None)  # 11 fails to download FIRST, then 10 is fine, 12 is corrupt
summary = wait_for(lambda: any("did not install" in d["title"] for d in DIALOGS), 30)
pump(0.5)
check("the queue finished and reported its failures in one summary", summary, [d["title"] for d in DIALOGS])
txt = next((d["text"] for d in DIALOGS if "did not install" in d["title"]), "")
check("the healthy mod still installed", (SPT / ".staged/client/TestPlugin10").is_dir(), [p.name for p in (SPT / ".staged/client").glob("*")])
check("the summary says 1 of 3 and names both failures", "1 of 3 installed" in txt and "Test Plugin 11" in txt and "Test Plugin 12" in txt, txt)
check("no per-item error dialog interrupted the queue", not any("Error" in d["title"] for d in DIALOGS), [d["title"] for d in DIALOGS])
check("the Install button is usable again", w.btn_download_mod.isEnabled() and w.btn_download_mod.text() == "Install", w.btn_download_mod.text())
BREAK.clear()
DIALOGS.clear()
w.start_dependency_queue_download([PLUGINS[10]], None)
pump(5)
check("a new queue works after a failed one", (SPT / ".staged/client/TestPlugin11.dll").is_file() and not any("did not install" in d["title"] for d in DIALOGS), [p.name for p in (SPT / ".staged/client").glob("*")])

# the popup's Install button, for real
reset_sandbox()
w.dep_issues = {"Test Plugin 01": {"missing": [{"title": SERVER_DEP["title"], "link": SERVER_DEP["link"]}], "disabled": [], "ignored": []}}
w.load_installed_mods()
FETCHED.clear()
w.show_dependency_popup("Test Plugin 01")
for b in w.dep_popup.findChildren(QPushButton):
    if b.property("dep_action") == "fix":
        b.click()
        break
pump(5)
check("the popup's Install downloaded that dependency", any("/3001/" in u for u in FETCHED), FETCHED)
w.load_installed_mods()
check("it is installed on disk (server mod staged and linked)", any((SPT / "SPT_Runtime/user/mods").glob("*Fika*")), list((SPT / "SPT_Runtime/user/mods").glob("*")))
check("and listed in the Installed table", any("Fika" in m["name"] for m in w.all_installed_mods), [m["name"] for m in w.all_installed_mods])
check("the pill is gone because the entry was resolved", "Test Plugin 01" not in w.dep_issues, w.dep_issues)

# delete: files and link really go, and declining changes nothing
fk = next(m for m in w.all_installed_mods if "Fika" in m["name"])
ANSWER["question"] = QMessageBox.No
w.delete_mod(fk)
check("declining the delete keeps the mod", any("Fika" in m["name"] for m in (w.load_installed_mods() or w.all_installed_mods)), "")
ANSWER["question"] = QMessageBox.Yes
w.delete_mod(next(m for m in w.all_installed_mods if "Fika" in m["name"]))
pump(0.5)
check("deleting removes the staged files", not list((SPT / ".staged").rglob("FikaServer.dll")), list((SPT / ".staged").rglob("*")))
check("deleting removes the link from the game folder", not any((SPT / "SPT_Runtime/user/mods").glob("*Fika*")), list((SPT / "SPT_Runtime/user/mods").glob("*")))
check("and it leaves the Installed table", not any("Fika" in m["name"] for m in w.all_installed_mods), [m["name"] for m in w.all_installed_mods])
ANSWER["question"] = None

# ================================================================================================
section("19. SPT version guard: detection, Settings refresh, updates, Browse install, queue")
from spt_stash.system.hardware import detect_installed_spt_version  # noqa: E402
from spt_stash.ui.tabs import browse as browse_tab  # noqa: E402

reset_sandbox()
paths.ensure_dirs()
core_dll = SPT / "SPT_Runtime/SPTarkov.Server.Core.dll"
core_dll.write_bytes(b"\x0010.0.14.42308\x00" + b"4.1.6\x004.1.6-RELEASE+731d7a2.20260918\x00")
check("detection reads the build string, not the other version-like text", detect_installed_spt_version(SPT) == "SPT 4.1.6", detect_installed_spt_version(SPT))


class _SettingsOk:  # Settings saved with the same folder; only what is in the game folder changed
    def __init__(self, *a, **k):
        pass

    def exec(self):
        return QDialog.Accepted


mw.SettingsDialog = _SettingsOk
probe = SPT / ".staged/client/ProbeMod"
probe.mkdir(parents=True, exist_ok=True)
(probe / "ProbeMod.dll").write_bytes(plugin_dll("com.probe.mod", "Probe Mod", "1.0.0"))
(SPT / "BepInEx/plugins/ProbeMod").symlink_to(probe) if not (SPT / "BepInEx/plugins/ProbeMod").is_symlink() else None
w.load_installed_mods()  # so there is something for the version change to refresh
_refreshes, _orig_refresh = [], w.refresh_update_badges
w.refresh_update_badges = lambda *a, **k: (_refreshes.append(1), _orig_refresh(*a, **k))[1]
w.open_settings_dialog()
pump(0.5)
w.refresh_update_badges = _orig_refresh
check("Settings applied: the installed tab is not refreshed twice (the reload does it)", w.all_installed_mods and not _refreshes, (len(w.all_installed_mods), _refreshes))
check("Settings applied: the installed version and the Browse label follow the game folder", w.installed_spt_ver == "SPT 4.1.6" and w.combo_version.itemText(0) == "My SPT (4.1.6)", (w.installed_spt_ver, w.combo_version.itemText(0)))
core_dll.write_bytes(b"5.0.0-RELEASE+abcdef1.2027\x00")
w.open_settings_dialog()
pump(0.5)
check("after the user moves to a v5 install it reads 5.0.0 everywhere", w.installed_spt_ver == "SPT 5.0.0" and w.combo_version.itemText(0) == "My SPT (5.0.0)", (w.installed_spt_ver, w.combo_version.itemText(0)))
core_dll.write_bytes(b"nothing useful 10.0.14.42308\x00")
w.open_settings_dialog()
pump(0.5)
check("an unreadable version is unknown (None), not a made-up default", w.installed_spt_ver is None and w.combo_version.itemText(0) == "Your SPT version is unknown", (w.installed_spt_ver, w.combo_version.itemText(0)))
core_dll.write_bytes(b"4.1.6-RELEASE+731d7a2.20260918\x00")
w.open_settings_dialog()
pump(0.5)
check("back on 4.1.6", w.installed_spt_ver == "SPT 4.1.6", w.installed_spt_ver)

# updates: a release for another SPT is not offered, and Update All does not download it
V5U = dict(entry(7101, "five-update", "Five Update Mod", "2.0.0", "SPT 5.0.0"))
FITU = dict(entry(7102, "fits-update", "Fits Update Mod", "2.0.0", "SPT 4.1.6"))
for e_ in (V5U, FITU):
    d_ = SPT / ".staged/client" / e_["title"].replace(" ", "")
    d_.mkdir(parents=True)
    (d_ / f"{d_.name}.dll").write_bytes(plugin_dll("com.test." + d_.name.lower(), e_["title"], "1.0.0"))
    from spt_stash.staging.metadata import save_mod_meta  # noqa: E402

    save_mod_meta(d_, {"title": e_["title"], "version": "1.0.0", "link": e_["link"], "track_updates": True})
    (SPT / "BepInEx/plugins" / d_.name).symlink_to(d_)
w.remote_mods = [V5U, FITU] + list(CATALOG)
json.dump([V5U, FITU] + CATALOG, open(HOME / ".cache/spt-mod-manager/catalog.json", "w"))
w.load_installed_mods()
pump(0.5)
w.refresh_update_badges()
check("the 4.1.6 release is offered, the 5.0.0 one is not", list(w.update_info) == ["Fits Update Mod"], list(w.update_info))
check("the skipped mod is counted separately", w.update_summary["needs_other_spt"] == ["Five Update Mod"], w.update_summary)
DIALOGS.clear()
n_toast = []
w.toast.info = lambda m, *a, **k: n_toast.append(m)
w.check_installed_mod_updates()
check("Check Updates names the skipped mod and says it can be installed by hand", n_toast and "Five Update Mod" in n_toast[-1] and "not listed for your SPT" in n_toast[-1] and "Browse" in n_toast[-1], n_toast)
check("the Updates chip tooltip names it too", "Five Update Mod" in w.chip_updates.toolTip() and "Browse" in w.chip_updates.toolTip(), w.chip_updates.toolTip())
w.set_installed_spt_ver("SPT 4.1.3")  # an older 4.1 install is still offered a release badged 4.1.6
w.refresh_update_badges()
check("a 4.1.3 install is still offered the release badged 4.1.6", list(w.update_info) == ["Fits Update Mod"], list(w.update_info))
w.set_installed_spt_ver("SPT 4.1.6")
w.refresh_update_badges()
w.set_installed_spt_ver("SPT 5.0.0")  # no refresh call: setting the version alone must bring the chip and badges in line
check("setting the version refreshes the update badges and chip at once", list(w.update_info) == ["Five Update Mod"] and w.chip_updates.text().strip() == "Updates 1", (list(w.update_info), w.chip_updates.text()))
w.set_installed_spt_ver("SPT 4.1.6")
check("and back again", list(w.update_info) == ["Fits Update Mod"], list(w.update_info))
check("the Updates chip counts only the offered one", w.chip_updates.text().strip() == "Updates 1", w.chip_updates.text())
FETCHED.clear()
w.update_all_mods()
pump(6)
check("Update All downloaded the fitting one and never touched the 5.0.0 one", any("/7102/" in u for u in FETCHED), FETCHED)
check("Update All did not request the 5.0.0 release", not any("/7101/" in u for u in FETCHED), FETCHED)

# Browse: a manual install whose target does not fit asks first (default No), and can be overridden
class _StageNo:
    def __init__(self, *a, **k):
        pass

    def exec(self):
        return QDialog.Rejected


browse_tab.StageInstallDialog = _StageNo
browse_tab.fetch_mod_dependencies_sync = lambda m: []
go(2)
w.current_selected_remote_mod = dict(V5ONLY)
FETCHED.clear()
DIALOGS.clear()
ANSWER["question"] = QMessageBox.No
w.start_mod_download()
pump(1)
ask = next((d for d in DIALOGS if "SPT" in d["title"]), None)
check("it asked, naming the mod and both versions", ask and "Five Only Mod" in ask["text"] and "SPT 5.0.0" in ask["text"] and "SPT 4.1.6" in ask["text"] and "Install anyway?" in ask["text"] and "will not be checked against your SPT version either" in ask["text"], ask)
check("answering No downloads nothing", not FETCHED, FETCHED)
DIALOGS.clear()
ANSWER["question"] = QMessageBox.Yes
w.start_mod_download()
wait_for(lambda: any("/7001/" in u for u in FETCHED), 20)
pump(1)
check("answering Yes goes ahead and downloads it", any("/7001/" in u for u in FETCHED), FETCHED)
DIALOGS.clear()
FETCHED.clear()
w.current_selected_remote_mod = dict(FITS)
w.start_mod_download()
wait_for(lambda: any("/7002/" in u for u in FETCHED), 20)
pump(1)
check("a fitting mod installs without that question", any("/7002/" in u for u in FETCHED) and not any("Different SPT" in d["title"] for d in DIALOGS), (FETCHED, [d["title"] for d in DIALOGS]))

# consent: a mod that fits but needs a dependency not listed for this SPT asks a second question (No stops, Yes goes on)
w.remote_mods = [V5U] + list(CATALOG)
dep_v5 = {"title": V5ONLY["title"], "link": V5ONLY["link"], "status": "MISSING", "installed": False}


def asked(text):
    return [d for d in DIALOGS if text in d["text"]]


w.current_selected_remote_mod = dict(FITS, dependencies=[dict(dep_v5)])
FETCHED.clear()
DIALOGS.clear()
ANSWER["seq"] = [QMessageBox.Yes, QMessageBox.No]  # install the dependencies, then: install the 5.0.0 one anyway? No
w.start_mod_download()
pump(1)
q = asked("Install it anyway?")
check("the dependency not listed for this SPT gets its own question", len(q) == 1 and "Five Only Mod" in q[0]["text"] and "is listed for SPT 5.0.0, you have SPT 4.1.6" in q[0]["text"], [d["text"] for d in DIALOGS])
check("answering No installs nothing and says so", not FETCHED and asked("Nothing was installed") and w.btn_download_mod.isEnabled(), (FETCHED, [d["text"] for d in DIALOGS]))
FETCHED.clear()
DIALOGS.clear()
w.current_selected_remote_mod = dict(FITS, dependencies=[dict(dep_v5)])
ANSWER["seq"] = [QMessageBox.Yes, QMessageBox.Yes]
w.start_mod_download()
wait_for(lambda: any("/7002/" in u for u in FETCHED), 30)
check("answering Yes installs the dependency and then the mod", any("/7001/" in u for u in FETCHED) and any("/7002/" in u for u in FETCHED), FETCHED)
pump(2)
reset_sandbox()  # the dependency above really installed; start clean
paths.ensure_dirs()
from spt_stash.catalog import dependencies as _deps  # noqa: E402

_deps._index_cache = (0.0, {})  # the "installed by Forge id" index is cached for a few seconds: forget what was just wiped
w.load_installed_mods()
FETCHED.clear()
DIALOGS.clear()
dep_v5b = {"title": V5U["title"], "link": V5U["link"], "status": "MISSING", "installed": False}
w.current_selected_remote_mod = dict(V5ONLY, dependencies=[dep_v5b])
ANSWER["seq"] = [QMessageBox.Yes, QMessageBox.Yes]  # install the 5.0.0 mod anyway; install its dependencies
w.start_mod_download()
wait_for(lambda: any("/7001/" in u for u in FETCHED), 30)
q1 = next((d for d in DIALOGS if "Install anyway?" in d["text"]), None)
check("the Install anyway question says dependencies are not version-checked either, and names them", q1 and "will not be checked against your SPT version either" in q1["text"] and "Five Update Mod" in q1["text"], q1)
check("consent to a mod not listed for this SPT carries to its dependencies (no second question, no stop)", any("/7101/" in u for u in FETCHED) and any("/7001/" in u for u in FETCHED) and not asked("Install it anyway?") and not any("Not Installed" in d["title"] or "Dependency Not" in d["title"] for d in DIALOGS), (FETCHED, [d["text"][:80] for d in DIALOGS]))
pump(2)
ANSWER["seq"] = []
ANSWER["question"] = None

# the automatic queue: the incompatible one is not downloaded, goes to the summary, the rest installs
reset_sandbox()
paths.ensure_dirs()
core_dll.write_bytes(b"4.1.6-RELEASE+731d7a2.20260918\x00")
w.set_installed_spt_ver("SPT 4.1.6")
w.remote_mods = list(CATALOG)
w.load_installed_mods()
FETCHED.clear()
DIALOGS.clear()
w.start_dependency_queue_download([V5ONLY, FITS], None)
summary = wait_for(lambda: any("did not install" in d["title"] for d in DIALOGS), 30)
pump(0.5)
txt = next((d["text"] for d in DIALOGS if "did not install" in d["title"]), "")
check("the queue ended with a summary", summary, [d["title"] for d in DIALOGS])
check("the summary names the skipped mod and why", "Five Only Mod" in txt and "listed for SPT 5.0.0" in txt and "SPT 4.1.6" in txt and "1 of 2 installed" in txt, txt)
check("the incompatible one was never downloaded", not any("/7001/" in u for u in FETCHED), FETCHED)
check("the compatible one installed", (SPT / ".staged/client/FitsFine.dll").is_file(), [p.name for p in (SPT / ".staged/client").glob("*")])
# unknown installed version lets everything through
w.set_installed_spt_ver(None)
FETCHED.clear()
DIALOGS.clear()
w.start_dependency_queue_download([V5ONLY], None)
wait_for(lambda: any("/7001/" in u for u in FETCHED), 20)
check("with an unknown installed version nothing is blocked", any("/7001/" in u for u in FETCHED) and not any("did not install" in d["title"] and "needs" in d["text"] for d in DIALOGS), (FETCHED, DIALOGS[-2:]))
pump(3)
w.set_installed_spt_ver("SPT 4.1.6")

# Browse empty state: only when the version filter is the reason nothing is listed
go(2)
w.remote_mods = list(CATALOG)
pick_spt("")
w.set_installed_spt_ver("SPT 9.0.0")
empty = plain(w.web_detail.toPlainText())
check("an empty list because of the version filter says so", w.list_remote.count() == 0 and 'No mods are listed for SPT 9.0.0 yet. Pick another SPT version' in empty, (w.list_remote.count(), empty))
w.browse_search.setText("zzz-no-such-mod")
check("an empty list because of a search does not blame the version", "No mods are listed" not in plain(w.web_detail.toPlainText()), plain(w.web_detail.toPlainText()))
w.browse_search.setText("")
pick_spt("all")
check("nor does an unfiltered list", "No mods are listed" not in plain(w.web_detail.toPlainText()) and w.list_remote.count() > 0, plain(w.web_detail.toPlainText()))
pick_spt("")
w.set_installed_spt_ver("SPT 4.1.6")

# the same title on two catalog entries: no link match means unknown, not blocked; an exact link always decides
DUP_A, DUP_B = entry(7201, "dup-a", "Twin Mod", "1.0.0", "SPT 5.0.0"), entry(7202, "dup-b", "Twin Mod", "1.0.0", "SPT 4.1.6")
w.remote_mods = [DUP_A, DUP_B]
check("two catalog mods with one title and no link: not blocked", browse_tab._spt_mismatch(w, {"title": "Twin Mod"}) is None)
check("an exact link match decides, even among same-title mods", browse_tab._spt_mismatch(w, {"title": "Twin Mod", "link": DUP_A["link"]}) == "SPT 5.0.0" and browse_tab._spt_mismatch(w, {"title": "Twin Mod", "link": DUP_B["link"]}) is None)
w.remote_mods = [DUP_A]
other_mod = {"title": "Twin Mod", "link": "https://sp-mod.com/mod/9999/another-twin", "spt_version": "SPT 4.1.6"}
check("an item with its own link is never matched by title to a different mod", browse_tab._spt_mismatch(w, other_mod) is None, browse_tab._spt_mismatch(w, other_mod))
w.remote_mods = list(CATALOG)

# Presets apply: it says how many will download and how many are skipped as not listed for this SPT
import spt_stash.ui.tabs.presets as presets_tab2  # noqa: E402

presets_tab2.find_best_catalog_match_global = lambda t: next((m for m in CATALOG if m["title"] == t), None)
reset_sandbox()
paths.ensure_dirs()
w.load_installed_mods()
ANSWER["question"] = QMessageBox.Yes
FETCHED.clear()
DIALOGS.clear()
w.current_selected_preset = {"name": "Mixed", "mods": [{"name": "Five Only Mod", "title": "Five Only Mod", "type": "Mod"}, {"name": "Fits Fine Mod", "title": "Fits Fine Mod", "type": "Mod"}]}
w.apply_selected_preset()
pump(1)
info = next((d for d in DIALOGS if d["title"] == "Downloading Missing Mods"), None)
check("preset apply counts only what will download and says how many are skipped", info and "download of 1 missing mod(s)" in info["text"] and "1 more are not listed for your SPT version" in info["text"], [d["text"][:100] for d in DIALOGS])
wait_for(lambda: any("/7002/" in u for u in FETCHED), 30)
check("the fitting one downloads, the other never does", any("/7002/" in u for u in FETCHED) and not any("/7001/" in u for u in FETCHED), FETCHED)
pump(4)
FETCHED.clear()
DIALOGS.clear()
w.current_selected_preset = {"name": "Only5", "mods": [{"name": "Five Only Mod", "title": "Five Only Mod", "type": "Mod"}]}
_orig_success, applied_toast = w.toast.success, []
w.toast.success = lambda m, *a, **k: applied_toast.append(m)
w.apply_selected_preset()
pump(1)
w.toast.success = _orig_success
check("when none fit the preset is still applied with what is installed (not stuck asking again)", any("Applied preset 'Only5'" in t for t in applied_toast), applied_toast)
check("when none fit it does not claim any download", not any("Initiated" in d["text"] for d in DIALOGS) and any("None of the missing mods are listed for your SPT version" in d["text"] for d in DIALOGS) and not FETCHED, ([d["text"][:100] for d in DIALOGS], FETCHED))
ANSWER["question"] = None

# ================================================================================================
section("20. The Forge's exact answer (fake API): Browse filter, update target, installs, failures, no request loops")
from PySide6.QtGui import QCloseEvent  # noqa: E402

from spt_stash.catalog import forgecompat as FC  # noqa: E402
from spt_stash.staging.metadata import save_mod_meta as save_meta  # noqa: E402
from spt_stash.version import version_key  # noqa: E402

FORGE = {"ids": {}, "rel": {}, "mode": "ok", "hold": False}  # ids: {"4.1.6": [mod ids]}, rel: {(mod id, "4.1.6"): [versions]}
REQS = []


class FakeApi:
    def __init__(self, body):
        self._b = body if isinstance(body, bytes) else json.dumps(body).encode()

    def read(self):
        return self._b


def fake_updates(url):
    """The Forge's answer about all installed mods at once, from the same FORGE["rel"] as the one per mod."""
    import urllib.parse

    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    data = {"spt_version": q["spt_version"], "updates": [], "blocked_updates": [], "up_to_date": [], "incompatible_with_spt": []}
    for i, v in (p.split(":") for p in q["mods"].split(",")):
        i = int(i)
        if i in FORGE.get("left_out", ()):
            continue
        cur = {"id": 1, "mod_id": i, "guid": f"g{i}", "name": f"m{i}", "version": v}
        best = max(FORGE["rel"].get((i, q["spt_version"]), []), key=version_key, default=None)
        if best is None:
            data["incompatible_with_spt"].append({**cur, "reason": "no_version_for_spt", "latest_compatible_version": None})
        elif version_key(best) <= version_key(v):
            data["up_to_date"].append({**cur, "spt_versions": [q["spt_version"]]})
        elif i in FORGE.get("blocked", {}):
            data["blocked_updates"].append({"current_version": cur, "latest_version": {"id": 2, "version": best, "spt_versions": []}, "block_reason": "dependency_constraint_violation",
                                            "blocking_mods": [FORGE["blocked"][i]]})
        else:
            data["updates"].append({"current_version": cur, "recommended_version": {"id": 2, "version": best, "link": f"https://sp-mod.com/mod/download/{i}/slug/{best}"}, "update_reason": "newer_version_available"})
    return data


def fake_forge(url, timeout=8, tries=1, on_wait=None, stop=None):
    REQS.append(url)
    time.sleep(FORGE.get("delay", 0))  # a slow socket: it does not look at `stop`
    while FORGE["hold"] and not (stop and stop()):  # a request that is still in flight
        time.sleep(0.05)
    if FORGE["hold"] and stop and stop():  # (a delayed request is a blocked socket: it never looks at `stop`)
        raise InterruptedError("stopped")
    if FORGE["mode"] == "down":
        raise OSError("Forge unreachable")
    if FORGE["mode"] == "garbage":
        return FakeApi(b"<html>maintenance</html>")
    if "/mods/updates?" in url:
        return FakeApi({"success": True, "data": fake_updates(url)})
    page = int(re.search(r"[?&]page=(\d+)", url).group(1))
    m = re.search(r"/api/v0/mods\?filter\[spt_version\]=([\d.]+)&per_page=100", url)
    if m:
        ids, per = FORGE["ids"].get(m.group(1), []), 2  # two mods a page, so paging is really exercised
        last = max(1, -(-len(ids) // per))
        return FakeApi({"success": True, "data": [{"id": i, "name": f"m{i}"} for i in ids[(page - 1) * per:page * per]], "meta": {"last_page": last}})
    m = re.search(r"/api/v0/mod/(\d+)/versions\?filter\[spt_version\]=([\d.]+)", url)
    vers = FORGE["rel"].get((int(m.group(1)), m.group(2)), [])
    rows_ = [{"id": 1, "version": v, "link": f"https://sp-mod.com/mod/download/{m.group(1)}/slug/{v}"} for v in vers]
    return FakeApi({"success": True, "data": rows_[(page - 1) * 3:page * 3], "meta": {"last_page": max(1, -(-len(rows_) // 3))}})


FC.urlopen_retry = fake_forge


def forge_fresh(mode="ok"):
    FC.clear_cache()
    for f_ in (HOME / ".cache/spt-mod-manager").glob("forge_compat_*.json"):
        f_.unlink()
    (HOME / ".cache/spt-mod-manager/catalog_scopes.json").unlink(missing_ok=True)
    FORGE["mode"], FORGE["hold"] = mode, False
    REQS.clear()


def idle():
    wait_for(lambda: not w.rss_thread.isRunning(), 20)  # when the list can't be loaded, a lookup follows
    pump(0.1)
    return wait_for(lambda: not getattr(w, "forge_threads", None), 20)


def n_version_reqs():
    return len([u for u in REQS if "/versions" in u])


def n_update_reqs():
    return len([u for u in REQS if "/mods/updates?" in u])


def stage_mod(e_, version, folder=None):
    folder = folder or FORGE_MODS[int(re.search(r"/mod/(\d+)/", e_["link"]).group(1))][0]
    d_ = SPT / ".staged/client" / folder
    d_.mkdir(parents=True, exist_ok=True)
    (d_ / f"{folder}.dll").write_bytes(plugin_dll(f"com.test.{folder.lower()}", e_["title"], version))
    save_meta(d_, {"title": e_["title"], "version": version, "link": e_["link"], "track_updates": True})
    if not (SPT / "BepInEx/plugins" / folder).is_symlink():
        (SPT / "BepInEx/plugins" / folder).symlink_to(d_)


FA = entry(7301, "forge-alpha", "Forge Alpha", "3.0.0")  # catalog latest 3.0.0; the Forge's newest for 4.1.6 is 2.0.0
FB = entry(7302, "forge-beta", "Forge Beta", "2.0.0")  # the Forge has no release for 4.1.6
FG = entry(7303, "forge-gamma", "Forge Gamma", "3.0.0")  # newest compatible release is the one installed
FD = entry(7304, "forge-delta", "Forge Delta", "2.0.0")  # an ordinary update
FORGE["rel"] = {(7301, "4.1.6"): ["1.5.0", "2.0.0", "1.0.0", "0.9.0"], (7302, "4.1.6"): [], (7303, "4.1.6"): ["2.0.0", "1.0.0"],
                (7304, "4.1.6"): ["1.0.0", "2.0.0"]}
UPD = [FA, FB, FG, FD]


def setup_updates(mode, extra=0):
    reset_sandbox()
    paths.ensure_dirs()
    core_dll.write_bytes(b"4.1.6-RELEASE+731d7a2.20260918\x00")
    forge_fresh(mode)
    w.remote_mods = UPD + list(CATALOG)
    json.dump(UPD + CATALOG, open(HOME / ".cache/spt-mod-manager/catalog.json", "w"))
    for e_, v in zip(UPD, ("1.0.0", "1.0.0", "2.0.0", "1.0.0")):
        stage_mod(e_, v)
    for i in range(extra):  # filler installed mods (up to date), so the table scrolls
        stage_mod(FILLER[i], "1.0.0", folder=f"Filler{i}")
    w.installed_spt_ver = "SPT 4.1.6"  # as detected; no version-change refresh, the load below does the work
    DIALOGS.clear()
    w.load_installed_mods()


# --- A: the Forge answers
FORGE["ids"] = {"4.1.6": [1, 2, 3]}
setup_updates("ok")
check("offline result is shown at once (before the Forge answers): all four are offered", set(w.update_info) == {"Forge Alpha", "Forge Beta", "Forge Gamma", "Forge Delta"}, list(w.update_info))
check("...with the catalog's latest as the target", w.update_info["Forge Alpha"]["latest"] == "3.0.0", w.update_info["Forge Alpha"])
check("the background lookup finishes", idle())
check("an older compatible release is the target (not the catalog latest) and its link is that release's", w.update_info.get("Forge Alpha", {}).get("latest") == "2.0.0" and w.update_info["Forge Alpha"]["download_url"] == "https://sp-mod.com/mod/download/7301/slug/2.0.0", w.update_info.get("Forge Alpha"))
check("a normal update targets the newest compatible release", w.update_info.get("Forge Delta", {}).get("latest") == "2.0.0" and w.update_info["Forge Delta"]["download_url"].endswith("/7304/slug/2.0.0"), w.update_info.get("Forge Delta"))
check("no compatible release: not offered, and named as not compatible", "Forge Beta" not in w.update_info and w.update_summary["no_compatible"] == ["Forge Beta"] and "not compatible with your SPT version: Forge Beta" in w.chip_updates.toolTip(), (list(w.update_info), w.update_summary.get("no_compatible"), w.chip_updates.toolTip()))
check("newest compatible release is not newer than the installed one: not offered, not blamed on SPT either", "Forge Gamma" not in w.update_info and "Forge Gamma" not in w.chip_updates.toolTip(), (list(w.update_info), w.chip_updates.toolTip()))
check("chip and Update All count what is really offered", w.chip_updates.text().strip() == "Updates 2" and w.btn_update_all.text() == "Update All (2)", (w.chip_updates.text(), w.btn_update_all.text()))
check("one request for all four, none per mod", (n_update_reqs(), n_version_reqs()) == (1, 0), REQS)
before, starts, _run_forge = len(REQS), [], w.run_forge
w.run_forge = lambda *a, **k: (starts.append(1), _run_forge(*a, **k))[1]
for _ in range(3):
    w.refresh_update_badges()
    w.filter_installed_mods("")
    pump(0.3)
w.__dict__.pop("run_forge")
check("repeated redraws and refreshes ask the Forge nothing more, and start no lookup", len(REQS) == before and not starts, (len(REQS) - before, starts))
check("and the refined result is still there after them", w.update_info["Forge Alpha"]["latest"] == "2.0.0", w.update_info.get("Forge Alpha"))
toasts = []
w.toast.info = lambda m, *a, **k: toasts.append(m)
w.check_installed_mod_updates()
check("Check Updates names the not-compatible mod", toasts and "not compatible with your SPT version: Forge Beta" in toasts[-1] and "2 update(s)" in toasts[-1], toasts)
# Skip this version skips the release that was offered (2.0.0), not the catalog's 3.0.0
alpha = mod_named("Forge Alpha")
installed_tab.skip_update_version(w, alpha)
pump(0.3)
check("Skip this version records the offered release and stops offering it", meta_of("client", "ForgeAlpha").get("skip_version") == "2.0.0" and "Forge Alpha" not in w.update_info, (meta_of("client", "ForgeAlpha").get("skip_version"), list(w.update_info)))
m_ = meta_of("client", "ForgeAlpha")
check("the skip also remembers the catalog's latest it was made against", m_.get("skip_latest") == "3.0.0", m_)
m_.pop("skip_version")
m_.pop("skip_latest")
save_meta(paths.STAGED_CLIENT / "ForgeAlpha", m_)
w.refresh_update_badges()
# the per-mod menu says which release, and installs that one
FETCHED.clear()
MENU_PICK[:] = ["Update to v2.0.0"]
installed_tab.show_update_menu(w, mod_named("Forge Alpha"), w.btn_update_all)
wait_for(lambda: any("/7301/" in u for u in FETCHED), 30)
check("the per-mod menu offers v2.0.0 and downloads that release", any(u.endswith("/7301/forge-alpha/2.0.0") or u.endswith("/7301/slug/2.0.0") for u in FETCHED) and not any("3.0.0" in u for u in FETCHED), FETCHED)
pump(4)
check("the update installed the compatible release (2.0.0) and its badge is gone", "Forge Alpha" not in w.update_info and meta_of("client", "ForgeAlpha").get("version") == "2.0.0", (list(w.update_info), meta_of("client", "ForgeAlpha").get("version")))
FETCHED.clear()
n0 = len(REQS)
w.update_all_mods()
wait_for(lambda: any("/7304/" in u for u in FETCHED), 30)
pump(3)
check("Update All downloads only the chosen release links (Delta 2.0.0), never Beta/Gamma, never a 3.0.0", any(u.endswith("/7304/slug/2.0.0") for u in FETCHED) and not any(("/7302/" in u or "/7303/" in u or "3.0.0" in u) for u in FETCHED), FETCHED)
check("a refined update needs no further Forge request to download", len(REQS) == n0, REQS[n0:])

# a mod the Forge leaves out of that answer is asked about by itself; an update that would break another mod is held back
FORGE["left_out"], FORGE["blocked"] = {7301}, {7304: {"mod_id": 7303, "mod_name": "Forge Gamma", "current_version": "2.0.0", "constraint": "^1.0.0", "incompatible_with": "2.0.0"}}
setup_updates("ok")
idle()
check("a mod left out of the answer gets its own lookup, only that one", n_update_reqs() == 1 and n_version_reqs() == 2 and all("/mod/7301/" in u for u in REQS if "/versions" in u) and w.update_info.get("Forge Alpha", {}).get("latest") == "2.0.0", REQS)
held_ = "Held back: Forge Delta 2.0.0 would break Forge Gamma."
check("an update that would break another mod is not offered, and the tooltip says which one", "Forge Delta" not in w.update_info and held_ in w.chip_updates.toolTip() and w.chip_updates.text().strip() == "Updates 1", (list(w.update_info), w.chip_updates.toolTip()))
toasts.clear()
w.check_installed_mod_updates()
check("...and so does Check Updates", toasts and held_ in toasts[-1], toasts)
n0 = len(REQS)
FORGE["blocked"] = {}
stage_mod(FG, "2.1.0")  # the mod in the way is another version now
w.load_installed_mods()
idle()
check("once the mod in the way changes the Forge is asked again, and the update is offered", len(REQS) == n0 + 1 and w.update_info.get("Forge Delta", {}).get("latest") == "2.0.0" and "Held back" not in w.chip_updates.toolTip(), (REQS[n0:], list(w.update_info)))
FORGE["left_out"] = set()

# --- B: the Forge is down / answers rubbish: today's behavior, quietly
for mode in ("down", "garbage"):
    FORGE["ids"] = {"4.1.6": [1, 2, 3]}
    setup_updates(mode)
    check(f"[{mode}] the lookup ends", idle())
    check(f"[{mode}] the offline updates stay as they were (all four, catalog targets)", set(w.update_info) == {"Forge Alpha", "Forge Beta", "Forge Gamma", "Forge Delta"} and w.update_info["Forge Alpha"]["latest"] == "3.0.0", list(w.update_info))
    check(f"[{mode}] nothing is claimed incompatible, no dialog", w.update_summary["no_compatible"] == [] and not DIALOGS, (w.update_summary["no_compatible"], DIALOGS))
FETCHED.clear()
installed_tab.update_mods(w, [mod_named("Forge Alpha")])
wait_for(lambda: any("/7301/" in u for u in FETCHED), 30)
check("with the Forge unavailable an update falls back to the catalog's release link", any(u.endswith("/7301/forge-alpha/3.0.0") for u in FETCHED), FETCHED)
pump(4)
forge_fresh("ok")
w.check_installed_mod_updates()  # a retry once the Forge is back
idle()
check("Check Updates asks again after a failure and then refines", w.update_info.get("Forge Delta", {}).get("latest") == "2.0.0" and "Forge Beta" not in w.update_info, list(w.update_info))

# --- C: Browse 'Filter for Installed'
BY = entry(7311, "browse-yes", "Browse Yes", "1.0.0")
BX = entry(7312, "browse-excluded", "Browse Excluded", "1.0.0")  # the badge allows it, the Forge says no
B5 = entry(7313, "browse-five", "Browse Five", "1.0.0", "SPT 5.0.0")  # the badge says no, the Forge says yes
BZ = entry(7314, "browse-zzz", "Browse Zzz", "1.0.0")
BROW = [BY, BX, B5, BZ]


def shown():
    return sorted(w.list_remote.item(i).data(Qt.UserRole)["title"] for i in range(w.list_remote.count()))


def browse_case(mode, ver="SPT 4.1.6"):
    forge_fresh(mode)
    go(2)
    w.remote_mods = BROW
    pick_spt("")
    w.installed_spt_ver = None
    w.set_installed_spt_ver(ver, refresh=False)


FORGE["ids"] = {"4.1.6": [7311, 7313, 7314], "4.1.3": [7312]}
browse_case("ok")
check("before the Forge answers the badge rule filters", shown() == ["Browse Excluded", "Browse Yes", "Browse Zzz"], shown())
wait_for(lambda: getattr(w, "forge_ids", None) is not None, 20)
idle()
check("the Forge's set decides: the excluded mod is hidden, the one the badge rejects is shown", shown() == ["Browse Five", "Browse Yes", "Browse Zzz"], shown())
check("the 3-id set came in over 2 pages, one fetch", len([u for u in REQS if "per_page=100" in u]) == 2, REQS)
pick_spt("all")
check("unticked: everything", len(shown()) == 4, shown())
pick_spt("")
n0 = len(REQS)
for _ in range(3):
    w.filter_remote_mods()
check("re-filtering never asks the Forge again", len(REQS) == n0 and shown() == ["Browse Five", "Browse Yes", "Browse Zzz"], (REQS[n0:], shown()))
w.set_installed_spt_ver("SPT 4.1.3", refresh=False)
check("changing the installed version drops the old set at once", w.forge_ids is None and shown() == ["Browse Excluded", "Browse Yes", "Browse Zzz"], shown())
wait_for(lambda: getattr(w, "forge_ids", None) is not None, 20)
idle()
check("and the new version's set takes over", shown() == ["Browse Excluded"] and any("filter[spt_version]=4.1.3" in u for u in REQS), shown())
idle()
browse_tab._got_forge_ids(w, "SPT 4.1.6", {7311})  # an answer for a version that is no longer the installed one
check("a late answer for an older version is ignored", w.forge_ids == {7312}, w.forge_ids)
for mode in ("down", "garbage"):
    DIALOGS.clear()
    browse_case(mode)
    idle()
    check(f"[{mode}] Browse falls back to the badge rule, not an empty list, no dialog", w.forge_ids is None and shown() == ["Browse Excluded", "Browse Yes", "Browse Zzz"] and not DIALOGS, (shown(), DIALOGS))
w.set_installed_spt_ver(None, refresh=False)
n0 = len(REQS)
idle()
check("unknown installed version: no mods are asked for, nothing filtered", not [u for u in REQS[n0:] if "/mods?" in u] and len(shown()) == 4, (REQS[n0:], shown()))

# --- D: installs take the newest compatible release
FI = entry(7321, "forge-install", "Forge Install", "3.0.0")
FN = entry(7322, "forge-none", "Forge None", "3.0.0")
FORGE["rel"].update({(7321, "4.1.6"): ["1.0.0", "2.0.0"], (7322, "4.1.6"): []})
reset_sandbox()
paths.ensure_dirs()
forge_fresh("ok")
w.remote_mods = [FI, FN] + list(CATALOG)
w.set_installed_spt_ver("SPT 4.1.6", refresh=False)
idle()
w.load_installed_mods()
go(2)
ANSWER["question"], ANSWER["seq"] = QMessageBox.Yes, []
w.current_selected_remote_mod = dict(FI)
FETCHED.clear()
DIALOGS.clear()
w.start_mod_download()
check("while it asks, the Install button is parked, not clickable twice", not w.btn_download_mod.isEnabled(), w.btn_download_mod.text())
wait_for(lambda: any("/7321/" in u for u in FETCHED), 30)
pump(1)
check("Browse install downloads the newest compatible release (2.0.0), not the catalog's 3.0.0", [u for u in FETCHED if "/7321/" in u] == ["https://sp-mod.com/mod/download/7321/slug/2.0.0"], FETCHED)
check("and without any SPT question", not any("Different SPT" in d["title"] for d in DIALOGS) and w.btn_download_mod.text() == "Install" and w.btn_download_mod.isEnabled(), ([d["title"] for d in DIALOGS], w.btn_download_mod.text()))
FETCHED.clear()
DIALOGS.clear()
w.current_selected_remote_mod = dict(FN)
ANSWER["question"] = QMessageBox.No
w.start_mod_download()
idle()
pump(0.5)
ask = next((d for d in DIALOGS if "Different SPT" in d["title"]), None)
check("no compatible release: it asks 'Install anyway?' in honest words (default No)", ask and "Forge None" in ask["text"] and "no release the Forge lists as compatible with SPT 4.1.6" in ask["text"] and "Install anyway?" in ask["text"], ask)
check("No downloads nothing and gives the button back", not FETCHED and w.btn_download_mod.isEnabled() and w.btn_download_mod.text() == "Install", (FETCHED, w.btn_download_mod.text()))
ANSWER["question"] = QMessageBox.Yes
w.start_mod_download()
wait_for(lambda: any("/7322/" in u for u in FETCHED), 30)
check("Yes installs the latest release, as before", [u for u in FETCHED if "/7322/" in u] == ["https://sp-mod.com/mod/download/7322/forge-none/3.0.0"], FETCHED)
pump(1)
# the shared queue (dependencies, presets, updates)
FETCHED.clear()
DIALOGS.clear()
w.start_dependency_queue_download([FN, FI], None)
summary = wait_for(lambda: any("did not install" in d["title"] for d in DIALOGS), 40)
txt = next((d["text"] for d in DIALOGS if "did not install" in d["title"]), "")
check("queue: compatible release downloaded, the one with none is skipped and reported", summary and any(u.endswith("/7321/slug/2.0.0") for u in FETCHED) and not any("/7322/" in u for u in FETCHED) and "Forge None: no release compatible with SPT 4.1.6" in txt, (FETCHED, txt))
pump(2)
# Forge down: the catalog's link, as before
forge_fresh("down")
reset_sandbox()
paths.ensure_dirs()
w.load_installed_mods()
FETCHED.clear()
DIALOGS.clear()
w.current_selected_remote_mod = dict(FI)
w.start_mod_download()
wait_for(lambda: any("/7321/" in u for u in FETCHED), 30)
check("Forge down: manual install uses the catalog's link, silently", [u for u in FETCHED if "/7321/" in u] == ["https://sp-mod.com/mod/download/7321/forge-install/3.0.0"] and not DIALOGS, (FETCHED, [d["title"] for d in DIALOGS]))
pump(1)
FETCHED.clear()
w.start_dependency_queue_download([FI], None)
wait_for(lambda: any("/7321/" in u for u in FETCHED), 30)
check("Forge down: the queue uses the catalog's link too", any(u.endswith("/7321/forge-install/3.0.0") for u in FETCHED), FETCHED)
pump(3)
ANSWER["question"], ANSWER["seq"] = None, []
w.set_installed_spt_ver("SPT 4.1.6", refresh=False)
idle()
w.remote_mods = list(CATALOG)

# ================================================================================================
section("20c. Review fixes: stale badge, dependency without a release, late lookups, expiry, skips, scroll")
FN2 = entry(7323, "forge-none-two", "Forge None Two", "3.0.0")
FS = entry(7324, "forge-stale", "Forge Stale", "3.0.0", "SPT 4.1.3")  # the badge is below the install; the Forge has a 2.0.0 for 4.1.6
FD5 = entry(7325, "forge-dep-five", "Forge Dep Five", "3.0.0", "SPT 5.0.0")  # badge for another SPT, and the Forge has nothing either
FORGE["rel"].update({(7323, "4.1.6"): [], (7324, "4.1.6"): ["2.0.0"], (7325, "4.1.6"): []})


def install_ctx():
    _deps._index_cache = (0.0, {})  # the "installed by Forge id" index lives a couple of seconds: forget what was just wiped
    reset_sandbox()
    paths.ensure_dirs()
    forge_fresh("ok")
    w.remote_mods = [FI, FN, FN2, FS, FD5] + list(CATALOG)
    w.installed_spt_ver = "SPT 4.1.6"
    w.load_installed_mods()
    go(2)
    DIALOGS.clear()
    FETCHED.clear()
    ANSWER["question"], ANSWER["seq"] = QMessageBox.Yes, []


class _StageYes:
    def __init__(self, *a, **k):
        pass

    def exec(self):
        return QDialog.Accepted


install_ctx()
browse_tab.StageInstallDialog = _StageYes  # really install this one
w.current_selected_remote_mod = dict(FS)
w.start_mod_download()
wait_for(lambda: (SPT / ".staged/client/ForgeStale").is_dir() and load_mod_meta(SPT / ".staged/client/ForgeStale"), 40)
pump(1)
browse_tab.StageInstallDialog = _StageNo
check("badge 4.1.3 but the Forge has a release for 4.1.6: no 'Install anyway?', the compatible release is downloaded", [u for u in FETCHED if "/7324/" in u] == ["https://sp-mod.com/mod/download/7324/slug/2.0.0"] and not any("Different SPT" in d["title"] for d in DIALOGS), (FETCHED, [d["title"] for d in DIALOGS]))
check("and the installed version recorded is that release's (2.0.0, not the catalog's 3.0.0)", meta_of("client", "ForgeStale").get("version") == "2.0.0", meta_of("client", "ForgeStale"))

dep_none = {"title": FN["title"], "link": FN["link"], "status": "MISSING", "installed": False}
install_ctx()
w.current_selected_remote_mod = dict(FI, dependencies=[dict(dep_none)])
ANSWER["seq"] = [QMessageBox.Yes, QMessageBox.No]  # install the dependencies; install the one with no compatible release anyway? No
w.start_mod_download()
wait_for(lambda: asked("Install it anyway?"), 30)
pump(2)
q = asked("Install it anyway?")
check("a manual install's dependency with no compatible release asks first, in honest words", len(q) == 1 and "Forge None" in q[0]["text"] and "no release the Forge lists as compatible with SPT 4.1.6" in q[0]["text"], [d["text"][:90] for d in DIALOGS])
check("No downloads nothing, empties the queue and gives the button back", not any(("/7322/" in u or "/7321/" in u) for u in FETCHED) and not w.dep_queue and not w.target_mod_after_deps and w.btn_download_mod.isEnabled() and w.btn_download_mod.text() == "Install" and asked("Nothing more was installed"), (FETCHED, w.btn_download_mod.text(), [d["text"][:60] for d in DIALOGS]))
install_ctx()
w.current_selected_remote_mod = dict(FI, dependencies=[dict(dep_none)])
ANSWER["seq"] = [QMessageBox.Yes, QMessageBox.Yes]
w.start_mod_download()
wait_for(lambda: any("/7321/" in u for u in FETCHED), 40)
check("Yes installs that dependency's latest release and then the mod's compatible one", any(u.endswith("/7322/forge-none/3.0.0") for u in FETCHED) and any(u.endswith("/7321/slug/2.0.0") for u in FETCHED), FETCHED)
pump(2)
install_ctx()
w.current_selected_remote_mod = dict(FN, dependencies=[{"title": FN2["title"], "link": FN2["link"], "status": "MISSING", "installed": False}])
ANSWER["seq"] = [QMessageBox.Yes, QMessageBox.Yes]  # install anyway (the mod itself has none); install its dependencies
w.start_mod_download()
wait_for(lambda: any("/7322/" in u for u in FETCHED), 40)
check("having agreed to 'Install anyway?' for the mod, its dependencies are not asked again", not asked("Install it anyway?") and any("/7323/" in u for u in FETCHED) and any("/7322/" in u for u in FETCHED), (FETCHED, [d["text"][:80] for d in DIALOGS]))
pump(2)

# a lookup that finishes after the user selected another mod does nothing
install_ctx()
FORGE["hold"] = True
w.current_selected_remote_mod = dict(FI)
w.start_mod_download()
wait_for(lambda: REQS, 10)
w.current_selected_remote_mod = dict(FN)
w.btn_download_mod.setText("Marker")
FORGE["hold"] = False
idle()
pump(0.5)
check("a late answer for a mod the user left: no prompt, no download, button label untouched", not FETCHED and not DIALOGS and w.btn_download_mod.text() == "Marker", (FETCHED, [d["title"] for d in DIALOGS], w.btn_download_mod.text()))
w.btn_download_mod.setText("Install")
w.btn_download_mod.setEnabled(True)


def pick(title):
    """Select a mod in the Browse list like a click does (the list is rebuilt from w.remote_mods first)."""
    w.filter_remote_mods()
    item = next(w.list_remote.item(i) for i in range(w.list_remote.count()) if w.list_remote.item(i).data(Qt.UserRole)["title"] == title)
    item.setSelected(True)
    pump(0.2)
    return item


# a rebuilt list (clearing the selection) cancels a pending Install click
install_ctx()
pick("Forge Install")
FORGE["hold"] = True
w.start_mod_download()
wait_for(lambda: REQS, 10)
w.browse_search.setText("no such mod")  # the mod is no longer listed
FORGE["hold"] = False
idle()
pump(0.5)
w.browse_search.setText("")
check("a list rebuilt without the mod while asking: no prompt, no download, the button stays off", not FETCHED and not DIALOGS and not w.btn_download_mod.isEnabled(), (FETCHED, [d["title"] for d in DIALOGS], w.btn_download_mod.isEnabled()))
install_ctx()
pick("Forge Install")
FORGE["hold"] = True
w.start_mod_download()
wait_for(lambda: REQS, 10)
w.remote_mods = [dict(m) for m in w.remote_mods[1:2] + w.remote_mods[:1] + w.remote_mods[2:]]
w.filter_remote_mods()  # e.g. the Forge's set arrived: another list, but the mod is still in it
FORGE["hold"] = False
wait_for(lambda: any("/7321/" in u for u in FETCHED), 30)
check("a list rebuilt with the mod still in it: the Install click goes ahead", len([u for u in FETCHED if "/7321/" in u]) == 1, FETCHED)
pump(1.5)
# re-selecting the same mod and clicking Install again: only the newest click goes ahead
install_ctx()
item = pick("Forge Install")
FORGE["hold"] = True
w.start_mod_download()
wait_for(lambda: REQS, 10)
w.list_remote.clearSelection()
item.setSelected(True)
pump(0.2)
w.start_mod_download()
pump(0.3)
FORGE["hold"] = False
idle()
wait_for(lambda: any("/7321/" in u for u in FETCHED), 30)
pump(1.5)
check("two Install clicks while asking: one download, one answer", len([u for u in FETCHED if "/7321/" in u]) == 1 and not DIALOGS, (FETCHED, [d["title"] for d in DIALOGS]))
check("...and the button is back", w.btn_download_mod.isEnabled() and w.btn_download_mod.text() == "Install", w.btn_download_mod.text())

# one dependency, incompatible badge and no Forge release: asked once, not twice
dep5 = {"title": FD5["title"], "link": FD5["link"], "status": "MISSING", "installed": False}
install_ctx()
w.current_selected_remote_mod = dict(FI, dependencies=[dict(dep5)])
ANSWER["seq"] = [QMessageBox.Yes, QMessageBox.Yes]  # install the dependencies; install the 5.0.0 one anyway
w.start_mod_download()
wait_for(lambda: any("/7321/" in u for u in FETCHED), 40)
check("a dependency with a wrong badge and no Forge release is asked about exactly once", len(asked("Install it anyway?")) == 1 and any("/7325/" in u for u in FETCHED), ([d["text"][:70] for d in DIALOGS], FETCHED))
pump(2)
install_ctx()
w.current_selected_remote_mod = dict(FI, dependencies=[dict(dep5)])
ANSWER["seq"] = [QMessageBox.Yes, QMessageBox.No]
w.start_mod_download()
pump(2)
check("...and No still stops cleanly after that one question", len(asked("Install it anyway?")) == 1 and not FETCHED and w.btn_download_mod.isEnabled() and w.btn_download_mod.text() == "Install" and not getattr(w, "dep_queue", None), (FETCHED, [d["text"][:70] for d in DIALOGS]))

# lookup threads are removed and deleted when they end, also a stopped one that never emitted its answer
import shiboken6  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402

forge_fresh("ok")
FORGE["hold"] = True
w.installed_spt_ver = None
w.set_installed_spt_ver("SPT 4.1.6", refresh=False)
wait_for(lambda: REQS, 10)
t0 = next(iter(w.forge_threads))
t0.requestInterruption()
check("a stopped lookup leaves the thread list", wait_for(lambda: not w.forge_threads, 10), w.forge_threads)
QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
pump(0.2)
check("and the thread object is deleted, not leaked", not shiboken6.isValid(t0))
FORGE["hold"] = False

# Browse: an empty answer from the Forge is not trusted and not cached
FORGE["ids"]["4.1.6"] = []
browse_case("ok")
wait_for(lambda: REQS, 10)
idle()
check("an empty set is no answer: badge rule stays, nothing hidden, nothing cached", w.forge_ids is None and shown() == ["Browse Excluded", "Browse Yes", "Browse Zzz"] and not list((HOME / ".cache/spt-mod-manager").glob("forge_compat_*")), (w.forge_ids, shown()))
FORGE["ids"]["4.1.6"] = [7311, 7313, 7314]

# expired answers keep showing while they refresh, and when the refresh fails
setup_updates("ok")
idle()
n0 = len(REQS)
FC.RELEASES_TTL = -1  # everything has expired
w.refresh_update_badges()
check("expired answers still drive the badges at once (no flash back to the catalog latest)", w.update_info["Forge Alpha"]["latest"] == "2.0.0" and "Forge Beta" not in w.update_info and w.chip_updates.text().strip() == "Updates 2", (w.update_info.get("Forge Alpha"), w.chip_updates.text()))
idle()
check("one refresh round, no storm (1 request for the four mods)", len(REQS) - n0 == 1, REQS[n0:])
FC.RELEASES_TTL = 15 * 60
n0 = len(REQS)
w.refresh_update_badges()
idle()
check("fresh again: no more requests", len(REQS) == n0 and w.update_info["Forge Alpha"]["latest"] == "2.0.0", REQS[n0:])
FC.RELEASES_TTL = -1
FORGE["mode"] = "down"
w.refresh_update_badges()
idle()
check("expired and the refresh fails: the last answer stays", w.update_info.get("Forge Alpha", {}).get("latest") == "2.0.0" and "Forge Beta" not in w.update_info and w.update_summary["no_compatible"] == ["Forge Beta"], (list(w.update_info), w.update_summary["no_compatible"]))
FC.RELEASES_TTL = 15 * 60
FORGE["mode"] = "ok"

# skip is judged on the final target
setup_updates("down")
idle()
alpha_meta = meta_of("client", "ForgeAlpha")
alpha_meta["skip_version"] = "3.0.0"  # the offline latest was skipped earlier
save_meta(paths.STAGED_CLIENT / "ForgeAlpha", alpha_meta)
w.refresh_update_badges()
idle()
check("offline, the skipped latest is not offered", "Forge Alpha" not in w.update_info, list(w.update_info))
forge_fresh("ok")
w.check_installed_mod_updates()
idle()
check("once the Forge names an older compatible release, it is offered (the skip was for 3.0.0)", w.update_info.get("Forge Alpha", {}).get("latest") == "2.0.0", list(w.update_info))
setup_updates("ok")
idle()
installed_tab.skip_update_version(w, mod_named("Forge Alpha"))
forge_fresh("down")  # as after a restart with the Forge unreachable
w.refresh_update_badges()
idle()
check("a skipped refined version stays skipped when the Forge fails later", "Forge Alpha" not in w.update_info and "Forge Delta" in w.update_info, list(w.update_info))
forge_fresh("ok")
w.refresh_update_badges()
idle()
check("...and when it answers again", "Forge Alpha" not in w.update_info, list(w.update_info))

# the refresh result redraws the table without losing the scroll position
FORGE["delay"] = 3  # a slow answer: the refine finishes after we have scrolled
setup_updates("ok", extra=25)
go(0)
pump(0.3)
bar = w.table_mods.verticalScrollBar()
bar.setValue(bar.maximum() // 2)
pos = bar.value()
check("there is something to scroll", pos > 0, (bar.maximum(), w.table_mods.rowCount()))
before_ = set(w.update_info)
idle()
check("the refine changed the badges", set(w.update_info) != before_, (before_, set(w.update_info)))
FORGE["delay"] = 0
check("the scroll position survives the redraw", bar.value() == pos, (bar.value(), pos))

# ================================================================================================
section("21. Profiles: two installs side by side, nothing leaks between them")
from PySide6.QtCore import QThread  # noqa: E402
from PySide6.QtWidgets import QInputDialog  # noqa: E402

import spt_stash.config as CFGM  # noqa: E402
from spt_stash.staging import depissues  # noqa: E402

CONFIG_PATH = HOME / ".config/spt-mod-manager/config.json"
BACKUP_PATH = CONFIG_PATH.with_name("config.json.pre-profiles")
SPT_B = Path("/spt2")
PLOG = Path("/tmp/ui_profiles_log")
INPUT = []  # answers for QInputDialog.getText / getItem / getExistingDirectory, in order
INPUT_CALLS = []


def _input(kind):
    def fn(*a, **k):
        INPUT_CALLS.append(kind)
        return INPUT.pop(0)

    return staticmethod(fn)


QInputDialog.getText = _input("text")
QInputDialog.getItem = _input("item")
QFileDialog.getExistingDirectory = _input("dir")

# the process finder is faked: these checks never look at (let alone signal) real SPT processes
PROC = {"server": False, "apps": []}
_real_finders = (mw.is_server_running, mw.running_client_apps)
mw.is_server_running = lambda: PROC["server"]
mw.running_client_apps = lambda: list(PROC["apps"])


def fake_scripts(root, tag, server, launcher):
    for path, what in ((server, "server"), (launcher, "launcher")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'#!/bin/sh\necho "{what}-{tag}" >> {PLOG}\n' + ("exec sleep 300\n" if what == "server" else ""))
        path.chmod(0o755)


def build_install(root, build, tag, server, launcher):
    shutil.rmtree(root, ignore_errors=True)
    (root / "BepInEx/plugins").mkdir(parents=True)
    (root / "SPT_Runtime/user/mods").mkdir(parents=True)
    (root / "SPT_Runtime/SPTarkov.Server.Core.dll").write_bytes(f"{build}-RELEASE+731d7a2.20260918\x00".encode())
    fake_scripts(root, tag, server, launcher)


def stage_in(root, folder, title, version, link):
    d_ = root / ".staged/client" / folder
    d_.mkdir(parents=True, exist_ok=True)
    (d_ / f"{folder}.dll").write_bytes(plugin_dll(f"com.test.{folder.lower()}", title, version))
    save_meta(d_, {"title": title, "version": version, "link": link, "track_updates": True})
    live = root / "BepInEx/plugins" / folder
    if not live.is_symlink():
        live.symlink_to(d_)


def tree(root):
    """Every file and link under an install (and its staging), with where links point."""
    out = {}
    for p in sorted(Path(root).rglob("*")):
        if p.is_symlink():
            out[str(p.relative_to(root))] = "->" + os.readlink(p)
        elif p.is_file():
            out[str(p.relative_to(root))] = "file"
    return out


def names_now():  # section 18 turned rows() into something else
    t = w.table_mods
    return [t.item(r, 2).text() for r in range(t.rowCount()) if t.item(r, 2)]


def row_now(substr):
    return next((r for r, n in enumerate(names_now()) if _n(substr) in _n(n)), None)


def last_dialog(title):
    return next((d for d in reversed(DIALOGS) if d["title"] == title), None)


reset_sandbox()
build_install(SPT, "4.1.6", "A", SPT / "SPT_Runtime/SPT.Server.Linux", SPT / "SPT_Runtime/SPT.Launcher.Linux")
build_install(SPT_B, "5.0.0", "B", SPT_B / "server.sh", SPT_B / "launcher.sh")  # B uses the default script names
paths.apply_spt_root(SPT, SPT / ".staged")
paths.ensure_dirs()
MA = entry(7401, "mod-only-a", "Mod Only A", "2.0.0")  # the catalog has a newer release than A has
MB = entry(7402, "mod-only-b", "Mod Only B", "1.0.0")
json.dump([MA, MB, *CATALOG], open(HOME / ".cache/spt-mod-manager/catalog.json", "w"))
stage_in(SPT, "ModOnlyA", "Mod Only A", "1.0.0", MA["link"])
stage_in(SPT_B, "ModOnlyB", "Mod Only B", "1.0.0", MB["link"])

# --- the upgrade: a flat (pre-profiles) config file is one profile called Default, same data, nothing rewritten
old_presets = sorted(p.name for p in paths.PRESETS_DIR.glob("*.json"))
check("there are presets from the earlier sections to carry over", len(old_presets) >= 1, old_presets)
check("the first save of this run kept the original file as config.json.pre-profiles", BACKUP_PATH.exists() and json.load(open(BACKUP_PATH)) == CFG, BACKUP_PATH.exists())
flat = {**CFG, "wine_prefix": "/pfx-up", "ignored_deps": ["https://sp-mod.com/mod/9/up"], "enable_gamemode": True, "start_server_with_launch": False}
CONFIG_PATH.write_text(json.dumps(flat))
BACKUP_PATH.unlink()
w._apply_active_profile()
pump(0.5)
check("upgrade: one profile, Default, selected", [w.combo_profile.itemText(i) for i in range(w.combo_profile.count())] == ["Default"] and w.combo_profile.currentText() == "Default")
check("upgrade: every setting reads the same as before", all(load_config().get(k) == v for k, v in flat.items()), load_config())
check("upgrade: the sidebar shows its SPT version", w.lbl_profile_spt.text() == "SPT 4.1.6", w.lbl_profile_spt.text())
check("upgrade: Default still has its presets, none moved", CFGM.presets_dir() == paths.PRESETS_DIR and w.list_presets.count() == len(old_presets) and sorted(p.name for p in paths.PRESETS_DIR.glob("*.json")) == old_presets, (w.list_presets.count(), old_presets))
check("upgrade: just looking rewrote nothing", json.load(open(CONFIG_PATH)) == flat and not BACKUP_PATH.exists())
depissues.ignore_dep({"title": "Up", "link": "https://sp-mod.com/mod/9/up"})  # (already ignored: still saves)
depissues.ignore_dep({"title": "DepA", "link": "https://sp-mod.com/mod/1/depa"})
disk = json.load(open(CONFIG_PATH))
check("first save writes profiles, with the old file kept beside it", json.load(open(BACKUP_PATH)) == flat and disk["profiles"]["Default"]["wine_prefix"] == "/pfx-up" and disk["enable_gamemode"] is True and "wine_prefix" not in disk, disk)
check("Default's ignored dependencies are its own", depissues.ignored_deps() == {"https://sp-mod.com/mod/9/up", "https://sp-mod.com/mod/1/depa"})

# --- profile A (Default): a preset, the Installed tab, Browse
presets_tab.SavePresetDialog = type("_DlgN", (), {"__init__": lambda self, *a, **k: None, "exec": lambda self: QDialog.Accepted,
                                                   "get_data": lambda self: (NEXT_PRESET["name"], "profile test")})
NEXT_PRESET = {"name": "PresetA"}
forge_fresh("ok")
FORGE["delay"] = 0
FORGE["ids"] = {"4.1.6": [7002, 7401], "5.0.0": [7001]}
FORGE["rel"] = {(7401, "4.1.6"): ["2.0.0"], (7401, "5.0.0"): ["9.0.0"]}
w.set_installed_spt_ver("SPT 4.1.6", refresh=False)
w.load_installed_mods()
idle()
pump(0.3)
check("A: the Installed tab shows A's mod and its update", row_now("Mod Only A") is not None and row_now("Mod Only B") is None and "Mod Only A" in w.update_info, (names_now(), list(w.update_info)))
w.create_preset_from_stash()
pump(0.4)
check("A: its preset is saved in the old presets folder", (paths.PRESETS_DIR / "PresetA.json").exists())
w.remote_mods = [V5ONLY, FITS, OLDONLY]
pick_spt("")
w.filter_remote_mods()
idle()
check("A: Browse is for SPT 4.1.6 and only lists what the Forge has for it", w.combo_version.itemText(0) == "My SPT (4.1.6)" and shown() == ["Fits Fine Mod"], shown())
ignore_a = set(depissues.ignored_deps())
tree_a_before = tree(SPT)

# --- creating profile B through the sidebar menu
from spt_stash.catalog.dependencies import check_dep_status  # noqa: E402

check("A: the dependency index sees A's mod (and remembers it for a moment)", check_dep_status("Mod Only A", MA["link"])[0] == "ENABLED")
w.dep_issues = {"Mod Only A": {"missing": [], "disabled": [], "ignored": []}}  # an audit result of A
PLOG.unlink(missing_ok=True)
DIALOGS.clear()
asked_needs = []
w.needs_timer = mw.QTimer(w)
w.needs_timer.timeout.connect(lambda: (w.needs_timer.stop(), asked_needs.append(paths.STAGED_CLIENT)))
INPUT[:] = [("  Install B ", True), str(SPT_B)]
ANSWER["question"] = QMessageBox.Yes
w.act_profile_new.trigger()
pump(1.0)
ask = last_dialog("New Profile")
check("New profile: asks to confirm and shows the detected SPT version", ask is not None and "SPT 5.0.0" in ask["text"] and str(SPT_B) in ask["text"], DIALOGS[-3:])
check("New profile: created (name stripped) and switched to", CFGM.profile_names() == ["Default", "Install B"] and CFGM.active_profile_name() == "Install B" and w.combo_profile.currentText() == "Install B")
cfg_b = load_config()
check("New profile: staging and scripts follow the first-run rules from its SPT folder", (cfg_b["spt_path"], cfg_b["staged_dir"], cfg_b["server_script"], cfg_b["launcher_script"]) == (str(SPT_B), f"{SPT_B}/.staged", f"{SPT_B}/server.sh", f"{SPT_B}/launcher.sh"), cfg_b)
check("B: the path constants follow", paths.STAGED_CLIENT == SPT_B / ".staged/client" and paths.CLIENT_MODS_DIR == SPT_B / "BepInEx/plugins" and paths.SERVER_MODS_DIR == SPT_B / "SPT_Runtime/user/mods", (paths.STAGED_CLIENT, paths.CLIENT_MODS_DIR))
check("B: the Installed tab shows only B's mod, and A's update does not follow", row_now("Mod Only B") is not None and row_now("Mod Only A") is None and not w.update_info, (names_now(), list(w.update_info)))
check("B: SPT version everywhere (sidebar, Browse label)", w.installed_spt_ver == "SPT 5.0.0" and w.lbl_profile_spt.text() == "SPT 5.0.0" and w.combo_version.itemText(0) == "My SPT (5.0.0)", (w.installed_spt_ver, w.lbl_profile_spt.text()))
idle()
check("B: Browse lists what the Forge has for 5.0.0, not A's", w.forge_ids == {7001} and shown() == ["Five Only Mod"], (w.forge_ids, shown()))
check("B: what its mods need is asked within seconds", wait_for(lambda: asked_needs, 6) and asked_needs == [SPT_B / ".staged/client"], asked_needs)
w.needs_timer = None
check("B: A's mod is not found by the dependency check (its cached index is dropped), and A's audit result is gone", check_dep_status("Mod Only A", MA["link"])[0] == "MISSING" and check_dep_status("Mod Only B", MB["link"])[0] == "ENABLED" and w.dep_issues == {}, (check_dep_status("Mod Only A", MA["link"]), w.dep_issues))
check("B: no presets of A, no ignored dependencies of A", w.list_presets.count() == 0 and depissues.ignored_deps() == set() and w.dep_issues == {}, (w.list_presets.count(), depissues.ignored_deps()))
check("B: its presets go to their own folder under presets/profiles/", CFGM.presets_dir() != paths.PRESETS_DIR and CFGM.presets_dir().parent == paths.PRESETS_DIR / "profiles")
NEXT_PRESET["name"] = "PresetB"
w.create_preset_from_stash()
pump(0.4)
check("B: its preset is in B's folder only", (CFGM.presets_dir() / "PresetB.json").exists() and not (paths.PRESETS_DIR / "PresetB.json").exists() and w.list_presets.count() == 1)

# --- what Launch SPT and Start Server would run
c = load_config()
check("the launcher B would run is B's, and A's is not used", c["launcher_script"] == str(SPT_B / "launcher.sh"))
w.launch_spt()
check("Launch SPT in B ran B's launcher", wait_for(lambda: PLOG.exists() and "launcher-B" in PLOG.read_text(), 10), PLOG.read_text() if PLOG.exists() else None)
proc = w.start_server()
w._server_stop_requested = True
check("Start Server in B ran B's server script", proc is not None and wait_for(lambda: "server-B" in PLOG.read_text(), 10), PLOG.read_text())
if proc is not None:
    proc.terminate()
    proc.wait(10)

# --- blocked while the server or the game runs, or something is downloading
shown_before = (CFGM.active_profile_name(), paths.STAGED_CLIENT, list(names_now()))


def blocked(why, call):
    DIALOGS.clear()
    ok = call()
    d = last_dialog("Cannot Switch Profile")
    same = (CFGM.active_profile_name(), paths.STAGED_CLIENT, list(names_now())) == shown_before
    check(f"switching is blocked while {why}: refused, message shown, nothing changed", ok is False and d is not None and same, (ok, DIALOGS[-2:], same))
    return d


PROC["server"] = True
d = blocked("the server is running", lambda: w.switch_profile("Default"))
check("...and it says the server is running", d and "server is running" in d["text"], d)
w.combo_profile.setCurrentText("Default")
w.combo_profile.activated.emit(w.combo_profile.currentIndex())
check("...choosing it in the dropdown puts the dropdown back", w.combo_profile.currentText() == "Install B" and CFGM.active_profile_name() == "Install B")
n_calls = len(INPUT_CALLS)
DIALOGS.clear()
w.act_profile_new.trigger()
check("...a new profile (which switches) is refused before asking anything", len(INPUT_CALLS) == n_calls and last_dialog("Cannot Switch Profile") is not None)
PROC["server"] = False
PROC["apps"] = ["SPT Launcher", "Escape From Tarkov"]
d = blocked("the launcher and game are open", lambda: w.switch_profile("Default"))
check("...and it names them", d and "SPT Launcher and Escape From Tarkov" in d["text"], d)
PROC["apps"] = []


class _Busy(QThread):
    def run(self):
        self.msleep(60000)


busy = _Busy()
busy.start()
w.downloader_thread = busy
d = blocked("a download is running", lambda: w.switch_profile("Default"))
check("...and it says so", d and "download, install or export" in d["text"], d)
busy.quit()
busy.terminate()
busy.wait(3000)
w.downloader_thread = None
w.dep_queue = [{"title": "queued"}]
blocked("a download queue is in progress", lambda: w.switch_profile("Default"))
w.dep_queue = []
w._launch_pending = True
blocked("Launch SPT is waiting for the server", lambda: w.switch_profile("Default"))
w._launch_pending = False

# --- switching back: A is exactly as it was, with the in-flight Forge lookups dropped
forge_fresh("ok")
FORGE["hold"] = True
w.set_installed_spt_ver("SPT 5.0.0")  # a lookup that does not answer
wait_for(lambda: any("filter[spt_version]=5.0.0" in u for u in REQS), 10)
held = list(w.forge_threads)
w.forge_refining, w.install_lookup = True, object()
check("a Forge lookup is in flight before the switch", bool(held) and all(t.isRunning() for t in held))
check("switch back to Default works", w.switch_profile("Default") is True and CFGM.active_profile_name() == "Default")
check("the lookups of the previous install were told to stop, and no install click is waiting", all(t.isInterruptionRequested() for t in held) and w.install_lookup is None, [t.isInterruptionRequested() for t in held])
check("A's reload started its own Forge refine, which is waiting", w.forge_refining is True)
check("leaving again drops it too, and the 'refining' flag is not left stuck by a lookup that never answers", w.switch_profile("Install B") is True and w.forge_refining is False)
check("back in A once more", w.switch_profile("Default") is True)
FORGE["hold"] = False
idle()
check("the refine that A's reload started finished (the flag is not stuck)", w.forge_refining is False)
check("A: Browse is for 4.1.6 again with the Forge's answer for 4.1.6 only", w.forge_ids == {7002, 7401} and shown() == ["Fits Fine Mod"] and w.combo_version.itemText(0) == "My SPT (4.1.6)", (w.forge_ids, shown()))
check("A: Installed tab and update are back", row_now("Mod Only A") is not None and row_now("Mod Only B") is None and "Mod Only A" in w.update_info, (names_now(), list(w.update_info)))
check("A: update target comes from the Forge's answer for 4.1.6 (the 5.0.0 one is not used)", w.update_info.get("Mod Only A", {}).get("latest") == "2.0.0", w.update_info.get("Mod Only A"))
check("A: ignored dependencies and presets are A's", depissues.ignored_deps() == ignore_a and w.list_presets.count() == len(old_presets) + 1 and paths.STAGED_CLIENT == SPT / ".staged/client")
check("the Forge's release answer is kept per SPT version", [r["version"] for r in FC.update_answer(7401, w.update_summary["installed"][7401], "SPT 4.1.6", {})] == ["2.0.0"] and [r["version"] for r in FC.compatible_releases(7401, "SPT 5.0.0")] == ["9.0.0"] and [r["version"] for r in FC.compatible_releases(7401, "SPT 4.1.6")] == ["2.0.0"])
w.launch_spt()
check("Launch SPT in A ran A's launcher", wait_for(lambda: "launcher-A" in PLOG.read_text(), 10), PLOG.read_text())
proc = w.start_server()
w._server_stop_requested = True
check("Start Server in A ran A's server script", proc is not None and wait_for(lambda: "server-A" in PLOG.read_text(), 10), PLOG.read_text())
if proc is not None:
    proc.terminate()
    proc.wait(10)
w.set_install_archive(FX / "Pappy-TacticalSelector-1.2.1.zip")
check("a chosen archive is waiting in the Install tab", w.pending_archive_path is not None and w.btn_install_archive.isEnabled())
w.switch_profile("Install B")
pump(0.5)
check("switching clears the archive that was waiting (it would go to the other install)", getattr(w, "pending_archive_path", None) is None and not w.btn_install_archive.isEnabled())

# --- installs and toggles in both: nothing crosses over
install_via_ui(FX / "DynamicMaps.zip")
w.toggle_mod(mod_named("Mod Only B"))
pump(0.5)
w.toggle_mod(mod_named("Mod Only B"))
pump(0.5)
w.switch_profile("Default")
install_via_ui(FX / "Pappy-TacticalSelector-1.2.1.zip")
w.toggle_mod(mod_named("Mod Only A"))
pump(0.5)
w.toggle_mod(mod_named("Mod Only A"))
pump(0.5)
ta, tb = tree(SPT), tree(SPT_B)
check("A got its own install and B's files are not in A", any("TacticalSelector" in k for k in ta) and not any("DynamicMaps" in k or "ModOnlyB" in k or "mpstark" in k for k in ta), sorted(ta)[:30])
check("B got its own install and A's files are not in B", any("mpstark-dynamicmaps" in k for k in tb) and not any("TacticalSelector" in k or "ModOnlyA" in k for k in tb), sorted(tb)[:30])
check("no link in either tree points into the other install", not any(str(SPT_B) in v for v in ta.values()) and not any(v.startswith("->") and str(SPT) + "/" in v for v in tb.values()), [(k, v) for k, v in tb.items() if v != "file"][:10])
staged_a = {k: v for k, v in tree_a_before.items() if k.startswith(".staged") and "ModOnlyA" in k}
check("A's staged mod was not touched by working in B", bool(staged_a) and {k: v for k, v in ta.items() if k.startswith(".staged") and "ModOnlyA" in k} == staged_a, staged_a)
check("B's staging folder was never created inside A and vice versa", not (SPT / ".staged/client/mpstark-dynamicmaps").exists() and not (SPT_B / ".staged/client/Pappy-TacticalSelector").exists())
check("both enabled mods are live links in their own install", (SPT / "BepInEx/plugins/ModOnlyA").is_symlink() and (SPT_B / "BepInEx/plugins/ModOnlyB").is_symlink())

# --- Settings edits the active profile only
w.switch_profile("Install B")
pump(0.3)
sdb = SettingsDialog(w)
check("Settings shows B's paths and says whose they are", sdb.txt_spt.text() == str(SPT_B) and sdb.txt_staged.text() == f"{SPT_B}/.staged" and sdb.txt_server.text() == f"{SPT_B}/server.sh" and sdb.txt_launcher.text() == f"{SPT_B}/launcher.sh" and sdb.txt_prefix.text() == "" and "(Install B)" in sdb.windowTitle(), (sdb.txt_spt.text(), sdb.windowTitle()))
sdb.txt_prefix.setText("/pfx-b")
sdb.txt_launcher.setText(str(SPT_B / "other-launcher.sh"))
sdb.save_settings()
check("saving changes B only", CFGM.profile_settings("Install B")["wine_prefix"] == "/pfx-b" and CFGM.profile_settings("Install B")["launcher_script"] == str(SPT_B / "other-launcher.sh") and CFGM.profile_settings("Default")["wine_prefix"] == "/pfx-up" and CFGM.profile_settings("Default")["launcher_script"] == CFG["launcher_script"])
sdb2 = SettingsDialog(w)
sdb2.txt_spt.setText(str(SPT))
DIALOGS.clear()
sdb2.save_settings()
check("pointing B at A's SPT folder is refused", last_dialog("SPT Folder Already Used") is not None and CFGM.profile_settings("Install B")["spt_path"] == str(SPT_B))
sdb3 = SettingsDialog(w)
sdb3.txt_spt.setText(f"{SPT_B}/../spt2")  # its own folder, spelled differently: fine
sdb3.save_settings()
check("keeping its own SPT folder is fine", CFGM.profile_settings("Install B")["spt_path"] == f"{SPT_B}/../spt2")
sdb3 = SettingsDialog(w)
sdb3.txt_spt.setText(str(SPT_B))
sdb3.save_settings()
sdb4 = SettingsDialog(w)
sdb4.txt_staged.setText(CFGM.profile_settings("Default")["staged_dir"])  # A's stash
DIALOGS.clear()
sdb4.save_settings()
check("pointing B's staging folder at A's is refused (two installs must not link each other's mods)", last_dialog("Staging Folder Already Used") is not None and CFGM.profile_settings("Install B")["staged_dir"] == f"{SPT_B}/.staged", CFGM.profile_settings("Install B")["staged_dir"])

# --- a shared preset can name only mod folders: '../..' is the SPT folder itself, and applying links over that path
(SPT_B / "marker.txt").write_text("the install is still here")
ANSWER["question"] = QMessageBox.Yes
DIALOGS.clear()
w.current_selected_preset = {"name": "Evil", "mods": [{"name": "ModOnlyB", "title": "Mod Only B", "type": "Client"}, {"name": "../..", "title": "Evil Client", "type": "Client"}, {"name": "../..", "title": "Evil Server", "type": "Server"}, {"name": "..", "title": "Evil Up", "type": "Client"}]}
w.apply_selected_preset()
pump(1)
check("applying a preset that names '../..' leaves the whole install in place", (SPT_B / "marker.txt").exists() and (SPT_B / "BepInEx").is_dir() and (SPT_B / ".staged/client/ModOnlyB").is_dir() and (SPT_B / "SPT_Runtime").is_dir(), sorted(p.name for p in SPT_B.iterdir()))
check("...and the good mod in the same preset is still enabled", (SPT_B / "BepInEx/plugins/ModOnlyB").is_symlink(), sorted(p.name for p in (SPT_B / "BepInEx/plugins").iterdir()))
ANSWER["question"] = None

# --- ticked rows belong to the install they were ticked in
w.selected_mod_keys = {"Mod Only B"}
w.switch_profile("Default")
pump(0.3)
check("switching profiles clears the ticked rows (same-named mods in the other install are not ticked)", w.selected_mod_keys == set(), w.selected_mod_keys)
w.switch_profile("Install B")
pump(0.3)

# --- a switch that fails while opening the install is undone, not left half-way
real_ensure, tries = mw.ensure_dirs, {"n": 0}


def flaky_ensure():
    tries["n"] += 1
    if tries["n"] == 1:
        raise OSError("the staging folder is on a drive that is not mounted")
    real_ensure()


mw.ensure_dirs = flaky_ensure
DIALOGS.clear()
switched = w.switch_profile("Default")
mw.ensure_dirs = real_ensure
refusal = last_dialog("Cannot Switch Profile")
check("a switch that fails while opening the install is refused with the reason", switched is False and refusal is not None and "could not be opened" in refusal["text"] and "not mounted" in refusal["text"], refusal)
check("...and nothing is left half-way: B is still the active profile in the file, in the paths and on screen", CFGM.active_profile_name() == "Install B" and paths.CLIENT_MODS_DIR == SPT_B / "BepInEx/plugins" and w.combo_profile.currentText() == "Install B", (CFGM.active_profile_name(), paths.CLIENT_MODS_DIR, w.combo_profile.currentText()))

# --- export a preset from B, import it into A: the round trip, the warnings, the refusals
w.load_presets_list()
w.list_presets.setCurrentRow(0)
pump(0.3)
exp_json = OUT / "profile_preset.json"
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(exp_json), ""))
w.btn_export_preset_file.click()
pump(0.4)
exported = json.load(open(exp_json)) if exp_json.exists() else {}
check("Export… wrote the preset as JSON, without our local file path", exported.get("name") == "PresetB" and len(exported.get("mods", [])) >= 1 and "file_path" not in exported and str(HOME) not in exp_json.read_text(), exported)
w.switch_profile("Default")
pump(0.4)
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(exp_json), ""))
DIALOGS.clear()
ANSWER["question"] = QMessageBox.No
w.import_preset_file()
pump(0.3)
check("a preset made for another SPT major asks first, and No imports nothing", last_dialog("Different SPT Version") is not None and "SPT 5.0.0" in last_dialog("Different SPT Version")["text"] and not (paths.PRESETS_DIR / "PresetB.json").exists())
ANSWER["question"] = QMessageBox.Yes
w.import_preset_file()
pump(0.4)
imported = paths.PRESETS_DIR / "PresetB.json"
check("Yes imports it into the active profile (A), same contents", imported.exists() and json.load(open(imported)) == exported and w.list_presets.count() == len(old_presets) + 2, (imported.exists(), w.list_presets.count()))
check("...and B still has just its own", len(list(CFGM.presets_dir("Install B").glob("*.json"))) == 1)
imported.write_text(json.dumps(dict(exported, description="edited since")))
DIALOGS.clear()
ANSWER["seq"] = [QMessageBox.Yes, QMessageBox.No]  # the version question, then 'replace?'
w.import_preset_file()
pump(0.3)
check("importing over an existing preset asks, and No leaves it alone", last_dialog("Replace Preset") is not None and json.load(open(imported))["description"] == "edited since")
ANSWER["seq"] = [QMessageBox.Yes, QMessageBox.Yes]
w.import_preset_file()
pump(0.3)
check("...and Yes replaces it", json.load(open(imported)) == exported)
ANSWER["seq"] = []
same_major = dict(exported, name="Same Major", spt_version="SPT 4.1.3")
(OUT / "same_major.json").write_text(json.dumps(same_major))
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(OUT / "same_major.json"), ""))
DIALOGS.clear()
w.import_preset_file()
pump(0.3)
check("the same SPT major imports without a warning", (paths.PRESETS_DIR / "Same Major.json").exists() and last_dialog("Different SPT Version") is None, DIALOGS)
weird = dict(exported, name="../../../evil")
(OUT / "weird.json").write_text(json.dumps(weird))
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(OUT / "weird.json"), ""))
w.import_preset_file()
pump(0.3)
check("a name with path tricks is made safe: the file lands inside the presets folder", (paths.PRESETS_DIR / "evil.json").exists() and not (paths.PRESETS_DIR.parent.parent / "evil.json").exists())
before_files = sorted(p.name for p in paths.PRESETS_DIR.glob("*.json"))
bad_files = {
    "garbage.json": b"\xff\xfe\x00 this is not json",
    "shape.json": b'{"hello": "world"}',
    "list.json": b"[1, 2, 3]",
    "mods.json": b'{"name": "x", "mods": "nope"}',
    "empty.json": b"",
    "huge.json": b'{"name": "big", "mods": [], "pad": "' + b"a" * (3 * 1024 * 1024) + b'"}',
    "nomanifest.html": b"<html>nothing here</html>",
}
for fname, data in bad_files.items():
    (OUT / fname).write_bytes(data)
    QFileDialog.getOpenFileName = staticmethod(lambda *a, f=fname, **k: (str(OUT / f), ""))
    DIALOGS.clear()
    w.import_preset_file()
    d = last_dialog("Invalid Preset")
    check(f"importing {fname} is refused with a message and imports nothing", d is not None and "Nothing was imported" in d["text"] and sorted(p.name for p in paths.PRESETS_DIR.glob("*.json")) == before_files, (d, DIALOGS))
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(OUT / "does-not-exist.json"), ""))
DIALOGS.clear()
w.import_preset_file()
check("a file that vanished is refused too", last_dialog("Invalid Preset") is not None)

# --- rename: presets follow; refusals
w.switch_profile("Install B")
pump(0.3)
DIALOGS.clear()
for bad, why in (("default", "already a profile"), ("", "needs a name"), ("   ", "needs a name"), ("n" * 41, "at most 40")):
    INPUT[:] = [(bad, True)]
    w.act_profile_rename.trigger()
    d = last_dialog("Cannot Rename Profile")
    check(f"rename to {bad[:12]!r} is refused ({why})", d is not None and why in d["text"] and CFGM.active_profile_name() == "Install B", (d, DIALOGS[-1:]))
    DIALOGS.clear()
INPUT[:] = [("Second Install", True)]
w.act_profile_rename.trigger()
pump(0.3)
check("rename works, stays active, shows in the dropdown", CFGM.active_profile_name() == "Second Install" and w.combo_profile.currentText() == "Second Install" and CFGM.profile_names() == ["Default", "Second Install"])
w.load_presets_list()
check("the renamed profile kept its presets and settings", w.list_presets.count() == 1 and CFGM.profile_settings("Second Install")["wine_prefix"] == "/pfx-b" and (CFGM.presets_dir() / "PresetB.json").exists())
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(OUT / "same_major.json"), ""))
ANSWER["question"] = QMessageBox.Yes
w.import_preset_file()
pump(0.3)
check("importing while a non-default profile is active lands in that profile's folder only", (CFGM.presets_dir() / "Same Major.json").exists() and (CFGM.presets_dir() / "Same Major.json") != paths.PRESETS_DIR / "Same Major.json" and w.list_presets.count() == 2, w.list_presets.count())
(CFGM.presets_dir() / "Same Major.json").unlink()
INPUT[:] = [("Second Install", True)]
n_ = len(DIALOGS)
w.act_profile_rename.trigger()
check("renaming to the same name is a no-op", len(DIALOGS) == n_ and CFGM.profile_names() == ["Default", "Second Install"])
INPUT[:] = [("main", True)]
w.switch_profile("Default")
w.act_profile_rename.trigger()
pump(0.3)
w.load_presets_list()
check("renaming Default keeps its presets (the old folder)", CFGM.active_profile_name() == "main" and CFGM.presets_dir() == paths.PRESETS_DIR and w.list_presets.count() == len(old_presets) + 4, (w.list_presets.count(), len(old_presets)))
INPUT[:] = [("Default", True)]
w.act_profile_rename.trigger()
pump(0.3)
check("and back", CFGM.active_profile_name() == "Default")

# --- new-profile refusals
DIALOGS.clear()
n_prof = len(CFGM.profile_names())
INPUT[:] = [("Dup A", True), str(SPT)]
w.act_profile_new.trigger()
d = last_dialog("Cannot Create Profile")
check("a second profile for the same SPT folder is refused, naming the profile that has it", d is not None and "already used by the profile 'Default'" in d["text"], d)
check("...and nothing was created", len(CFGM.profile_names()) == n_prof and CFGM.active_profile_name() == "Default")
for name in ("second install", "", "z" * 41):
    DIALOGS.clear()
    INPUT[:] = [(name, True), str(SPT_B)]
    w.act_profile_new.trigger()
    check(f"new profile named {name[:12]!r} is refused", last_dialog("Cannot Create Profile") is not None and len(CFGM.profile_names()) == n_prof, DIALOGS[-2:])
INPUT[:] = [("Canceled", False)]
w.act_profile_new.trigger()
INPUT[:] = [("Canceled", True), ""]
w.act_profile_new.trigger()
check("canceling either step creates nothing", len(CFGM.profile_names()) == n_prof)
ANSWER["question"] = QMessageBox.No
INPUT[:] = [("Declined", True), str(SPT_B / "SPT_Runtime")]
DIALOGS.clear()
w.act_profile_new.trigger()
check("answering No to the confirmation creates nothing; an unreadable version says so", len(CFGM.profile_names()) == n_prof and "version unknown" in last_dialog("New Profile")["text"], DIALOGS[-1:])
ANSWER["question"] = QMessageBox.Yes

# --- a profile whose SPT folder is gone: cannot be switched to, can be deleted
gone = Path("/tmp/ui_gone_install")
hidden = Path("/tmp/ui_gone_install_hidden")
for p_ in (gone, hidden):
    shutil.rmtree(p_, ignore_errors=True)
(gone / ".staged").mkdir(parents=True)
(gone / "precious.txt").write_text("keep me")
(gone / ".staged/mod.txt").write_text("staged")
CFGM.add_profile("Gone", gone)
gone_presets = CFGM.presets_dir("Gone")
gone_presets.mkdir(parents=True, exist_ok=True)
(gone_presets / "keep.json").write_text("{}")
shutil.move(str(gone), str(hidden))  # the drive is not mounted
w._refresh_profile_ui()
DIALOGS.clear()
check("a profile whose folder is missing is refused with the path in the message", w.switch_profile("Gone") is False and last_dialog("Cannot Switch Profile") is not None and str(gone) in last_dialog("Cannot Switch Profile")["text"] and CFGM.active_profile_name() == "Default")
INPUT[:] = [("Gone", True)]
ANSWER["seq"] = [QMessageBox.Yes, QMessageBox.No]  # delete it; keep its presets
w.act_profile_delete.trigger()
pump(0.3)
check("it can be deleted", "Gone" not in CFGM.profile_names() and "Gone" not in [w.combo_profile.itemText(i) for i in range(w.combo_profile.count())], CFGM.profile_names())
check("deleting only removed the entry: its presets, staging folder and install are untouched", (gone_presets / "keep.json").exists() and (hidden / "precious.txt").exists() and (hidden / ".staged/mod.txt").exists())
shutil.rmtree(hidden)

# --- delete: the active and the last profile cannot be deleted; deleting presets only when asked
tmp_install = Path("/tmp/ui_temp_install")
shutil.rmtree(tmp_install, ignore_errors=True)
tmp_install.mkdir()
CFGM.add_profile("Temp", tmp_install)
tp = CFGM.presets_dir("Temp")
tp.mkdir(parents=True, exist_ok=True)
(tp / "t.json").write_text("{}")
w._refresh_profile_ui()
DIALOGS.clear()
INPUT[:] = [("Temp", True)]
ANSWER["seq"] = [QMessageBox.Yes, QMessageBox.Yes]  # delete it, and its presets too
w.act_profile_delete.trigger()
pump(0.3)
check("deleting with 'also delete presets' removes that profile's presets and nothing else", "Temp" not in CFGM.profile_names() and not (tp / "t.json").exists() and tmp_install.exists() and len(list(paths.PRESETS_DIR.glob("*.json"))) >= len(old_presets), CFGM.profile_names())
ANSWER["seq"] = []
try:
    CFGM.delete_profile("Default")
    refused = False
except CFGM.ProfileError:
    refused = True
check("the profile in use cannot be deleted", refused and "Default" in CFGM.profile_names())
INPUT[:] = [("Second Install", True)]
ANSWER["seq"] = [QMessageBox.Yes, QMessageBox.No]
w.act_profile_delete.trigger()
pump(0.3)
DIALOGS.clear()
w.act_profile_delete.trigger()
d = last_dialog("Cannot Delete Profile")
check("with one profile left Delete… says the last one cannot be deleted", CFGM.profile_names() == ["Default"] and d is not None and "last profile" in d["text"], (CFGM.profile_names(), d))
check("one profile left: the dropdown shows just it, and the install is untouched", w.combo_profile.count() == 1 and (SPT_B / "BepInEx/plugins/ModOnlyB").is_symlink(), w.combo_profile.count())
shot(w, "profiles")

# --- put the world back for the sections after this one
ANSWER["question"], ANSWER["seq"] = None, []
mw.is_server_running, mw.running_client_apps = _real_finders
PROC["server"], PROC["apps"] = False, []
w.dep_queue = []
reset_sandbox()
paths.apply_spt_root(SPT, SPT / ".staged")
paths.ensure_dirs()
json.dump(CATALOG, open(HOME / ".cache/spt-mod-manager/catalog.json", "w"))
forge_fresh("ok")
shutil.rmtree(SPT_B, ignore_errors=True)
shutil.rmtree(tmp_install, ignore_errors=True)

# ================================================================================================
if LIVE:
    section("17. LIVE: catalog sync and a real download from the Forge")
    import urllib.request  # noqa: E402,F401

    from spt_stash.catalog.http import urlopen_retry  # noqa: E402

    live_cat = json.load(open(HOME / ".cache/spt-mod-manager/catalog.json"))
    check("the cache still loads", len(live_cat) > 50)
    go(2)
    pump(8)
    check("sync against the real Forge kept the catalog valid", len(json.load(open(HOME / ".cache/spt-mod-manager/catalog.json"))) >= len(CATALOG))

    # a real download through the real queue, downloader and installer. A small mod (about 19 KB), chosen after checking its size.
    BOTMON = {"title": "Botmon Trend", "link": "https://sp-mod.com/mod/3233/botmon-trend",
              "download_url": "https://sp-mod.com/mod/download/3233/botmon-trend/1.4.4", "version": "1.4.4",
              "spt_version": "SPT 4.1.6", "creator": "", "image_url": "", "category": "Other", "description": "", "date": ""}
    SW.urlopen_retry = urlopen_retry  # undo the fake network from section 18
    reset_sandbox()
    DIALOGS.clear()
    w.remote_mods = [BOTMON]
    w.load_installed_mods()
    pump(0.5)
    w.start_dependency_queue_download([BOTMON], None)
    for _ in range(60):  # up to ~30 s for the real Forge
        pump(0.5)
        if any(m["name"] == "Botmon Trend" for m in w.all_installed_mods):
            break
    w.load_installed_mods()
    pump(0.5)
    got = [m for m in w.all_installed_mods if m["name"] == "Botmon Trend"]
    check("LIVE: the real download installed Botmon Trend", len(got) == 1, [m["name"] for m in w.all_installed_mods])
    files = [p for p in (SPT / ".staged").rglob("*") if p.is_file() and not p.name.startswith(".")]
    check("LIVE: real files are staged (not an error page)", any(p.suffix == ".dll" for p in files), [str(p.relative_to(SPT)) for p in files])
    from spt_stash.staging.metadata import load_mod_meta  # noqa: E402
    meta = next((load_mod_meta(p) for p in files if p.suffix == ".dll"), None) or {}
    check("LIVE: it recorded the Forge link and version", meta.get("link") == BOTMON["link"] and meta.get("version") == "1.4.4", meta)
    check("LIVE: it is enabled (linked into the game)", any(p.is_symlink() for p in (SPT / "BepInEx/plugins").glob("*")), list((SPT / "BepInEx/plugins").glob("*")))
    check("LIVE: no error dialog", not any("Error" in d["title"] for d in DIALOGS), [(d["title"], d["text"][:100]) for d in DIALOGS])
    print("LIVE staged files:", [str(p.relative_to(SPT)) for p in files], flush=True)

# ================================================================================================
section("20d. A mod whose newest release is badged for an older SPT still gets its newest compatible release")
HA = entry(7311, "hidden-alpha", "Hidden Alpha", "3.0.0", "SPT 4.1.3")  # the Forge has 2.0.0 for 4.1.6: newer than the installed 1.0.0
HB = entry(7312, "hidden-beta", "Hidden Beta", "3.0.0", "SPT 4.1.3")  # the Forge's newest for 4.1.6 is the installed 1.0.0
HC = entry(7313, "hidden-gamma", "Hidden Gamma", "3.0.0", "SPT 4.1.3")  # the Forge has nothing for 4.1.6
HD = entry(7314, "hidden-delta", "Hidden Delta", "3.0.0", "SPT 4.1.3")  # like Alpha, but the user already skipped 2.0.0
FORGE["rel"].update({(7311, "4.1.6"): ["2.0.0", "1.0.0"], (7312, "4.1.6"): ["1.0.0"], (7313, "4.1.6"): [], (7314, "4.1.6"): ["2.0.0", "1.0.0"]})
HID = [HA, HB, HC, HD]


def setup_hidden(mode):
    reset_sandbox()
    paths.ensure_dirs()
    core_dll.write_bytes(b"4.1.6-RELEASE+731d7a2.20260918\x00")
    forge_fresh(mode)
    w.remote_mods = HID + list(CATALOG)
    json.dump(HID + CATALOG, open(HOME / ".cache/spt-mod-manager/catalog.json", "w"))
    for e_ in HID:
        stage_mod(e_, "1.0.0", folder=e_["title"].replace(" ", ""))
    save_meta(SPT / ".staged/client/HiddenDelta", {"title": "Hidden Delta", "version": "1.0.0", "link": HD["link"], "track_updates": True, "skip_version": "2.0.0"})
    w.installed_spt_ver = "SPT 4.1.6"
    w.forge_ids = {7311, 7312, 7314}  # what the app holds once the Forge has answered for this version
    DIALOGS.clear()
    w.load_installed_mods()


FORGE["ids"] = {"4.1.6": [7311, 7312, 7314]}  # the mods with a release that fits 4.1.6 (Gamma has none)
setup_hidden("ok")
check("before the Forge answers nothing is offered (they are hidden, not guessed)", w.update_info == {}, list(w.update_info))
check("...and the tooltip names them as not listed for this SPT", all(n in w.chip_updates.toolTip() for n in ("Hidden Alpha", "Hidden Beta", "Hidden Gamma")), w.chip_updates.toolTip())
check("the background lookup finishes", idle())
check("Alpha is now offered, at the Forge's newest compatible release (not the catalog's 3.0.0), with that release's link",
      w.update_info.get("Hidden Alpha", {}).get("latest") == "2.0.0" and w.update_info["Hidden Alpha"]["download_url"].endswith("/7311/slug/2.0.0"), w.update_info.get("Hidden Alpha"))
check("Beta (newest compatible is the installed one), Gamma (none) and Delta (user skipped it) are not offered", set(w.update_info) == {"Hidden Alpha"}, list(w.update_info))
check("the tooltip no longer blames Alpha on SPT but still names the others", "Hidden Alpha" not in w.chip_updates.toolTip() and all(n in w.chip_updates.toolTip() for n in ("Hidden Beta", "Hidden Gamma")), w.chip_updates.toolTip())
check("chip and Update All count what is really offered", w.chip_updates.text().strip() == "Updates 1" and w.btn_update_all.text() == "Update All (1)", (w.chip_updates.text(), w.btn_update_all.text()))
check("one request for all of them", (n_update_reqs(), n_version_reqs()) == (1, 0), REQS)
GOT = []
real_queue = w.start_dependency_queue_download
w.start_dependency_queue_download = lambda queue, target: GOT.append(queue)
w.update_all_mods()
check("Update All queues the 2.0.0 release of Alpha and nothing else", len(GOT) == 1 and [(q["title"], q["version"]) for q in GOT[0]] == [("Hidden Alpha", "2.0.0")] and GOT[0][0]["download_url"].endswith("/7311/slug/2.0.0"), GOT)
w.start_dependency_queue_download = real_queue
w.load_installed_mods()
check("a reload offers Alpha at once from the Forge's cached answer (no second round of requests)", set(w.update_info) == {"Hidden Alpha"} and (n_update_reqs(), n_version_reqs()) == (1, 0), (list(w.update_info), REQS))
alpha = next(m for m in w.all_installed_mods if m["name"] == "Hidden Alpha")
from spt_stash.ui.tabs import installed as installed_tab  # noqa: E402

installed_tab.skip_update_version(w, alpha)
metas_ = [load_mod_meta(i[0]) for i in alpha.get("client_items", [])]
check("skipping Alpha's offer works for a mod the offline rule hid, and remembers both releases",
      metas_ and metas_[0].get("skip_version") == "2.0.0" and metas_[0].get("skip_latest") == "3.0.0", metas_)
check("...and it is no longer offered", "Hidden Alpha" not in w.update_info, list(w.update_info))
setup_hidden("down")
idle()
check("with the Forge unreachable the hidden mods stay hidden and nothing breaks", w.update_info == {} and "Hidden Alpha" in w.chip_updates.toolTip(), (list(w.update_info), w.chip_updates.toolTip()))


def run_queue(do):
    FETCHED.clear()
    DIALOGS.clear()
    do()
    wait_for(lambda: any("/7311/" in u for u in FETCHED), 30)
    pump(4)
    return meta_of("client", "HiddenAlpha").get("version"), [d["text"][:90] for d in DIALOGS if "did not install" in d["title"] or "Different SPT" in d["title"]]


setup_hidden("ok")
idle()
got = run_queue(w.update_all_mods)
check("Update All really installs the compatible release of a mod the offline rule hid (it is not refused as 'listed for SPT 4.1.3')", got == ("2.0.0", []) and any(u.endswith("/7311/slug/2.0.0") for u in FETCHED), (got, FETCHED))
setup_hidden("ok")
idle()
w.forge_ids = None  # the Forge's mod list is not there (any more): the release the Forge picked is still honored
got = run_queue(w.update_all_mods)
check("...also when the Forge's mod list is unknown (a resolved update is never re-judged by the badge)", got == ("2.0.0", []), got)
setup_hidden("ok")
idle()
got = run_queue(lambda: w.start_dependency_queue_download([{"title": "Hidden Alpha", "download_url": HA["download_url"], "link": HA["link"]}], None))
check("a queued mod (preset or dependency) the Forge lists for 4.1.6 is not refused by its newest release's badge, and gets the compatible release", got == ("2.0.0", []) and any(u.endswith("/7311/slug/2.0.0") for u in FETCHED), (got, FETCHED))
setup_hidden("down")  # the Forge's mod list says Alpha has a release that fits, but the lookup of which one fails
idle()
FETCHED.clear()
DIALOGS.clear()
w.start_dependency_queue_download([{"title": "Hidden Alpha", "download_url": HA["download_url"], "link": HA["link"]}], None)
pump(5)
check("a queued mod whose release lookup fails is not downloaded at the catalog's newest release (the badge says it is for an older SPT)",
      not any("/7311/" in u for u in FETCHED) and meta_of("client", "HiddenAlpha").get("version") == "1.0.0", (FETCHED, meta_of("client", "HiddenAlpha").get("version")))
check("...and it is reported with the badge's reason", any("listed for" in d["text"] for d in DIALOGS), [d["title"] + ": " + d["text"][:100] for d in DIALOGS])
FORGE["mode"] = "ok"

# ================================================================================================
section("20e. The Browse card says which release you would get when it is not the one the page shows")
CA = entry(7331, "card-alpha", "Card Alpha", "3.0.0", "SPT 4.1.5")  # newest is badged 4.1.5; the Forge's newest for 4.1.6 is 2.0.0
CB = entry(7332, "card-beta", "Card Beta", "3.0.0", "SPT 4.1.6")  # badged for exactly the installed SPT: it fits, nothing to ask
CC = entry(7333, "card-gamma", "Card Gamma", "3.0.0", "SPT 4.1.5")  # the Forge's newest for 4.1.6 is the shown 3.0.0
FORGE["rel"].update({(7331, "4.1.6"): ["2.0.0", "1.0.0"], (7333, "4.1.6"): ["3.0.0"]})
FORGE["ids"] = {"4.1.6": [7331, 7332, 7333]}


def card_case(mode):
    forge_fresh(mode)
    go(2)
    w.remote_mods = [CA, CB, CC] + list(CATALOG)
    w.installed_spt_ver = "SPT 4.1.6"
    pick_spt("all")
    w.browse_search.setText("")  # so the next pick is a new selection (picking the same mod again redraws nothing)
    w.list_remote.clearSelection()
    pump(0.3)
    DIALOGS.clear()


def pick(title):
    w.browse_search.setText(title)
    pump(0.4)
    w.list_remote.setCurrentRow(0)
    pump(0.3)


def card():
    return plain(w.web_detail.toPlainText())


card_case("ok")
pick("Card Alpha")
check("the card is drawn at once, with the newest release", "v3.0.0" in card() and "SPT 4.1.5" in card(), card()[:160])
check("the lookup finishes", idle())
pump(0.5)
check("then it names the release you would get, and why", "For your SPT" in card() and "v2.0.0 is the newest release for SPT 4.1.6" in card() and "v3.0.0 is listed for SPT 4.1.5" in card(), card()[:400])
n = n_version_reqs()
pick("Card Beta")
idle()
check("a mod badged for exactly your SPT needs no lookup and no note", n_version_reqs() == n and "For your SPT" not in card(), (n_version_reqs(), n))
pick("Card Gamma")
idle()
pump(0.4)
check("when the newest release is the one that fits there is no note", n_version_reqs() == n + 1 and "For your SPT" not in card() and "Card Gamma" in card(), (n_version_reqs(), n, card()[:200]))
pick("Card Alpha")
pump(0.4)
check("selecting it again uses the answer already held (no second request)", n_version_reqs() == n + 1 and "For your SPT" in card(), (n_version_reqs(), n))
card_case("down")
pick("Card Alpha")
idle()
pump(0.4)
check("with the Forge down the card stays as it was, quietly", "For your SPT" not in card() and not DIALOGS and "Card Alpha" in card(), (card()[:200], DIALOGS))
card_case("ok")
FORGE["hold"] = True  # the answer for the first mod is still on its way when the user picks another
pick("Card Alpha")
pick("Card Beta")
FORGE["hold"] = False
idle()
pump(0.5)
check("a late answer for a mod you moved away from does not redraw the new page", "Card Beta" in card() and "For your SPT" not in card(), card()[:200])
w.browse_search.setText("")
FORGE["mode"] = "ok"

# ================================================================================================
section("20f. Check Updates reads the Forge's newest listing first (the catalog only knows what it last synced)")
from PySide6.QtCore import QThread, Signal  # noqa: E402

from spt_stash.ui.tabs import browse as browse_tab  # noqa: E402

SYNC = {"mode": "new", "hold": False, "created": []}
SS_OLD = entry(7341, "sync-seen", "Sync Seen", "1.0.0")  # what the catalog knew
SS_NEW = entry(7341, "sync-seen", "Sync Seen", "1.1.0")  # what the Forge has since


class FakeSync(QThread):
    fetched = Signal(list)
    page = Signal(list, object, int)
    waiting = Signal(int)
    error = Signal(str)

    def __init__(self, scope=None, parent=None):
        super().__init__(parent)
        self.force_refresh = False
        SYNC["created"].append(self)

    def run(self):
        while SYNC["hold"]:
            time.sleep(0.05)
        time.sleep(0.15)
        if SYNC["mode"] == "down":
            self.error.emit("Forge unreachable")
            return
        json.dump([SS_NEW] + CATALOG, open(paths.CATALOG_CACHE_FILE, "w"))  # the sync saves, then shows
        self.fetched.emit([SS_NEW] + CATALOG)


real_sync = browse_tab.CatalogThread
browse_tab.CatalogThread = FakeSync
reset_sandbox()
paths.ensure_dirs()
core_dll.write_bytes(b"4.1.6-RELEASE+731d7a2.20260918\x00")
forge_fresh("down")  # no Forge lookups here: the offline result is what is being tested
json.dump([SS_OLD] + CATALOG, open(HOME / ".cache/spt-mod-manager/catalog.json", "w"))
w.remote_mods = [SS_OLD] + list(CATALOG)
stage_mod(SS_OLD, "1.0.0", folder="SyncSeen")
w.installed_spt_ver = "SPT 4.1.6"
w.load_installed_mods()
pump(0.5)
TOASTS = []
w.toast.info = lambda m, *a, **k: TOASTS.append(m)
w.rss_thread = None
w.check_installed_mod_updates()
check("an ordinary re-check is instant and offline: nothing new, no sync", TOASTS[-1] == "All mods with a known version are up to date" and not SYNC["created"], (TOASTS, len(SYNC["created"])))
btn_ = w.btn_check_updates
check("with nothing running there is no activity shown", w.activity.isHidden() and btn_.isEnabled() and btn_.text() == "Check Updates", (w.activity.isHidden(), btn_.text()))
btn_.click()
check("a check shows as activity, and on the button", not w.activity.isHidden() and "Checking the Forge" in w.lbl_activity.text() and w.activity_bar.maximum() == 0 and not btn_.isEnabled() and btn_.text() == "Checking\u2026", (w.lbl_activity.text(), btn_.text()))
check("the Check Updates button starts a catalog sync and says so", len(SYNC["created"]) == 1 and TOASTS[-1] == "Checking the Forge for new releases...", (len(SYNC["created"]), TOASTS))
check("the sync finishes", wait_for(lambda: not SYNC["created"][0].isRunning(), 20))
pump(0.8)
check("the release the catalog had not seen is now offered, and it says so", list(w.update_info) == ["Sync Seen"] and TOASTS[-1] == "1 update(s) available", (list(w.update_info), TOASTS[-1]))
check("and the saved catalog has it", any(m["version"] == "1.1.0" for m in json.load(open(paths.CATALOG_CACHE_FILE)) if m["title"] == "Sync Seen"))
# a sync already running: no second thread (it would be destroyed while running), and the user is told
SYNC["hold"] = True
w.fetch_remote_mods()
n_ = len(SYNC["created"])
check("a sync the app started itself shows too", not w.activity.isHidden() and btn_.text() == "Checking\u2026", btn_.text())
btn_.click()
check("while the catalog is still loading no second sync starts", len(SYNC["created"]) == n_, (n_, len(SYNC["created"])))
w.tabs.setCurrentIndex(3)
check("the activity is visible from another tab", w.activity.isVisible())
w.tabs.setCurrentIndex(0)
w.rss_thread.page.emit([SS_OLD] + list(CATALOG), ({1, 2}, {3}), 12)
pump(0.1)
check("a list that loads page by page shows how far it is", w.lbl_activity.text() == "Loading mods: 3 of 12" and (w.activity_bar.value(), w.activity_bar.maximum()) == (3, 12), w.lbl_activity.text())
w.grab().save(str(OUT / "activity.png"))
w.rss_thread.waiting.emit(20)
pump(0.1)
check("a pause the Forge asked for is shown", "wait 20s" in w.lbl_activity.text() and w.activity_bar.maximum() == 0, w.lbl_activity.text())
SYNC["hold"] = False
wait_for(lambda: not w.rss_thread.isRunning(), 20)
pump(0.5)
check("when it is done the activity goes away and the button is back", w.activity.isHidden() and btn_.isEnabled() and btn_.text() == "Check Updates", btn_.text())
# the Forge is unreachable: say so, keep what the catalog knew
SYNC["mode"] = "down"
btn_.click()
wait_for(lambda: not w.rss_thread.isRunning(), 20)
pump(0.8)
check("a check that failed does not stay busy", w.activity.isHidden() and btn_.isEnabled())
check("with the Forge unreachable it says so and still reports what the catalog knew", TOASTS[-1].startswith("Couldn't reach the Forge, so this is what the catalog already knew. ") and "1 update(s) available" in TOASTS[-1], TOASTS[-1])
browse_tab.CatalogThread = real_sync
SYNC["mode"] = "new"

# ================================================================================================
section("21b. Toolbars, dropdowns and the profile selector")
from PySide6.QtCore import QItemSelectionModel  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtWidgets import QLayout, QStyledItemDelegate  # noqa: E402

from spt_stash.ui.theme import ACCENT, SURFACE, SURFACE_3  # noqa: E402

w.setMinimumSize(0, 0)  # a tiling window manager can make the window narrower than its minimum
w.centralWidget().setMinimumSize(0, 0)
if w.layout():
    w.layout().setSizeConstraint(QLayout.SetNoConstraint)
go(0)
for width_ in (1274, 1180):
    w.resize(width_, 760)
    pump(0.5)
    right_ = w.installed_search.mapTo(w, w.installed_search.rect().topRight()).x()
    chip_ = w.chip_all.mapTo(w, w.chip_all.rect().topLeft()).x()
    check(f"at {width_}px the Installed search field gives way to the filter chips instead of sitting under them", right_ < chip_ and w.installed_search.width() >= 100, (right_, chip_, w.installed_search.width()))
w.resize(1500, 760)
pump(0.5)
check("with room it is back at its full width", w.installed_search.width() == 320, w.installed_search.width())
check("every dropdown takes the stylesheet's item rules", all(isinstance(c.itemDelegate(), QStyledItemDelegate) for c in (w.combo_profile, w.combo_category, w.combo_sort)))
check("the dropdowns have a drawn arrow (so they look like dropdowns)", "combo-arrow.png" in w.styleSheet() and (paths.CACHE_DIR / "combo-arrow.png").is_file(), w.styleSheet().count("combo-arrow"))
go(2)
w.combo_sort.showPopup()
pump(0.4)
view_ = w.combo_sort.view()
check("its rows are not squished together the first time it opens (issue #36)", view_.visualRect(view_.model().index(1, 0)).top() - view_.visualRect(view_.model().index(0, 0)).top() >= 30)
idx_ = view_.model().index(1, 0)
view_.selectionModel().select(idx_, QItemSelectionModel.ClearAndSelect)
pump(0.3)
img_ = view_.window().grab().toImage()


def px_(row):
    r_ = view_.visualRect(view_.model().index(row, 0))
    c_ = view_.viewport().mapTo(view_.window(), r_.center())
    return img_.pixelColor(c_.x() + r_.width() // 2 - 6, c_.y()).name()  # the row's right edge: clear of its text


check("a dropdown list highlights its selected/hovered row, and only that row", px_(1) == QColor(SURFACE_3).name() and px_(3) == QColor(SURFACE).name(), (px_(1), px_(3)))
w.combo_sort.hidePopup()
pump(0.2)
check("the profile menu button says what it is", w.btn_profile_menu.text() == "Manage" and w.btn_profile_menu.menu() is not None, w.btn_profile_menu.text())
from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QFrame  # noqa: E402

sb_, lab_ = w.findChild(QFrame, "sidebar"), w.lbl_profile_spt
img_ = w.grab().toImage()
in_ = lab_.mapTo(w, QPoint(lab_.width() - 8, lab_.height() // 2))  # the label's right end: no text there
beside_ = sb_.mapTo(w, QPoint(sb_.width() - 4, lab_.mapTo(sb_, QPoint(0, lab_.height() // 2)).y()))  # the sidebar at the same height
check("the SPT version under the profile selector sits on the sidebar, not on a darker strip", img_.pixelColor(in_) == img_.pixelColor(beside_), (img_.pixelColor(in_).name(), img_.pixelColor(beside_).name()))
w.resize(1180, 760)
go(0)

# ================================================================================================
section("22. Issue #36: a slow Forge never freezes the window")

from PySide6.QtCore import QObject, QPoint, QPointF, QTimer, Slot  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QStyle  # noqa: E402

import spt_stash.staging.workers as _sw36  # noqa: E402
import spt_stash.ui.tabs.browse as browse36  # noqa: E402
from spt_stash.catalog import dependencies as deps36  # noqa: E402
from spt_stash.catalog import matching as matching36  # noqa: E402
from spt_stash.staging.metadata import save_mod_meta as save36  # noqa: E402

UI_THREAD = threading.get_ident()
NET = {"page": [], "dl": [], "on_ui": []}  # every request made, and those made on the UI thread
STALL_OK = 0.25  # seconds; a stubbed request takes 0.4, so a blocking one can't pass


class Stall:
    """The longest time the UI thread went without handling events inside a `with` block."""

    def __enter__(self):
        pump(0.05)
        self.worst, self.last = 0.0, time.monotonic()
        self.timer = QTimer()
        self.timer.timeout.connect(self.tick)
        self.timer.start(5)
        return self

    def tick(self):
        now = time.monotonic()
        self.worst, self.last = max(self.worst, now - self.last), now

    def __exit__(self, *a):
        app.processEvents()
        self.tick()
        self.timer.stop()


def net36(kind, url):
    NET[kind].append(url)
    if threading.get_ident() == UI_THREAD:
        NET["on_ui"].append(url)
    time.sleep(0.4)


def api36(path, timeout=10, tries=1):
    net36("page", path)
    if path.startswith("/mods/dependencies"):
        return {}
    if "/versions" in path:
        return [{"dependencies": [], "virus_total_links": []}]
    return {"description": "<h2>Why</h2><p>Told by the author.<img src='https://files.sp-mod.com/a.png'></p>", "license": {"name": "MIT"},
            "source_code_links": [{"url": "https://github.com/tester/mod"}], "owner": {"id": 77, "name": "tester"}}


class Download36(io.BytesIO):
    headers = {"Content-Disposition": 'filename="Mod36.zip"'}
    url = "https://files.example/Mod36.zip"


def download36(url, timeout=15, on_wait=None, **k):
    net36("dl", url)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z_:
        name_ = "Pick" + re.search(r"/download/(\d+)/", url).group(1)
        z_.writestr(f"BepInEx/plugins/{name_}/{name_}.dll", plugin_dll(f"com.test.{name_.lower()}", name_, "1.0.0"))
    return Download36(buf.getvalue())


_saved36 = (deps36.api_get, matching36.api_get, _sw36.urlopen_retry, browse36.fetch_mod_dependencies_sync, browse36.StageInstallDialog)
deps36.api_get, matching36.api_get, _sw36.urlopen_retry = api36, api36, download36
browse36.fetch_mod_dependencies_sync = deps36.fetch_mod_dependencies_sync


class Stage36:
    def __init__(self, *a, **k):
        pass

    def exec(self):
        return QDialog.Accepted


browse36.StageInstallDialog = Stage36
M36 = [entry(7600 + i, f"pick-{i:02d}", f"Pick Mod {i:02d}", "1.0.0") for i in range(60)]
for m_ in M36:
    m_["description"] = f"<div><img src='https://files.sp-mod.com/mods/x.png'/></div><h2>{m_['title']}</h2><p><a href='{m_['link']}'>Click here to open mod download page on sp-mod.com</a></p>"
reset_sandbox()
paths.ensure_dirs()
for i in range(80):  # as many installed mods as a real stash
    d_ = SPT / f".staged/client/Stashed{i:02d}"
    d_.mkdir(parents=True)
    (d_ / "x.dll").write_bytes(plugin_dll(f"com.s{i}", f"Stashed {i:02d}", "1.0.0"))
    save36(d_, {"title": f"Stashed {i:02d}", "version": "1.0.0", "link": f"https://sp-mod.com/mod/{8800 + i}/stashed", "author": "someone"})
    (SPT / "BepInEx/plugins" / d_.name).symlink_to(d_)
json.dump(M36 + CATALOG, open(paths.CATALOG_CACHE_FILE, "w"))
w.remote_mods = M36 + list(CATALOG)
w.set_installed_spt_ver(None, refresh=False)
pick_spt("all")
w.browse_search.setText("")
w.combo_sort.setCurrentIndex(0)
deps36._index_cache = (0.0, {})
w.load_installed_mods()
w.filter_remote_mods()
go(2)
lst, vp = w.list_remote, w.list_remote.viewport()


def click36(row):
    QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, lst.visualItemRect(lst.item(row)).center())


def sel36():
    return [i.data(Qt.UserRole)["title"] for i in lst.selectedItems()]


def settled(sec=1.6):
    pump(sec)


# --- clicking a mod
with Stall() as st:
    click36(1)
    app.processEvents()
    at_once = sel36()
    pump(2.0)
check("clicking a mod does not freeze the window (details slow)", st.worst < STALL_OK, f"{st.worst:.2f}s")
check("...the clicked mod is selected at once and its details do arrive", at_once == ["Pick Mod 01"] and "MIT" in w.web_detail.toPlainText() and "Told by the author." in w.web_detail.toPlainText(), (at_once, w.web_detail.toPlainText()[-120:]))
shot(w, "issue36_mod_page")
with Stall() as st:
    click36(3)
    settled()
check("another mod: no freeze", st.worst < STALL_OK, f"{st.worst:.2f}s")

# --- things that only repaint or show the page again
with Stall() as st:
    go(0)
    go(2)
check("leaving Browse and coming back does not freeze", st.worst < STALL_OK, f"{st.worst:.2f}s")
with Stall() as st:
    QTest.mouseClick(w.combo_sort, Qt.LeftButton)
    pump(0.4)
opened = w.combo_sort.view().isVisible()
shot(w.combo_sort.view().window(), "issue36_sort_popup")


def pitch36(combo):
    """Pixels between the first two rows of an open dropdown."""
    v = combo.view()
    return v.visualRect(v.model().index(1, 0)).top() - v.visualRect(v.model().index(0, 0)).top()


pitches = [pitch36(w.combo_sort)]
w.combo_sort.hidePopup()
QTest.mouseClick(w.combo_category, Qt.LeftButton)  # rows are only packed the first time a dropdown opens
pump(0.3)
pitches.append(pitch36(w.combo_category))
w.combo_category.hidePopup()
QTest.mouseClick(w.combo_sort, Qt.LeftButton)
pump(0.2)
check("a dropdown's rows are not squished together the first time it opens", min(pitches) >= 30, pitches)
with Stall() as st2:
    w.combo_sort.hidePopup()
    w.web_detail.viewport().repaint()
    pump(0.3)
check("the Sort dropdown opens and closes without a freeze", opened and max(st.worst, st2.worst) < STALL_OK, (opened, f"{st.worst:.2f}s {st2.worst:.2f}s"))


class Links(QObject):
    got = []

    @Slot(QUrl)
    def open(self, url):
        self.got.append((url.toString(), time.monotonic()))


links36 = Links()
QDesktopServices.setUrlHandler("https", links36, "open")
br = w.web_detail
pos = next((QPoint(x, y) for y in range(0, br.viewport().height(), 4) for x in range(0, 300, 6) if br.anchorAt(QPoint(x, y)).startswith("https://github.com/")), None)
t_ = time.monotonic()
if pos:
    QTest.mouseClick(br.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
    pump(0.3)
check("a click on the mod page link opens it right away", links36.got and links36.got[0][1] - t_ < STALL_OK, (pos, links36.got, f"{links36.got[0][1] - t_:.2f}s" if links36.got else ""))
QDesktopServices.unsetUrlHandler("https")

# --- hover and scrolling
hovered = []


class Spy(type(lst.itemDelegate())):
    def paint(self, p, o, i):
        if o.state & QStyle.State_MouseOver:
            hovered.append(i.row())
        super().paint(p, o, i)


_delegate = lst.itemDelegate()
spy = Spy(lst)
lst.setItemDelegate(spy)
pump(0.2)
seen_ = []
for r_ in (2, 5, 4):
    hovered.clear()
    QTest.mouseMove(vp, lst.visualItemRect(lst.item(r_)).center())
    pump(0.1)
    vp.repaint()
    seen_.append(sorted(set(hovered)))
check("the row under the mouse is the highlighted one", seen_ == [[2], [5], [4]], seen_)
lst.setItemDelegate(_delegate)
t_ = time.perf_counter()
for _ in range(10):
    vp.repaint()
ms = (time.perf_counter() - t_) * 100
print(f"   one repaint of the list: {ms:.1f} ms", flush=True)
check("one repaint of the list is cheap with 80 mods installed", ms < 25, f"{ms:.1f} ms")


def wheel36(steps):
    g = vp.mapToGlobal(QPoint(60, 60))
    for _ in range(abs(steps)):
        app.sendEvent(vp, QWheelEvent(QPointF(60, 60), QPointF(g), QPoint(0, 0), QPoint(0, 120 if steps > 0 else -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
        pump(0.02)


# --- installing: scroll meanwhile, keep the selection and the place in the list
bar = lst.verticalScrollBar()
wheel36(-3)
row_ = next(r for r in range(lst.count()) if lst.visualItemRect(lst.item(r)).top() > 80)
click36(row_)
settled()
pick_ = sel36()
DIALOGS.clear()
toasts = []
_succ = w.toast.success
w.toast.success = lambda m, *a, **k: toasts.append(m)
n_page = len(NET["page"])
with Stall() as st:
    QTest.mouseClick(w.btn_download_mod, Qt.LeftButton)
    pump(0.1)
    wheel36(-2)
    at_ = bar.value()
    done_ = wait_for(lambda: toasts, 20, 0.01)
    pump(0.3)
check("installing does not freeze the window", done_ and st.worst < STALL_OK, (done_, f"{st.worst:.2f}s", [d["text"][:80] for d in DIALOGS]))
check("the mod stays selected after installing, even when you scrolled meanwhile", sel36() == pick_ and w.btn_download_mod.text() == "Disable", (pick_, sel36(), w.btn_download_mod.text()))
check("and the list stays where you scrolled it", bar.value() == at_ and at_ > 0, (at_, bar.value()))
check("the install asks the Forge about the mod once, and once more to show it again", len(NET["page"]) - n_page <= 2, NET["page"][n_page:])

# --- installing one mod, then picking another before it is done
click36(row_ + 1)
settled()
first_ = sel36()
toasts.clear()
n_dl = len(NET["dl"])
QTest.mouseClick(w.btn_download_mod, Qt.LeftButton)
wait_for(lambda: len(NET["dl"]) > n_dl, 10, 0.01)
click36(row_ + 2)
pump(0.1)
second_ = sel36()
check("while one mod installs, another can be looked at but not installed on top of it", second_ != first_ and not w.btn_download_mod.isEnabled(), (first_, second_, w.btn_download_mod.text()))
w.start_mod_download()
wait_for(lambda: toasts, 20, 0.01)
pump(0.5)
check("the second one stays selected and installable", sel36() == second_ and w.btn_download_mod.isEnabled() and w.btn_download_mod.text() == "Install", (sel36(), w.btn_download_mod.text()))
check("the message names the mod that was installed; one download", toasts and first_[0] in toasts[0] and len(NET["dl"]) == n_dl + 1, (toasts, NET["dl"][n_dl:]))
w.toast.success = _succ

# --- a list rebuilt under the selection
w.browse_search.setText("pick")
pump(0.3)
check("a filter that still shows the selected mod keeps it selected", sel36() == second_, sel36())
w.browse_search.setText("filler")
pump(0.3)
check("a filter that hides it clears the selection and its Install button", sel36() == [] and not w.detail_action_card.isVisible() and not w.btn_download_mod.isEnabled(), sel36())
w.browse_search.setText("")
pump(0.3)

# --- the mod page: it fits, whatever the mod and the window
split_ = w.list_remote.parentWidget().parentWidget()
panel_ = w.web_detail


def page36(**kw):
    """Show a mod page as a click would, with the details already there."""
    mod_ = {**M36[1], "description": "<h2>T</h2><hr/><p>Bots that don't suck.</p><p><a href='https://sp-mod.com/mod/1/x'>Click here</a></p>",
            "fika_status": "Fika Compatible", "downloads": 1370307, "endorsements": 194, **kw}
    w.current_selected_remote_mod = mod_
    w.lbl_detail_title.setText(browse36._mod_header_html(mod_))
    panel_.setHtml(w.render_mod_detail_html(mod_))
    pump(0.1)
    return plain(panel_.toPlainText()), plain(w.lbl_detail_title.text())


LONG = "SAIN - Solarint's AI Modifications - Full AI Combat System Replacement And Then Some More Words To Wrap"
DEPS36 = [
    {"title": "BigBrain", "status": "ENABLED"},
    {"title": "Waypoints <b>& Navmesh</b>", "status": "MISSING"},
    {"title": "Some Library", "status": "STAGED_DISABLED"},
]
lst.scrollToTop()
click36(1)
settled(1.0)
page36(title="Short")
before_ = split_.sizes()
text_, head_ = page36(title=LONG, dependencies=DEPS36, fika_status="Fika Compatible", source_code="https://www.github.com/a/b", license="MIT", guid="me.sol.sain", virustotal="https://www.virustotal.com/x")
shot(w, "mod_page_full")
check("a long title wraps in the bar and does not take width from the list", split_.sizes() == before_ and w.lbl_detail_title.width() < w.detail_action_card.width(), (before_, split_.sizes()))
check("the summary is on the page, without the title or the download link again", "Bots that don't suck." in text_ and "SAIN" not in text_ and "Click here" not in text_, text_)
check("name, author and version are in the bar", "SAIN" in head_ and "by" in head_ and "v1.0.0" in head_, head_)
check("the tiles show short counts, the SPT version and Fika", all(t in text_ for t in ("1.4M", "194", "downloads", "SPT version", "Yes")), text_)
check("each required mod says what will happen", all(t in text_ for t in ("NEEDS 3 OTHER MODS", "Installed", "Missing, install adds it", "Turned off, install turns it on")), text_)
check("a mod's name is shown as text, not read as HTML", "<b>& Navmesh</b>" in panel_.toPlainText(), text_)
check("the scan link does not claim a result nobody read", "View scan" in text_ and "Clean" not in text_, text_)
page36(title=LONG, dependencies=DEPS36, fika_status="Unknown", guid="com.a.very.long.guid.with.many.parts.and.no.spaces.at.all.in.it", source_code="https://github.com/some-long-author-name/some-even-longer-repository-name-here")


def tiles_whole():
    """Each tile is its value over its label: more lines than that means a word was broken up."""
    blocks_, b_ = {}, panel_.document().begin()
    while b_.isValid():
        blocks_[plain(b_.text())] = b_.layout().lineCount()
        b_ = b_.next()
    counts_ = [n for t, n in blocks_.items() if t.endswith(("downloads", "endorsements", "SPT version", "works with Fika"))]
    return counts_ == [2, 2, 2, 2]


size0_, split0_, bar0_, bad_ = w.size(), split_.sizes(), w.lbl_detail_title.height(), []
for width_ in (1000, 1280, 1700, 1100):
    w.resize(width_, 760)
    pump(0.15)
    for share_ in (0.3, 0.5, 0.65, 0.9):  # the divider dragged about, without choosing the mod again
        total_ = sum(split_.sizes())
        split_.setSizes([int(total_ * share_), total_ - int(total_ * share_)])
        pump(0.1)
        lab_ = w.lbl_detail_title
        if panel_.horizontalScrollBar().maximum() > 1 or lab_.height() < lab_.heightForWidth(lab_.width()) or lab_.width() < 150 or not tiles_whole():
            bad_.append((width_, share_, panel_.viewport().width(), panel_.horizontalScrollBar().maximum(), lab_.height(), lab_.heightForWidth(lab_.width())))
        if share_ == 0.9 and width_ == 1000:
            shot(w, "mod_page_narrow")
check("nothing is cut off or scrolls sideways at any window size or divider position", not bad_, bad_)
w.resize(size0_)
split_.setSizes(split0_)
pump(0.2)
check("the bar shrinks back when there is room again", w.lbl_detail_title.height() == bar0_, (bar0_, w.lbl_detail_title.height()))
text_, _ = page36(title="Bare", description="", downloads=0, endorsements=0, spt_version="", fika_status="Unknown", version="")
check("a mod with nothing filled in still gives a tidy page", text_.count("Unknown") == 2 and "NEEDS" not in text_ and "DETAILS" not in text_, text_)
ver_ = w.installed_spt_ver
green_ = []
real_last_ = browse36.last_releases
for mine_, listed_, all_, older_ in (("SPT 4.1.6", "SPT 4.1.6", None, None), ("SPT 4.1.6", "SPT 4.1.7", ["4.1.6", "4.1.7"], None), ("SPT 4.1.6", "SPT 5.0.1", None, [{"version": "0.9.0"}]),
                                     ("SPT 4.1.6", "SPT 5.0.0", None, []), (None, "SPT 4.1.7", None, None)):
    w.installed_spt_ver = mine_
    browse36.last_releases = lambda *a, rel=older_: rel
    html_ = w.render_mod_detail_html({**M36[1], "fika_status": "", "spt_version": listed_, "spt_versions": all_})
    green_.append(("color:#4ade80" in html_, re.search(r">([\d.]+)<[^>]*>(?:<[^>]*>)*SPT version", html_).group(1)))
browse36.last_releases = real_last_
w.installed_spt_ver = ver_
check("the SPT tile shows your version in green when a release fits it, else the newest one's", green_ == [(True, "4.1.6")] * 3 + [(False, "5.0.0"), (False, "4.1.7")], green_)
click36(8)
settled()

# --- the Installed tab
go(0)
t_ = time.perf_counter()
w.load_installed_mods()
print(f"   reloading {len(w.all_installed_mods)} installed mods: {(time.perf_counter() - t_) * 1000:.0f} ms", flush=True)
picked = next(m for m in w.all_installed_mods if m["name"].startswith("Pick"))
cut_ = [(r_, c_, x.width(), x.height()) for r_ in range(w.table_mods.rowCount()) for c_ in range(w.table_mods.columnCount()) if (x := w.table_mods.cellWidget(r_, c_))
        and (x.height() < x.minimumSizeHint().height() or x.width() < x.minimumSizeHint().width())]
check("no cell in the Installed table is cut off", not cut_, cut_[:5])
with Stall() as st:
    installed_tab.show_installed_mod_detail(w, picked)
    pump(2.0)
check("opening an installed mod's details does not freeze", st.worst < STALL_OK, f"{st.worst:.2f}s")
check("...and the author's own description arrives, without pictures", "Told by the author." in w.installed_detail.toPlainText() and "<img" not in w.installed_detail.toHtml(), w.installed_detail.toPlainText())
shot(w._installed_detail_popup, "installed_details")
find36 = installed_tab.installed_entry
installed_tab.installed_entry = lambda meta, name: {
    **(find36(meta, name) or {}), "link": "https://sp-mod.com/mod/1/x",
    "description": "<h2>X</h2><p><b>Created by:</b> Y</p><hr/><p>Rare stock & more...</p><p><a href='https://sp-mod.com/mod/1/x'>Click here</a></p>",
}  # laid out like a real catalog entry
installed_tab.show_installed_mod_detail(w, picked)  # as first shown, before the full description arrives
installed_tab.installed_entry = find36
text_ = w.installed_detail.toPlainText()
check("the details popup shows the description without its HTML tags", "Rare stock & more..." in text_ and "<" not in text_ and "Click here" not in text_, text_)
w.web_detail.setHtml("<a href='https://sp-mod.com/'>link</a>")
cur_ = w.web_detail.textCursor()
cur_.setPosition(1)
check("a link in the details panel uses the app's accent color", cur_.charFormat().foreground().color().name() == ACCENT.lower(), cur_.charFormat().foreground().color().name())
check("...and its author link arrives", "/user/77/tester" in w.installed_detail.toHtml(), re.findall(r'href="([^"]+)"', w.installed_detail.toHtml()))
w._installed_detail_popup.hide()
OPENED.clear()
with Stall() as st:
    w.open_author_profile(picked)
    wait_for(lambda: OPENED, 5, 0.01)
check("the author link opens the profile without a freeze", st.worst < STALL_OK and OPENED == ["https://sp-mod.com/user/77/tester"], (f"{st.worst:.2f}s", OPENED))
live36 = SPT / "BepInEx/plugins" / picked["staged_path"].name
w.toggle_mod(picked)
pump(0.3)
check("(setup) disabled", not live36.exists())
again = next(m for m in w.all_installed_mods if m["name"] == picked["name"])
DIALOGS.clear()
with Stall() as st:
    w.toggle_mod(again)
    w.toggle_mod(again)  # an impatient second click
    wait_for(live36.is_symlink, 5, 0.01)
    pump(0.8)
check("enabling a mod does not freeze while its dependencies are read, and a second click does no harm", st.worst < STALL_OK and live36.is_symlink() and not DIALOGS, (f"{st.worst:.2f}s", live36.exists(), DIALOGS))
w.all_installed_mods = [m for m in w.all_installed_mods if m["name"].startswith("Pick")]
with Stall() as st:
    w.audit_installed_dependencies()
check("the dependency audit keeps the window alive", st.worst < STALL_OK, f"{st.worst:.2f}s")
check("no request of any kind was made on the UI thread", not NET["on_ui"], (len(NET["on_ui"]), NET["on_ui"][:3]))

(deps36.api_get, matching36.api_get, _sw36.urlopen_retry, browse36.fetch_mod_dependencies_sync, browse36.StageInstallDialog) = _saved36
w.load_installed_mods()
idle()

section("24. Browse by SPT version, from the Forge's API (issue #41)")
from spt_stash.catalog import workers as W41  # noqa: E402
from spt_stash.ui.theme import SUCCESS  # noqa: E402

go(2)
reset_sandbox()
paths.ensure_dirs()
FC.clear_cache()


def mod41(i, spt, updated, fav, end, cat="Weapons"):
    return {"id": i, "name": f"Mod {i:03d}", "detail_url": f"https://sp-mod.com/mod/{i}/m{i}", "teaser": "Tea & cake", "updated_at": updated, "published_at": f"2025-01-01T{i:04d}",
            "downloads": i, "favourites_count": fav, "endorsements_count": end, "owner": {"name": "maker"}, "category": {"title": cat}, "thumbnail": "",
            "versions": [{"version": "1.0.0", "link": f"https://sp-mod.com/mod/download/{i}/m{i}/1.0.0/1", "spt_version_constraint": spt}]}


# 4.1.6 has six mods; the ones for 4.0.13 and 3.11.4 were never asked for
NEW41 = [mod41(801, "4.1.6", "2026-01-06", 1, 9), mod41(802, "~4.1.0", "2026-01-01", 9, 1, "Tools"), mod41(803, "~5.0.0 || ~4.1.6", "2026-01-03", 5, 5), mod41(804, "4.1.6", "2026-01-02", 4, 4),
         mod41(805, "4.1.6", "2026-01-04", 3, 3), mod41(806, "4.1.6", "2026-01-05", 2, 2)]
OLD41 = [mod41(i, "~4.0.0", "2025-01-01", 0, 0) for i in range(601, 606)]
API41 = {"4.1.6": NEW41, "4.0.13": OLD41, "all": NEW41 + OLD41 + [mod41(500, "3.11.4", "2024-01-01", 0, 0)]}
GATE = {"hold": None, "down": False, "wait": 0, "urls": []}  # hold: the page number that does not arrive


def fake41(url, timeout=8, tries=1, on_wait=None, stop=None):
    GATE["urls"].append(url)
    if GATE["down"]:
        raise OSError("no route to host")
    page = int(re.search(r"[?&]page=(\d+)", url).group(1))
    while GATE["hold"] == page and "/mods?" in url and "fields=name" not in url:
        if GATE["wait"]:
            on_wait(GATE["wait"])
            GATE["wait"] = 0
        if stop and stop():
            raise InterruptedError
        time.sleep(0.02)
    if "/spt/versions" in url:
        rows_ = [{"version": v, "mod_count": 3} for v in ("4.0.13", "4.1.6", "5.0.1", "3.11.4")]
    elif "/mods?" in url:
        m = re.search(r"filter\[spt_version\]=~(\d+\.\d+)\.0", url)  # the whole line
        rows_ = sorted(API41[next(k for k in API41 if k.startswith(m.group(1) + ".")) if m else "all"], key=lambda x: x["updated_at"], reverse=True)
    else:
        raise OSError("not here")
    return FakeApi({"success": True, "data": rows_[(page - 1) * 2:page * 2], "meta": {"last_page": -(-len(rows_) // 2), "total": len(rows_)}})


def titles41():
    return [w.list_remote.item(i).data(Qt.UserRole)["title"] for i in range(w.list_remote.count())]


def nums(*n):
    return [f"Mod {i}" for i in n]


def settled():
    return wait_for(lambda: not w.rss_thread.isRunning(), 20) and (pump(0.4) or True)


settled()
real41, FC.urlopen_retry = FC.urlopen_retry, fake41
W41.PAGE_DELAY = 0
for f_ in ("catalog.json", "catalog_scopes.json", "spt_versions.json"):
    (paths.CACHE_DIR / f_).unlink(missing_ok=True)
w.remote_mods, w.forge_ids, w.previous_choice = [], None, None
w.browse_search.setText("")
w.combo_category.setCurrentIndex(0)
w.combo_sort.setCurrentIndex(0)
w.installed_spt_ver = "SPT 4.1.6"
cfg_ = CFGM.load_config()
cfg_.pop("browse_spt", None)
CFGM.save_config(cfg_)
browse_tab._fill_versions(w)
GATE["hold"] = 2
w.fetch_remote_mods()
check("#41 the very first load shows mods before it is done", wait_for(lambda: w.list_remote.count() == 2, 10), titles41())
banner = plain(w.lbl_load.text())
check("#41 ...says what it is doing and why it takes a while, with the Forge's own numbers", w.load_banner.isVisibleTo(w.tab_browse) and "Loading mods for SPT 4.1.6" in banner and "50 mods at a time" in banner and "50 requests a minute" in banner and "2 of 6 loaded" in banner, banner)
check("#41 ...and has no Cancel: there is no other list to go back to", not w.btn_cancel_load.isVisibleTo(w.load_banner))
GATE["hold"] = None
settled()
check("#41 then all six for your version are listed, newest first, and the message is gone", titles41() == nums(806, 805, 804, 803, 802, 801) and w.load_banner.isHidden(), titles41())
GATE["urls"].clear()
w.__dict__.pop("rss_thread")  # as at startup, where the list is loaded right after this
w.forge_ids = None
(paths.CACHE_DIR / "catalog_scopes.json").rename(paths.CACHE_DIR / "scopes.bak")
w.set_installed_spt_ver("SPT 4.1.6")
w.fetch_remote_mods()
w.set_installed_spt_ver("SPT 4.1.6")  # and again while it loads
settled()
pages_ = [u for u in GATE["urls"] if "/mods?" in u and "filter[spt_version]=~4.1.0" in u]
check("the list of your version is read once, not once more for its ids", len(pages_) == 3 and len(set(pages_)) == 3 and w.forge_ids == {801, 802, 803, 804, 805, 806}, (pages_, w.forge_ids))
(paths.CACHE_DIR / "scopes.bak").unlink()
check("#41 only your version was asked for", all("filter[spt_version]=~4.1.0" in u for u in GATE["urls"] if "/mods?" in u), GATE["urls"])
check("#41 the dropdown lists yours, then all, then the others newest first", [w.combo_version.itemText(i) for i in range(w.combo_version.count())] == ["My SPT (4.1.6)", "All versions (bigger download)", "SPT 5.0.1", "SPT 4.0.13", "SPT 3.11.4"], [w.combo_version.itemText(i) for i in range(w.combo_version.count())])
SORTS = {"Newest": (806, 805, 804, 803, 802, 801), "Recently Updated": (801, 806, 805, 803, 804, 802), "Most Downloaded": (806, 805, 804, 803, 802, 801),
         "Most Favorited": (802, 803, 804, 805, 806, 801), "Most Endorsed": (801, 803, 804, 805, 806, 802)}
for name_, want_ in SORTS.items():
    w.combo_sort.setCurrentText(f"Sort: {name_}")
    check(f"#41 Sort: {name_}", titles41() == nums(*want_), titles41())
w.combo_sort.setCurrentIndex(0)
w.combo_category.setCurrentText("Tools")
check("#41 categories are real", titles41() == nums(802), titles41())
w.combo_category.setCurrentIndex(0)
w.list_remote.setCurrentRow(3)  # listed for 5.0 and 4.1
pump(0.2)
page_ = w.web_detail.toHtml()
check("#41 the page of a mod for two SPT majors shows yours, in green, and its summary reads right", "4.1.6 SPT version" in plain(w.web_detail.toPlainText()) and SUCCESS.lower() in page_.lower() and "Tea & cake" in w.web_detail.toPlainText(), plain(w.web_detail.toPlainText()))
shot(w, "issue41_mine")

GATE["hold"], GATE["wait"], GATE["urls"] = 2, 20, []
pick_spt("4.0.13")
check("#41 another version does not start with the mods of yours", titles41() == [] and "Getting the mods for SPT 4.0.13" in plain(w.web_detail.toPlainText()), (titles41(), plain(w.web_detail.toPlainText())))
check("#41 another version: its own mods only, as they arrive", wait_for(lambda: titles41() and set(titles41()) <= set(nums(*range(601, 606))), 10), titles41())
check("#41 when the Forge asks to slow down it says so", wait_for(lambda: "asked us to slow down" in w.lbl_load.text() and "20s" in w.lbl_load.text(), 10), w.lbl_load.text())
check("#41 the message takes a strip, not half the window, and the page of a mod that is not listed here is gone", w.load_banner.height() < 90 and "Tea & cake" not in w.web_detail.toPlainText(), (w.load_banner.height(), plain(w.web_detail.toPlainText())))
check("#41 Cancel is offered", w.btn_cancel_load.isVisibleTo(w.load_banner))
shot(w, "issue41_loading")
w.btn_cancel_load.click()
GATE["hold"] = None
settled()
check("#41 Cancel goes back to your version, whole", w.combo_version.currentData() == "" and titles41() == nums(806, 805, 804, 803, 802, 801) and w.load_banner.isHidden(), (w.combo_version.currentText(), titles41()))
check("#41 ...and the half list was not saved", W41.scope_ids("4.0.13") is None and not any("Mod 60" in m["title"] for m in json.load(open(paths.CATALOG_CACHE_FILE))))
pick_spt("4.0.13")
settled()
check("#41 loaded in full", titles41() == nums(605, 604, 603, 602, 601), titles41())
GATE["down"] = True
pick_spt("")
check("#41 switching back is instant", len(titles41()) == 6, titles41())
settled()
check("#41 with the Forge down the saved list stays, and it says why", len(titles41()) == 6 and "Couldn't refresh the mod list" in w.lbl_load.text() and "saved earlier" in w.lbl_load.text(), w.lbl_load.text())
pick_spt("4.0.13")
check("#41 a version loaded before needs no connection", len(titles41()) == 5, titles41())
settled()
GATE["down"] = False
pick_spt("all")
settled()
check("#41 All versions has everything, the oldest ones too", len(titles41()) == 12 and "Mod 500" in titles41(), titles41())
for v_ in ("", "4.0.13", "all", "", "4.0.13"):  # faster than any of them can load
    pick_spt(v_)
settled()
check("#41 switching quickly ends on the last one", len(titles41()) == 5 and w.combo_version.currentData() == "4.0.13", titles41())
check("#41 the choice is remembered in the profile", CFGM.load_config().get("browse_spt") == "4.0.13" and json.load(open(paths.CONFIG_FILE))["profiles"][CFGM.active_profile_name()]["browse_spt"] == "4.0.13")
check("#41 an install is still judged against your own SPT, not the listed one", w.forge_ids == {801, 802, 803, 804, 805, 806} or w.forge_ids is not None and 601 not in w.forge_ids, w.forge_ids)
API41["4.1.6"] = NEW41 + [mod41(807, "4.1.6", "2026-03-01", 0, 0)]
w.installed_spt_ver = None
pick_spt("")
settled()
w.set_installed_spt_ver("SPT 4.1.6")
settled()
check("#41 a new mod turns up with the next look at the Forge", titles41()[0] == "Mod 807", titles41())
w.set_installed_spt_ver(None)
check("#41 with your version unknown the newest one is listed and named", w.combo_version.currentText() == "Newest SPT (5.0.1), yours is unknown", w.combo_version.currentText())
settled()
w.set_installed_spt_ver("SPT 4.1.6")
settled()

# Mods listed for another patch of the same line
two41 = mod41(903, "~5.1.0", "2026-01-05", 0, 0)  # its newest release is for 5.1, the one before for 5.0.0
two41["versions"][0]["version"] = "2.0.0"
two41["versions"].append({"version": "1.0.0", "link": "https://sp-mod.com/mod/download/903/m903/1.0.0/1", "spt_version_constraint": "5.0.0"})
API41["5.0.1"] = [mod41(901, "~5.0.0", "2026-01-01", 0, 0), mod41(902, "5.0.0", "2026-01-09", 0, 0), two41]
RELS41 = {(903, "5.0.0"): ["1.0.0"]}


def forge_near(url, **kw):
    m = re.search(r"/mod/(\d+)/versions\?filter\[spt_version\]=([\d.]+)", url)
    if not m:
        return fake41(url, **kw)
    GATE["urls"].append(url)
    rows_ = [{"version": v, "link": f"https://sp-mod.com/mod/download/{m.group(1)}/m/{v}"} for v in RELS41.get((int(m.group(1)), m.group(2)), [])]
    return FakeApi({"success": True, "data": rows_, "meta": {"last_page": 1, "total": len(rows_)}})


def labels41():
    return [w.list_remote.item(i).data(Qt.UserRole + 1) for i in range(w.list_remote.count())]


FC.urlopen_retry = forge_near
W41._write_json(W41._versions_file(), ["5.1.0", "5.0.1", "5.0.0", "4.1.6", "4.0.13", "3.11.4"])
reset_sandbox()
paths.ensure_dirs()
core_dll.write_bytes(b"5.0.1-RELEASE+731d7a2.20260918\x00")
GATE["hold"] = 2
w.set_installed_spt_ver("SPT 5.0.1")
pick_spt("")
may_ = "Marked for 5.0.0, may work"
check("near: they are labeled from the first page on, also one whose newest release is for 5.1", wait_for(lambda: titles41() == nums(803, 903, 902), 10) and labels41() == [None, may_, may_], (titles41(), labels41()))
GATE["hold"] = None
settled()
check("near: mods for 5.0.0 are listed on 5.0.1, after the ones marked for it, and say so", titles41() == nums(901, 903, 902) and labels41() == [None, may_, may_], (titles41(), labels41()))
check("near: those rows are taller, for the extra line", w.list_remote.sizeHintForRow(1) > w.list_remote.sizeHintForRow(0))
check("near: they don't count as fitting", w.forge_ids == {901}, w.forge_ids)
go(2)
w.list_remote.setCurrentRow(0)
pump(0.3)
check("near: a mod marked for yours keeps its plain Install", w.btn_download_mod.text() == "Install" and "hasn't marked" not in w.web_detail.toPlainText(), w.btn_download_mod.text())
w.list_remote.setCurrentRow(1)
pump(0.6)
idle()
check("near: the page explains it and the button says Install anyway", w.btn_download_mod.text() == "Install anyway" and "hasn't marked this for SPT 5.0.1, only for 5.0.0" in plain(w.web_detail.toPlainText()), (w.btn_download_mod.text(), plain(w.web_detail.toPlainText())))
shot(w, "near_list")
ANSWER["question"], ANSWER["seq"] = QMessageBox.No, []
FETCHED.clear()
DIALOGS.clear()
w.start_mod_download()
idle()
pump(0.4)
check("near: it asks first, and No installs nothing", any("Different SPT" in d["title"] for d in DIALOGS) and not FETCHED and w.btn_download_mod.text() == "Install anyway", ([d["title"] for d in DIALOGS], FETCHED))
ANSWER["question"] = QMessageBox.Yes
w.start_mod_download()
wait_for(lambda: FETCHED, 20)
check("near: Yes takes the release for 5.0.0, not the newest one, which is for 5.1", FETCHED == ["https://sp-mod.com/mod/download/903/m/1.0.0"], FETCHED)
pump(1.5)
RELS41[(902, "5.0.1")] = ["1.0.0"]  # an older release than the list shows does fit
w.list_remote.setCurrentRow(2)
check("near: the last one starts as Install anyway", w.btn_download_mod.text() == "Install anyway", w.btn_download_mod.text())
pump(0.6)
idle()
pump(0.2)
check("near: once the Forge names a release for yours it is a plain Install", w.btn_download_mod.text() == "Install" and "hasn't marked" not in w.web_detail.toPlainText(), w.btn_download_mod.text())
pick_spt("5.0.0")
settled()
check("near: in the list for 5.0.0 they are ordinary rows", set(titles41()) == set(nums(901, 902, 903)) and labels41() == [None] * 3, (titles41(), labels41()))
pick_spt("")
settled()
w.browse_search.setText("nothing like this")
check("no results: the list says so instead of staying blank", w.no_match.isVisibleTo(w.tab_browse) and not w.list_remote.isVisibleTo(w.tab_browse) and w.lbl_no_match.text() == 'No mods match "nothing like this" for SPT 5.0.1.', w.lbl_no_match.text())
pump(0.3)
shot(w, "no_results")
w.btn_all_versions.click()
settled()
check("no results: the button searches every version, where it is not offered again", w.combo_version.currentData() == "all" and w.no_match.isVisibleTo(w.tab_browse) and not w.btn_all_versions.isVisibleTo(w.no_match), w.lbl_no_match.text())
w.browse_search.setText("")
check("no results: clearing the search brings the list back", w.list_remote.isVisibleTo(w.tab_browse) and not w.no_match.isVisibleTo(w.tab_browse) and titles41())
pick_spt("")
settled()
FC.clear_cache()
for i_, folder_ in ((901, "MarkedMod"), (902, "NearMod")):
    stage_mod({"title": f"Mod {i_}", "link": f"https://sp-mod.com/mod/{i_}/m{i_}"}, "1.0.0", folder=folder_)
w.load_installed_mods()
go(0)
pump(0.5)
pills_ = {n_["name"]: name_cell_pills(n_["name"]) for n_ in w.all_installed_mods}
check("near: an installed mod that isn't marked for your SPT has a badge, the other has none", any("For 5.0.0" in p for n_, p in pills_.items() if "902" in n_ or "Near" in n_) and not any("For 5.0.0" in p for n_, p in pills_.items() if "901" in n_ or "Marked" in n_), pills_)
shot(w, "near_installed")
held_ = paths.STAGED_CLIENT / ".MarkedMod.gameroot/BepInEx/patchers"
held_.mkdir(parents=True)
(held_ / "Extra.dll").write_bytes(b"MZ")
n_mods = len(w.all_installed_mods)
w.load_installed_mods()
pump(0.3)
pills_ = {n_["name"]: name_cell_pills(n_["name"]) for n_ in w.all_installed_mods}
check("game files: the mod that ships them has a badge, and its record isn't listed as a mod", len(w.all_installed_mods) == n_mods and sum("Game files" in p for p in pills_.values()) == 1, pills_)
shot(w, "game_files")
ANSWER["question"], ANSWER["seq"] = None, []
reset_sandbox()
paths.ensure_dirs()
core_dll.write_bytes(b"4.1.6-RELEASE+731d7a2.20260918\x00")
w.set_installed_spt_ver("SPT 4.1.6")
settled()
FC.urlopen_retry = real41

# ================================================================================================
section("25. Browse: pick several mods and download them together")


def bulk_mod(i, **kw):
    return {"title": f"Bulk {i}", "link": f"https://sp-mod.com/mod/{i}/bulk-{i}", "download_url": f"https://sp-mod.com/mod/download/{i}/bulk-{i}/1.0.0", "creator": "Someone", "version": "1.0.0",
            "spt_version": "SPT 4.1.6", "spt_versions": ["4.1.6"], "spt_all": ["4.1.6"], "category": "QoL", "downloads": 1, "date": f"2026-01-{i - 1000:02d}", "author_url": "", "description": "<p>x</p>", **kw}


BULK = [bulk_mod(i) for i in range(1001, 1007)] + [bulk_mod(1007, spt_version="SPT 4.1.5", spt_versions=["4.1.5"], spt_all=["4.1.5"])]
BULKREQ, BULKDL, BULKBAD = [], [], set()


def bulk_api(url, **kw):
    import urllib.parse

    BULKREQ.append(url)
    if "/mods/dependencies?" not in url:
        raise OSError("not in this test")
    if FORGE.get("nodeps"):
        raise OSError("down")
    asked_ = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["mods"].split(",")
    dep_ = {"id": 1099, "name": "Bulk Lib", "slug": "bulk-lib", "dependencies": [], "latest_compatible_version": {"version": "3.0.0", "link": "https://sp-mod.com/mod/download/1099/bulk-lib/3.0.0"}}
    return FakeApi({"success": True, "data": {p: [dep_] if p.startswith("1001:") else [] for p in asked_}})


def bulk_download(url, timeout=10, tries=1, on_wait=None, stop=None):
    import zipfile as zf_

    i = url.split("/download/")[1].split("/")[0]
    BULKDL.append(int(i))
    if int(i) in BULKBAD:
        raise OSError("refused")
    buf = io.BytesIO()
    with zf_.ZipFile(buf, "w") as z_:
        z_.writestr(f"SPT_Runtime/user/mods/Bulk{i}/a.dll" if i == "1002" else f"BepInEx/plugins/Bulk{i}/Bulk{i}.dll", b"MZ")
    res = FakeDownload.__new__(FakeDownload)
    res.url, res._b, res.headers = url, io.BytesIO(buf.getvalue()), {"Content-Disposition": f'attachment; filename="bulk{i}.zip"'}
    return res


def ticked():
    return sorted(i.data(Qt.UserRole)["title"] for i in w.list_remote.selectedItems())


def bulk_reset():
    reset_sandbox()
    paths.ensure_dirs()
    DIALOGS.clear()
    toasts.clear()
    BULKREQ.clear()
    BULKDL.clear()
    BULKBAD.clear()
    FC.clear_cache()
    deps36._index_cache = (0.0, {})
    w.load_installed_mods()
    w.remote_mods, w.near_ids = list(BULK), {1007}
    w.forge_ids = w.scope_ids = {1001, 1002, 1003, 1004, 1005, 1006}
    w.first_load = False
    w.filter_remote_mods()


def bulk_wait():
    return wait_for(lambda: not w.dep_bulk and not w.installing, 60)


saved25 = (FC.urlopen_retry, SW.urlopen_retry, deps36.api_get, w.toast.success, w.toast.info)
FC.urlopen_retry, SW.urlopen_retry, deps36.api_get = bulk_api, bulk_download, FC.api_get
w.toast.success = w.toast.info = lambda m, *a, **k: toasts.append(m)
w.__dict__.pop("start_dependency_queue_download", None)
ANSWER["question"], ANSWER["seq"] = None, []
w.installed_spt_ver = "SPT 4.1.6"
w.combo_version.blockSignals(True)
w.combo_version.setCurrentIndex(0)
w.combo_version.blockSignals(False)
go(2)
w.browse_search.setText("")
bulk_reset()
check("several: the download buttons only show while selecting", w.btn_pick.isVisibleTo(w.tab_browse) and not w.btn_pick_stash.isVisibleTo(w.tab_browse))
w.btn_pick.click()
stage_mod(BULK[4], "1.0.0", folder="Bulk1005")  # already in the stash
deps36._index_cache = (0.0, {})
w.list_remote.item(5).setSelected(True)
w.list_remote.item(4).setSelected(True)
pump(0.6)
check("several: clicks tick mods and ask the Forge nothing", len(ticked()) == 2 and not BULKREQ and w.lbl_picked.text() == "2 selected", (ticked(), BULKREQ))
w.browse_search.setText("1003")
pump(0.5)
w.list_remote.item(0).setSelected(True)
w.browse_search.setText("")
pump(0.5)
check("several: the selection stays while searching", w.lbl_picked.text() == "3 selected" and len(ticked()) == 3, (w.lbl_picked.text(), ticked()))
w.btn_pick_none.click()
w.btn_pick_all.click()
check("several: Select all leaves out what is in the stash and what isn't marked for this SPT", ticked() == ["Bulk 1001", "Bulk 1002", "Bulk 1003", "Bulk 1004", "Bulk 1006"], ticked())
shot(w, "browse_several")
ANSWER["question"] = QMessageBox.No
w.btn_pick_stash.click()
check("several: it asks first", wait_for(lambda: DIALOGS, 10) and "5 mods" in DIALOGS[-1]["text"] and "Bulk Lib" in DIALOGS[-1]["text"], DIALOGS)
pump(0.3)
check("several: No downloads nothing and keeps the selection", not BULKDL and len(w.picked) == 5 and w.btn_pick_stash.isEnabled() and not w.installing, (BULKDL, len(w.picked), w.installing))
ANSWER["question"] = None
BULKREQ.clear()
w.btn_pick_stash.click()
wait_for(lambda: w.dep_bulk, 10)
check("several: Stop shows and the profile can't be switched while it runs", w.btn_pick_stop.isVisibleTo(w.tab_browse) and not w.btn_pick_stash.isVisibleTo(w.tab_browse) and w._profile_switch_blocker() is not None)
bulk_wait()
live_ = lambda n: (paths.CLIENT_MODS_DIR / n).exists() or (paths.SERVER_MODS_DIR / n).exists()  # noqa: E731
staged_ = lambda n: (paths.STAGED_CLIENT / n).exists() or (paths.STAGED_SERVER / n).exists()  # noqa: E731
all25 = [f"Bulk{i}" for i in (1001, 1002, 1003, 1004, 1006, 1099)]
check("several: Download only puts all of them and what they need in the stash, turned off", all(staged_(n) and not live_(n) for n in all25), [(n, staged_(n), live_(n)) for n in all25])
check("several: one request to the API for all of them, and each file once", len(BULKREQ) == 1 and sorted(BULKDL) == [1001, 1002, 1003, 1004, 1006, 1099], (BULKREQ, BULKDL))
check("several: nothing is left selected, and it says they are off", not w.picked and "turned off" in toasts[-1], (list(w.picked), toasts))

bulk_reset()
BULKBAD.add(1003)
w.btn_pick_all.click()
w.btn_pick_enable.click()
wait_for(lambda: w.dep_bulk, 10)
bulk_wait()
check("several: Download and enable turns them on", all(live_(f"Bulk{i}") for i in (1001, 1002, 1004, 1005, 1006, 1099)))
check("several: one that fails is named, the rest go on, and it stays selected", "Bulk 1003" in DIALOGS[-1]["text"] and "6 of 7" in DIALOGS[-1]["text"] and ticked() == ["Bulk 1003"], (DIALOGS[-1], ticked()))

bulk_reset()
BULKBAD.update(range(1001, 1100))
FORGE["nodeps"] = True
w.btn_pick_all.click()
w.btn_pick_stash.click()
wait_for(lambda: w.dep_bulk, 10)
bulk_wait()
check("several: without an answer about dependencies it says so", any("didn't say what they need" in d["text"] for d in DIALOGS), DIALOGS)
check("several: three failed downloads in a row stop it", len(BULKDL) == 3 and "3 more were not tried" in DIALOGS[-1]["text"] and len(w.picked) == 6, (BULKDL, DIALOGS[-1]))

bulk_reset()
FORGE["nodeps"] = False
w.btn_pick_all.click()
w.btn_pick_stash.click()
wait_for(lambda: BULKDL, 10)
w.btn_pick_stop.click()
bulk_wait()
check("several: Stop ends it after the current mod", len(BULKDL) == 1 and "Stopped. 1 of 7" in toasts[-1], (BULKDL, toasts))
w.btn_pick.click()
check("several: Done goes back to opening one mod at a time", not w.btn_pick_stash.isVisibleTo(w.tab_browse) and not w.list_remote.selectedItems())
w.list_remote.setCurrentRow(0)
check("...and a click opens it again", w.detail_action_card.isVisibleTo(w.tab_browse))
w.list_remote.clearSelection()
FC.urlopen_retry, SW.urlopen_retry, deps36.api_get, w.toast.success, w.toast.info = saved25
reset_sandbox()
paths.ensure_dirs()
core_dll.write_bytes(b"4.1.6-RELEASE+731d7a2.20260918\x00")
w.load_installed_mods()

# ================================================================================================
section("26. Export mods as .zip and drop them back in")
import zipfile as zf26  # noqa: E402

go(0)
NAS = OUT / "nas"
NAS.mkdir(exist_ok=True)
for n_ in ("ExpOne", "ExpTwo"):
    stage_mod({"title": n_, "link": "", "creator": "Ann"}, "1.2.0", folder=n_)
w.load_installed_mods()
w.deselect_all_installed_mods()
check("export: the button needs a selection", not w.btn_bulk_export.isEnabled())
w.select_all_installed_mods()
w.update_bulk_actions_bar()
pump(0.2)
shot(w, "export_bar")
real_dir, toast26 = QFileDialog.getExistingDirectory, w.toast.success
QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: str(NAS))
toasts26, DIALOGS[:] = [], []
w.toast.success = lambda m, *a, **k: toasts26.append(m)
n26 = len(w.all_installed_mods)
w.btn_bulk_export.click()
check("export: it can be stopped, and the profile can't be switched meanwhile", w.btn_bulk_export.text() == "Stop Export")
wait_for(lambda: w.export_thread is None, 60)
zips = sorted(NAS.rglob("*.zip"))
check("export: one .zip per mod, in a folder with the profile's name", len(zips) == n26 and {z.parent.name for z in zips} == {CFGM.active_profile_name()} and not DIALOGS, (zips, DIALOGS, n26))
check("export: says where they are and the button is back", toasts26 and str(NAS) in toasts26[-1] and w.btn_bulk_export.text() == "Export Zips", toasts26)
check("export: the details are in it", any(json.loads(zf26.ZipFile(z).read("spt-stash.json"))["parts"].get("client/ExpOne", {}).get("title") == "ExpOne" for z in zips))
check("export: the folder is remembered", CFGM.load_config().get("export_dir") == str(NAS))
QFileDialog.getExistingDirectory, w.toast.success = real_dir, toast26
stage_mod({"title": "ExpForge", "link": "https://sp-mod.com/mod/2601/expforge"}, "1.0.0", folder="ExpForge")
w.load_installed_mods()
w.deselect_all_installed_mods()
w.selected_mod_keys = {m["name"] for m in w.all_installed_mods if "ExpForge" in m["name"]}
w.update_bulk_actions_bar()
QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: str(OUT / "nas2"))
import spt_stash.staging.needs as EX26  # noqa: E402

real_fetch26 = EX26.fetch_dependencies_of


def down26(*a, **k):
    raise OSError("down")


EX26.fetch_dependencies_of = down26
w.btn_bulk_export.click()
wait_for(lambda: w.export_thread is None, 60)
check("export: says when the Forge couldn't name the dependencies", DIALOGS and "didn't say what 1 of them need" in DIALOGS[-1]["text"], DIALOGS)
ASKED26 = []


def up26(pairs, spt, tries=1):
    ASKED26.append(list(pairs))
    return {p: [{"title": "Lib", "link": "https://sp-mod.com/mod/7/lib"}] for p in pairs if p[0] == 2601}


EX26.fetch_dependencies_of = up26
stage_mod({"title": "ExpGone", "link": "https://sp-mod.com/mod/2602/expgone"}, "1.0.0", folder="ExpGone")
w.installed_spt_ver = "SPT 4.1.6"
EX26.fetch_dependencies_of, NEEDS26 = down26, installed_tab.fetch_needs
installed_tab.fetch_needs = lambda *a: (time.sleep(0.5), down26([], ""))
installed_tab.remember_needs(w)
check("info: the sidebar says it is being saved, and to keep the app open", w.lbl_info.isVisibleTo(w) and "Keep Stash open" in w.lbl_info.text() and w.activity.isVisibleTo(w) and "what your mods need" in w.lbl_activity.text(), (w.lbl_info.text(), w.lbl_activity.text()))
shot(w, "info_wait")
wait_for(lambda: not w.needs_running, 20)
pump(0.2)
check("info: says so when it didn't work", "Couldn't get" in w.lbl_info.text() and not w.activity.isVisibleTo(w), w.lbl_info.text())
installed_tab.fetch_needs, EX26.fetch_dependencies_of = NEEDS26, up26
ASKED26.clear()
links26, installed_tab.has_links = installed_tab.has_links, lambda scope: False
for _ in range(3):
    installed_tab.remember_needs(w)
    wait_for(lambda: not w.needs_running, 20)
    pump(0.2)
check("info: never says saved when the list with the source links didn't load", "source links aren't saved" in w.lbl_info.text(), w.lbl_info.text())
shot(w, "info_links")
installed_tab.has_links = lambda scope: True
installed_tab.remember_needs(w)
check("info: then that it is saved, and which mods the Forge knows nothing of", "is saved" in w.lbl_info.text() and "ExpGone" in w.lbl_info.toolTip() and not w.activity.isVisibleTo(w), (w.lbl_info.text(), w.lbl_info.toolTip()))
shot(w, "info_saved")
installed_tab.has_links = links26
check("needs: saved in the stash with one request, and nothing is asked twice", len(ASKED26) == 1 and load_mod_meta(paths.STAGED_CLIENT / "ExpForge")["forge"]["dependencies"] == [{"title": "Lib", "link": "https://sp-mod.com/mod/7/lib"}], ASKED26)
m26 = load_mod_meta(paths.STAGED_CLIENT / "ExpForge")
m26["forge"].update(source_code="https://github.com/a/b?x=1&y=2", license="MIT")
save_mod_meta(paths.STAGED_CLIENT / "ExpForge", m26)
shown26 = installed_tab._render_installed_detail_html(w, {"name": "ExpForge", "staged_path": paths.STAGED_CLIENT / "ExpForge"}, None, "")
for entry26, text26, url26 in (({"source_code": "https://github.com/a/b"}, "Source Code", "https://github.com/a/b"), ({}, "Forge Page", "https://sp-mod.com/mod/9/x")):
    OPENED.clear()
    w.current_selected_remote_mod = {"title": "X", "link": "https://sp-mod.com/mod/9/x", **entry26}
    w.open_mod_in_browser()
    check(f"browse: {text26} is what the page button opens", OPENED == [url26], OPENED)
w.current_selected_remote_mod = None
OPENED.clear()
w.open_mod_web({"name": "ExpForge", "staged_path": paths.STAGED_CLIENT / "ExpForge"})
check("installed: the page button opens the source code, not the Forge", OPENED == ["https://github.com/a/b?x=1&y=2"] and ">Source Code</a>" in shown26, OPENED)
check("details: the saved source link and license show without the Forge", "github.com/a/b?x=1&amp;y=2</a>" in shown26 and "MIT" in shown26, shown26)
real_sync26, SYNC26, live26 = installed_tab.fetch_mod_dependencies_sync, [], paths.CLIENT_MODS_DIR / "ExpForge"
installed_tab.fetch_mod_dependencies_sync = lambda *a, **k: SYNC26.append(a) or []
for _ in range(2):
    w.toggle_mod(next(m for m in w.all_installed_mods if m["name"] == "ExpForge"))
    SYNC26.append(live26.is_symlink())
    pump(0.3)
check("turning a mod on uses the dependencies saved with it, without asking the Forge", SYNC26 == [False, True], SYNC26)
installed_tab.fetch_mod_dependencies_sync = real_sync26
ABOUT26, real_about26 = [], installed_tab.fetch_about


def about26(link, tries=1, timeout=10):
    ABOUT26.append(link)
    if link.endswith("/2602"):
        raise urllib.error.HTTPError(link, 404, "Not Found", {}, None)
    return {"about": "<p>Press F7 <script>x</script>to open it</p>"}


installed_tab.fetch_about = about26
installed_tab.remember_needs(w)
pump(0.3)
check("descriptions: nothing is asked unless you choose to", not ABOUT26, ABOUT26)
w.load_installed_mods()
w.select_all_installed_mods()
DIALOGS.clear()
ANSWER["seq"] = [QMessageBox.No]
w.act_about.trigger()
pump(0.3)
check("descriptions: says how long it takes, and No asks nothing", DIALOGS and "one at a time" in DIALOGS[-1]["text"] and not ABOUT26 and not w.about_queue, (DIALOGS, ABOUT26))
BUSY26 = []


def busy26(link, tries=1, timeout=10):
    BUSY26.append(link)
    raise OSError("The Forge asked us to wait about 60 minutes.")


installed_tab.fetch_about = busy26
w.act_about.trigger()
wait_for(lambda: not w.about_queue, 20)
pump(1.0)
check("descriptions: a pause stops it at once, the other mods are not tried", len(BUSY26) == 1 and not w.dl_frame.isVisible(), BUSY26)
installed_tab.fetch_about = about26
w.act_about.trigger()
wait_for(lambda: not w.about_queue, 40)
pump(0.3)
got26 = load_mod_meta(paths.STAGED_CLIENT / "ExpForge")["forge"]
check("descriptions: saved next to the dependencies, and a mod that left the Forge doesn't stop it", "Press F7" in got26["about"] and got26["dependencies"] and any(u.endswith("/2602") for u in ABOUT26), (got26, ABOUT26))
n26 = len(ABOUT26)
installed_tab.show_installed_mod_detail(w, {"name": "ExpForge", "staged_path": paths.STAGED_CLIENT / "ExpForge"})
pump(0.5)
check("descriptions: the saved one shows without asking, cleaned again", "Press F7" in w.installed_detail.toPlainText() and "<script" not in w._detail_body and len(ABOUT26) == n26, (w._detail_body, ABOUT26))
w._installed_detail_popup.hide()
installed_tab.fetch_about = real_about26
DIALOGS.clear()
EX26.fetch_dependencies_of = down26  # the Forge is gone: an export still has them
DIALOGS.clear()
w.btn_bulk_export.click()
wait_for(lambda: w.export_thread is None, 60)
z26 = next((OUT / "nas2").rglob("ExpForge*.zip"))
f26 = json.loads(zf26.ZipFile(z26).read("spt-stash.json"))["forge"]
check("needs: they are in a .zip made without the Forge, which only warns about the mod the Forge never knew", len(DIALOGS) == 1 and "what 1 of them need" in DIALOGS[0]["text"] and f26["dependencies"][0]["title"] == "Lib" and f26["source_code"].startswith("https://github.com/a/b") and "Press F7" in f26["about"], DIALOGS)
EX26.fetch_dependencies_of = real_fetch26
QFileDialog.getExistingDirectory = real_dir
DIALOGS.clear()
reset_sandbox()
paths.ensure_dirs()
w.load_installed_mods()
go(3)


class Drop26:
    def __init__(self, files):
        self.files = files

    def mimeData(self):
        return self

    def urls(self):
        from PySide6.QtCore import QUrl

        return [QUrl.fromLocalFile(str(f)) for f in self.files]


bad26 = OUT / "broken.zip"
bad26.write_bytes(b"not a zip")
two26 = [z for z in zips if z.name.startswith("Exp")]
w._on_install_drop(Drop26([two26[0], bad26, two26[1]]))
check("drop: several archives are waiting", "and 2 more" in w.lbl_install_file.text(), w.lbl_install_file.text())
DIALOGS.clear()
w.btn_install_archive.click()
wait_for(lambda: DIALOGS, 60)
pump(0.3)
got26 = {m["name"] for m in w.all_installed_mods}
check("drop: all good ones are installed with their own name, and one message names the bad one", {"ExpOne", "ExpTwo"} <= got26 and len(DIALOGS) == 1 and "broken.zip" in DIALOGS[0]["text"], (got26, DIALOGS))
w.clear_local_install()
DIALOGS.clear()
w._on_install_drop(Drop26([two26[0]]))
w.btn_install_archive.click()
wait_for(lambda: DIALOGS, 60)
reset_drop = len(w.all_installed_mods)
w._on_install_drop(Drop26([two26[0].parent]))
check("drop: a whole folder", "more" in w.lbl_install_file.text() and len(w.more_archives) == n26 - 1, (w.lbl_install_file.text(), n26))
w.clear_local_install()
check("drop: a single one still says what it installed", len(DIALOGS) == 1 and "ExpOne" in DIALOGS[0]["text"], DIALOGS)
DIALOGS.clear()
reset_sandbox()
paths.ensure_dirs()
w.load_installed_mods()

# ================================================================================================
section("27. Check for missing files and download again")
REQ27, DL27, TREE27 = [], [], {}


def api27(url, **kw):
    REQ27.append(url)
    if "/mods?filter[id]=" in url:
        ids_ = [int(i) for i in url.split("filter[id]=")[1].split("&")[0].split(",")]
        data_ = [{"id": i, "versions": [{"id": i, "version": "1.0.0", "link": f"https://sp-mod.com/mod/download/{i}/m/1.0.0", "content_length": 2048,
                  "builds": [{"spt_version_constraint": "~5.0.0", "link": f"https://sp-mod.com/mod/download/{i}/m/1.0.0/5"}, {"spt_version_constraint": "~4.1.0", "link": f"https://sp-mod.com/mod/download/{i}/m/1.0.0/4"}]}]} for i in ids_]
        return FakeApi({"success": True, "data": data_})
    if "/file-tree" in url:
        return FakeApi({"success": True, "data": {"files": TREE27[int(url.split("/mod/")[1].split("/")[0])]}})
    raise OSError("not in this test")


def dl27(url, timeout=10, tries=1, on_wait=None, stop=None):
    DL27.append(url)
    i = url.split("/download/")[1].split("/")[0]
    buf = io.BytesIO()
    with zf26.ZipFile(buf, "w") as z_:
        for f_ in TREE27[int(i)]:
            z_.writestr(f_, b"MZ new")
    res = FakeDownload.__new__(FakeDownload)
    res.url, res._b, res.headers = url, io.BytesIO(buf.getvalue()), {"Content-Disposition": f'attachment; filename="m{i}.zip"'}
    return res


saved27 = (FC.urlopen_retry, SW.urlopen_retry, w.toast.success)
FC.urlopen_retry, SW.urlopen_retry = api27, dl27
toasts27 = []
w.toast.success = lambda m, *a, **k: toasts27.append(m)
TREE27.update({2701: ["BepInEx/plugins/Whole/Whole.dll"], 2702: ["BepInEx/plugins/Part/Part.dll", "BepInEx/patchers/PartPatch.dll", "README.md"]})
(paths.CACHE_DIR / "file_lists.json").unlink(missing_ok=True)
w.installed_spt_ver = "SPT 4.1.6"
for i_, n_ in ((2701, "Whole"), (2702, "Part")):
    stage_mod({"title": n_, "link": f"https://sp-mod.com/mod/{i_}/m"}, "1.0.0", folder=n_)
(paths.CLIENT_MODS_DIR / "Part").unlink()  # turned off
go(0)
w.load_installed_mods()
w.select_all_installed_mods()
w.update_bulk_actions_bar()
DIALOGS.clear()
ANSWER["question"], ANSWER["seq"] = QMessageBox.No, []
w.act_check_files.trigger()
check("files: the check ends with a question", wait_for(lambda: DIALOGS, 20), DIALOGS)
pump(0.3)
check("files: only the mod that lacks one is named, and a read-me doesn't count", "1 missing files: Part" in DIALOGS[-1]["text"] and w.missing_files == {"Part": ["BepInEx/patchers/PartPatch.dll"]}, (DIALOGS, w.missing_files))
check("files: one request for both mods and one list each", len(REQ27) == 3, REQ27)
check("files: it has a badge", any("Missing files" in p for p in name_cell_pills("Part")) and not any("Missing files" in p for p in name_cell_pills("Whole")))
shot(w, "missing_files")
DIALOGS.clear()
ANSWER["question"] = QMessageBox.Yes
w.act_check_files.trigger()
wait_for(lambda: w.dep_bulk, 20)
wait_for(lambda: not w.dep_bulk and not w.installing, 40)
pump(0.3)
check("again: only that mod is downloaded, in the build for this SPT", DL27 == ["https://sp-mod.com/mod/download/2702/m/1.0.0/4"], DL27)
check("again: the file is kept, the mod stays off, and nothing went into the game", (paths.STAGED_CLIENT / ".Part.gameroot/BepInEx/patchers/PartPatch.dll").is_file() and not (paths.CLIENT_MODS_DIR / "Part").exists() and not (SPT / "BepInEx/patchers/PartPatch.dll").exists())
check("again: the badge is gone and it says so", not w.missing_files and toasts27[-1:] == ["Downloaded again"] and not any("Missing files" in p for p in name_cell_pills("Part")), (w.missing_files, toasts27))
ANSWER["question"] = None
FC.urlopen_retry, SW.urlopen_retry, w.toast.success = saved27
(paths.CACHE_DIR / "file_lists.json").unlink(missing_ok=True)
DIALOGS.clear()
reset_sandbox()
paths.ensure_dirs()
w.load_installed_mods()

# ================================================================================================
section("28. A pause to stay under the Forge's limit is shown")
import spt_stash.catalog.http as H28  # noqa: E402

kept28 = dict(H28._memory)
H28._memory.clear()
w.show_pause()
check("pause: nothing is shown without one", w.lbl_pause.isHidden(), w.lbl_pause.text())
H28._waits[threading.get_ident()] = (time.time() + 25, time.time() - 3)
check("pause: waiting longer than usual shows in the sidebar by itself", wait_for(lambda: "to stay under the Forge's limit" in w.lbl_pause.text(), 5) and not w.lbl_pause.isHidden(), w.lbl_pause.text())
shot(w, "pause")
H28._waits.clear()
check("pause: and goes away", wait_for(lambda: w.lbl_pause.isHidden(), 5), w.lbl_pause.text())
H28._memory.update(kept28)

stage_mod({"title": "AudOne", "link": "https://sp-mod.com/mod/2801/a"}, "1.0.0", folder="AudOne")
stage_mod({"title": "AudTwo", "link": "https://sp-mod.com/mod/2802/b"}, "1.0.0", folder="AudTwo")
w.load_installed_mods()
real28, installed_tab.fetch_dependencies_of = installed_tab.fetch_dependencies_of, lambda pairs, spt, **k: {p: [] for p in pairs if p[0] == 2801}
DIALOGS.clear()
w.installed_spt_ver = "SPT 4.1.6"
w.audit_installed_dependencies()
pump(0.3)
said28 = next((d["text"] for d in DIALOGS if d["title"] == "Dependencies Saved"), "")
check("audit: what it learned is saved", load_mod_meta(paths.STAGED_CLIENT / "AudOne").get("forge", {}).get("dependencies") == [])
check("audit: says which mods have nothing saved", "AudTwo" in said28 and "AudOne" not in said28, DIALOGS)
installed_tab.fetch_dependencies_of = real28
DIALOGS.clear()
reset_sandbox()
paths.ensure_dirs()
w.load_installed_mods()

# ================================================================================================
section("20b. Closing the window with Forge requests in flight does not hang or abort")
forge_fresh("ok")
FORGE["ids"]["4.1.6"] = list(range(1, 101))  # 50 pages
FORGE["delay"] = 0.5  # every request takes half a second and ignores `stop`, like a slow socket
w.installed_spt_ver = None
w.set_installed_spt_ver("SPT 4.1.6", refresh=False)
wait_for(lambda: REQS, 10)
check("a slow multi-page lookup is in flight", bool(REQS) and bool(w.forge_threads), (REQS, w.forge_threads))
t_ = time.time()
w.closeEvent(QCloseEvent())
took = time.time() - t_
check("closing stops it between pages (after the request in progress): quick, thread finished on its own, no walk through 50 pages", took < 1.5 and not any(t.isRunning() for t in list(w.forge_threads)) and len(REQS) <= 2, (took, len(REQS)))
forge_fresh("ok")
FORGE["delay"] = 6  # one request stuck far beyond the closing budget
w.installed_spt_ver = None
w.set_installed_spt_ver("SPT 4.1.6", refresh=False)
wait_for(lambda: REQS, 10)
t_ = time.time()
w.closeEvent(QCloseEvent())
took = time.time() - t_
check("a stuck request is cut off after the short budget instead of destroying a running thread", took < 4 and not any(t.isRunning() for t in list(w.forge_threads)), took)
FORGE["delay"] = 0
FORGE["hold"] = False

# ================================================================================================
section("Summary")
failed = [n for n, ok in RESULTS if not ok]
print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed", flush=True)
for n in failed:
    print("  FAILED:", n, flush=True)
json.dump({"passed": len(RESULTS) - len(failed), "total": len(RESULTS), "failed": failed}, open(OUT / "summary.json", "w"))
sys.stdout.flush()
os._exit(1 if failed else 0)
