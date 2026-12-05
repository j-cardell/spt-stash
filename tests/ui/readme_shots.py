"""Take the README screenshots of the Installed and Install tabs. Run it with tests/ui/readme_shots.sh.

Uses made-up mods (real Forge names, fake authors and files) in a throwaway sandbox, so no one's own mod list
ends up in the repo. Shots go to docs/screenshots/.
"""

import json
import os
import sys
import time
import zipfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.dont_write_bytecode = True
sys.path.insert(0, "/repo")

HOME, SPT, OUT, FX = Path.home(), Path("/spt"), Path("/out"), Path("/tmp/shots_fx")

# (title, folder, author, version, category, newer release on the Forge or None)
MODS = [
    ("SAIN - Solarint's AI Modifications", "SAIN", "Solarint", "4.5.0", "Gameplay", "4.5.1"),
    ("BigBrain", "BigBrain", "DrakiaXYZ", "1.5.0", "Library", None),
    ("Waypoints - Expanded Navmesh", "Waypoints", "DrakiaXYZ", "1.9.0", "Gameplay", None),
    ("Dynamic Maps", "mpstark-dynamicmaps", "mpstark", "1.3.0", "UI", "1.3.1"),
    ("Tactical Selector", "Pappy-TacticalSelector", "Pappy", "1.2.1", "UI", None),
    ("Amand's Graphics", "AmandsGraphics", "Amands2Mello", "1.8.0", "Visual", None),
    ("Amand's Sense - Updated", "AmandsSense", "DrakiaXYZ", "3.1.0", "UI", "3.2.0"),
    ("Better Keys NG", "BetterKeys", "Katrin0522", "2.0.1", "Quality of Life", None),
    ("Auto Corpse Search", "AutoCorpseSearch", "maschine", "1.4.0", "Quality of Life", None),
    ("Armbands For All", "ArmbandsForAll", "acidphantasm", "1.1.0", "Items", None),
    ("Lots of Loot", "LotsOfLoot", "Skwizzy", "2.4.2", "Loot", None),
    ("Project Fika", "Fika.Core", "Lacyway", "1.0.0", "Multiplayer", None),
    ("Adaptive Bot Culling", "AdaptiveBotCulling", "Hysocs", "1.2.0", "Performance", None),
    ("Armor Class Icon", "ArmorClassIcon", "xvotex", "1.0.3", "UI", None),
]


def ser(s):
    b = s.encode()
    return bytes([len(b)]) + b


def dll(guid, name, ver):
    return b"MZ\x90\x00" + b"\x00" * 16 + b"\x01\x00" + ser(guid) + ser(name) + ser(ver) + b"\x00" * 40


def link(i, title):
    return f"https://sp-mod.com/mod/{100 + i}/{title.lower().replace(' ', '-')}"


catalog = []
for d in (HOME / ".config/spt-mod-manager", HOME / ".cache/spt-mod-manager"):
    d.mkdir(parents=True, exist_ok=True)
for sub in ("BepInEx/plugins", "SPT_Runtime/user/mods", ".staged/client", ".staged/server"):
    (SPT / sub).mkdir(parents=True, exist_ok=True)
for i, (title, folder, author, ver, cat, newer) in enumerate(MODS):
    staged = SPT / ".staged/client" / folder
    staged.mkdir(exist_ok=True)
    (staged / f"{folder}.dll").write_bytes(dll(f"com.{folder.lower()}", title, ver))
    meta = {"name": folder, "title": title, "link": link(i, title), "author": author, "version": ver, "image_url": "",
            "category": cat, "description": "", "fika_status": ["Compatible", "Unknown", "Issues"][i % 3], "source": "catalog"}
    (staged / ".meta.json").write_text(json.dumps(meta))
    target = SPT / "BepInEx/plugins" / folder
    if not target.is_symlink():
        target.symlink_to(os.path.relpath(staged, target.parent))
    catalog.append({"title": title, "link": link(i, title), "download_url": "", "creator": author, "version": newer or ver,
                    "spt_version": "SPT 4.1.6", "image_url": "", "downloads": 1000 + i, "endorsements": i, "category": cat,
                    "description": "", "date": ""})
json.dump(catalog, open(HOME / ".cache/spt-mod-manager/catalog.json", "w"))
(HOME / ".cache/spt-mod-manager/catalog.full").touch()
json.dump({"spt_path": str(SPT), "staged_dir": str(SPT / ".staged"), "server_script": str(SPT / "SPT_Runtime/SPT.Server.Linux"),
           "launcher_script": str(SPT / "SPT_Runtime/SPT.Launcher.Linux"), "check_app_updates": False, "enable_cpu_pinning": False},
          open(HOME / ".config/spt-mod-manager/config.json", "w"))
FX.mkdir(exist_ok=True)
with zipfile.ZipFile(FX / "Lots-of-Loot-2.4.2.zip", "w") as z:
    z.writestr("BepInEx/plugins/LotsOfLoot/LotsOfLoot.dll", dll("com.lol", "Lots of Loot", "2.4.2") + b"\x00" * 60000)

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
from spt_stash import paths  # noqa: E402
from spt_stash.config import load_config  # noqa: E402

cfg = load_config()
paths.apply_spt_root(cfg["spt_path"], cfg["staged_dir"])
paths.ensure_dirs()
from spt_stash.ui import main_window as mw  # noqa: E402


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


w = mw.SPTModManagerWindow()
w.resize(1282, 720)
w.show()
pump(1.5)
w.dep_issues = {"Tactical Selector": {"missing": [{"title": "UI Fixes", "link": link(98, "UI Fixes")}], "disabled": [], "ignored": []},
                "Project Fika": {"missing": [], "disabled": [], "ignored": [{"kind": "missing", "dep": {"title": "Fika Server", "link": link(99, "Fika Server")}}]}}
w.load_installed_mods()
pump(1.5)
w.resize(1282, 940)  # tall enough that every row, and the Needs pills, are in the shot
w.nav_buttons[0].click()
pump(0.8)
w.grab().save(str(OUT / "installed_mods.png"))
w.resize(1433, 720)
w.nav_buttons[3].click()
pump(0.5)
w.set_install_archive(FX / "Lots-of-Loot-2.4.2.zip")
pump(0.5)
w.grab().save(str(OUT / "install_archive.png"))
print("done")
os._exit(0)
