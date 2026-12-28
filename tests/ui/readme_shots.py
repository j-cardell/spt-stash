"""Take the README screenshots (Installed, Presets, Browse, Install and Performance). Run it with tests/ui/readme_shots.sh.

Uses made-up mods (real Forge names, fake authors and files) in a throwaway sandbox, so no one's own mod list
ends up in the repo. Shots go to docs/screenshots/.

Two things are stand-ins because the container has no GPU or MangoHud: the Performance tab's GPU line and its
"installed tools" check. The CPU line is whatever the machine running this reports.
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
(SPT / "SPT_Runtime/SPTarkov.Server.Core.dll").write_bytes(b"\x004.1.6-RELEASE+731d7a2.20260918\x00")
V5 = Path("/spt5")  # a second install, so the profile dropdown has something to switch to
(V5 / "SPT_Runtime").mkdir(parents=True, exist_ok=True)
(V5 / "SPT_Runtime/SPTarkov.Server.Core.dll").write_bytes(b"\x005.0.0-RELEASE+abc1234.20270101\x00")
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
# Browse: real Forge mods (public listing data, no images offline). The second is badged for 4.1.5 but the Forge lists an
# older release that fits 4.1.6, which the card says.
BROWSE = [
    ("Questing Bots", "DanW", "1.2.0", "SPT 4.1.7", 458291, 56, "Bots", "<p>You're no longer the only PMC running around placing markers and collecting quest items. The bots have transcended and are coming for you...</p>"),
    ("Headshot Damage Redirection", "AntiGravPilot", "1.9.0", "SPT 4.1.5", 5300, 22, "Gameplay", "Survive headshots by redirecting damage to other body parts. Fully configurable split ratios, thresholds, and RNG options."),
    ("L115", "_niceguy", "0.0.3", "SPT 4.1.6", 424, 7, "Weapons", "L115 AWM addon"),
    ("Manimal's Mask Maintenance", "Manimal1920", "1.0.0", "SPT 4.1.6", 371, 12, "Quality of Life", "Keep your masks and visors in shape."),
    ("Skeleton Key", "inmortuae", "1.2.1", "SPT 4.1.6", 334, 3, "Items", "A key that opens everything."),
    ("Cultist Circle Valuator", "DanW", "1.0.1", "SPT 4.1.6", 278, 6, "Quality of Life", "Shows what a cultist circle sacrifice is worth."),
    ("Better tactical devices handling", "dmnv", "1.1.0", "SPT 4.1.6", 721, 15, "Gameplay", "Smoother handling of lasers and flashlights."),
    ("BetterFlashbang", "Moonlight Yuki", "1.0.0", "SPT 4.1.6", 493, 8, "Gameplay", "Flashbangs that behave."),
    ("Welcome Gifts", "inmortuae", "4.3.3", "SPT 4.1.6", 504, 3, "Items", "A little something at the start of a wipe."),
]
BROWSE_IDS = set()
for j, (title, author, ver, spt, dl, en, cat, desc) in enumerate(BROWSE):
    mid = 300 + j
    BROWSE_IDS.add(mid)
    catalog.insert(j, {"title": title, "link": f"https://sp-mod.com/mod/{mid}/{title.lower().replace(' ', '-')}", "download_url": "",
                       "creator": author, "version": ver, "spt_version": spt, "image_url": "", "downloads": dl, "endorsements": en,
                       "category": cat, "description": desc, "date": ""})
catalog[0].update(  # the page that is open in the shot, with the start of its author's description
    spt_versions=["4.1.6", "4.1.7"], fika_status="Compatible", source_code="https://github.com/dwesterwick/SPTQuestingBots", about="""<h4>Questing System</h4>
<p>Instead of simply patrolling their spawn areas, bots will now move around the map to perform randomly-selected quest objectives. By default this system is only active for PMC's and player Scavs, but it can be enabled for normal Scavs and bosses if you want an extra challenge.</p>
<p>After spawning (regardless of when this occurs during the raid), bots will immediately begin questing, and there are only a few conditions that will cause them to stop questing:</p>
<ul><li>They got stuck too many times</li><li>Their health is too low and they're unable to heal</li><li>They're over-encumbered</li><li>They're trying to extract (using SAIN)</li></ul>""")
BROWSE_IDS |= {100 + i for i in range(len(MODS))}
json.dump(catalog, open(HOME / ".cache/spt-mod-manager/catalog.json", "w"))
json.dump({"spt_path": str(SPT), "staged_dir": str(SPT / ".staged"), "server_script": str(SPT / "SPT_Runtime/SPT.Server.Linux"),
           "launcher_script": str(SPT / "SPT_Runtime/SPT.Launcher.Linux"), "check_app_updates": False, "enable_mangohud": True,
           "enable_fsr4": True, "enable_dxvk_async": True, "enable_cpu_pinning": True, "enable_nvidia_opts": False,
           "enable_gamemode": True, "server_cpu_cores": "0-7", "client_cpu_cores": "8-31"},
          open(HOME / ".config/spt-mod-manager/config.json", "w"))
FX.mkdir(exist_ok=True)
from spt_stash import config as profiles  # noqa: E402

profiles.rename_profile("Default", "SPT 4")
profiles.add_profile("SPT 5", V5)
# presets (per profile; this is the first profile, whose presets live in the plain presets folder)
INSTALLED_MODS = [(t, f, a, v) for t, f, a, v, _c, _n in MODS]
MISSING_MOD = ("Arma Zoom", "ArmaZoom", "zolispt", "1.0.0")  # in the preset, not installed: shows as Missing
for name, desc, picked in (("Full setup", "Everything I play with.", INSTALLED_MODS[:4] + [MISSING_MOD] + INSTALLED_MODS[4:]),
                           ("Lean", "Just the essentials for a quick raid.", INSTALLED_MODS[:8])):
    mods = [{"name": f, "title": t, "author": a, "version": v, "type": "Client", "link": link(900 + k, t)} for k, (t, f, a, v) in enumerate(picked)]
    d = profiles.presets_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.json").write_text(json.dumps({"name": name, "description": desc, "spt_version": "SPT 4.1.6",
                                                "created_at": "2026-12-10 20:15:00", "mods": mods}, indent=2))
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


def snap(name):
    w.combo_profile.clearFocus()  # offscreen, the first widget holds the focus ring
    pump(0.2)
    w.grab().save(str(OUT / name))


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


from spt_stash.ui.tabs import performance as perf_tab  # noqa: E402

perf_tab.detect_gpu_hardware = lambda: {"vendor": "AMD", "name": "AMD Radeon Graphics (16GB VRAM)"}  # the container has no GPU
perf_tab.audit_system_dependencies = lambda: {"mangohud": True, "taskset": True, "vulkan": True, "gamemode": True}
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
snap("installed_mods.png")
w.resize(1282, 720)
w.nav_buttons[1].click()
pump(0.8)
w.list_presets.setCurrentRow(0)
pump(0.8)
snap("presets.png")
from spt_stash.ui.tabs import browse as browse_tab  # noqa: E402

browse_tab.last_releases = lambda mod_id, ver: None if mod_id != 301 else [{"version": "1.8.0", "link": "https://sp-mod.com/mod/download/301/headshot-damage-redirection/1.8.0"}]
browse_tab.fetch_mod_dependencies_sync = lambda mod: [{"title": t, "link": "", "status": "ENABLED", "path": None, "installed": True} for t in ("BigBrain", "Waypoints - Expanded Navmesh")]
w.remote_mods = json.load(open(HOME / ".cache/spt-mod-manager/catalog.json"))
w.forge_ids = BROWSE_IDS  # what the Forge says fits 4.1.6
w.nav_buttons[2].click()
pump(0.8)
w.load_banner.hide()  # there is no Forge to load from in here
w.browse_search.setText("")
w.filter_remote_mods()
pump(1.0)
w.list_remote.setCurrentRow(0)
pump(2.0)
snap("browse_forge.png")
w.resize(1433, 720)
w.nav_buttons[3].click()
pump(0.5)
w.set_install_archive(FX / "Lots-of-Loot-2.4.2.zip")
pump(0.5)
snap("install_archive.png")
w.resize(1282, 720)
w.nav_buttons[4].click()
pump(0.8)
snap("linux_performance.png")
print("done")
os._exit(0)
