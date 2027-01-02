# <img src="docs/spt_stash_icon.png" width="34" height="34" valign="middle" alt="SPT Stash"> SPT Stash

> **Native Linux mod manager and performance suite for Single-Player Tarkov (SPT)**

[![CI & Security Audit](https://github.com/j-cardell/spt-stash/actions/workflows/ci.yml/badge.svg)](https://github.com/j-cardell/spt-stash/actions/workflows/ci.yml)
[![Build & Release AppImage](https://github.com/j-cardell/spt-stash/actions/workflows/appimage.yml/badge.svg)](https://github.com/j-cardell/spt-stash/actions/workflows/appimage.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**SPT Stash** is a desktop app for running Single-Player Tarkov on Linux and Steam Deck. It manages your mods with symlinks, browses and installs from the [sp-mod.com Forge](https://sp-mod.com), starts and stops the SPT server, launches the game, and applies Linux performance tuning when you do.

---

## Features

- **Symlink staging**: every mod lives once in `.staged/`. Enabling or disabling a mod adds or removes a relative symlink in `BepInEx/plugins` or `user/mods`, so it is instant and nothing is copied or re-downloaded.
- **Picks up hand-installed mods**: mods you dropped into `BepInEx/plugins` or `user/mods` yourself are moved into the stash and linked back, so they show up and can be toggled like any other.
- **Bulk actions**: select several mods and enable, disable, or delete them together.
- **Update badges**: a mod with a newer Forge release shows the new version under the current one. The Updates filter chip lists just those mods, **Update All**, or **Update** for the ones you selected, installs them (no dialog per mod), and **Skip this version** on a badge stops offering a release you don't want (it returns when a newer one appears). Each mod folder keeps a hidden `.manifest.json` of the files its release shipped. An update uses it to keep the files your mod made or you added (configs, presets, generated data) and any shipped file you edited, replace what the new release ships, and delete what it dropped; mods installed before this have no record and keep every non-code file until their next update writes one. Deleting a mod removes its record with it; if one mod fails to download or install, the rest still go through and the failure is listed at the end. An update the Forge says would break another mod you have is held back, and **Check Updates** names the mod in the way. Versions are read from the Forge install or from the plugin itself, so hand-installed plugins compare correctly; a mod whose version can't be determined, a pinned mod, and a bundled part are not offered.
- **Per-mod update switch**: tick or untick "Check the Forge for updates" when you install from a file, or right-click any installed mod. An unticked mod is marked **Pinned**: it is never looked up on the Forge or offered updates, so you can keep an exact version.
- **Bundled mods**: when an archive ships another mod inside it (Epic's All in One includes Project Refresh), that part gets its own identity and a **Bundled** chip. Click the chip to see what it came with. Bundled parts update with their bundle.
- **Dependency audit**: finds missing or disabled dependencies and marks each affected mod with a **Needs N** pill. Click it to install (or enable), open on the Forge, or **Ignore** each dependency on its own, so nothing is all-or-nothing. An ignored dependency (Fika, say) is remembered in `config.json` under `ignored_deps` and is not flagged again; it stays listed in the same popup, dimmed, with **Stop ignoring** to undo it.
- **Forge browser**: search and filter the catalog (five sort modes, and one list per SPT version), then install with automatic dependency handling. The catalog is cached and topped up with a couple of requests at startup, so new mods and version bumps show up without a full re-download. Downloads and installs show progress in a bar at the bottom of the window, and rate limits from the site are retried automatically.
- **Matches your SPT version**: the app reads the installed SPT version from the server files (any major, and it says "unknown" instead of guessing) and asks the Forge which mods and releases are compatible with it. Browse lists the mods for your version first, then the ones only marked for another patch of the same line (5.0.0 when you have 5.0.1), labeled "may work"; pick another one, or **All versions**, in the dropdown to see more (each is downloaded the first time you pick it, then kept), an update is only offered when the newest release that fits your SPT is newer than yours (and that release is the one downloaded), and installing a mod picks the newest compatible release. If the Forge can't be reached, a mod's listed SPT version is used instead: it hides what is certainly too old or for a different major version. Installing something that doesn't fit is still possible by hand; it asks first. A mod installed that way from the same line has a **For 5.0.0** badge in the Installed tab until its author marks it for your version.
- **Profiles**: one per SPT install, so SPT 4 and SPT 5 can sit side by side. Each profile has its own SPT folder, staging folder, scripts, Wine prefix, ignored dependencies and presets, and the sidebar dropdown switches between them. See [Profiles](#profiles).
- **Presets**: save the set of enabled mods as a preset, apply it later (missing mods are downloaded for you), and export or import presets (JSON, or the HTML manifest) to share them with another profile or another person.
- **Local archive installer**: install a `.zip` or `.7z` you already have, by dropping it on the page or with **Choose file...**. Windows-style paths are handled.
- **Server control**: start and stop the server from the sidebar, with a live status badge read from `http.json`. If the launcher or game is still open when you stop the server, you get a warning first. **Launch SPT** also starts the server for you and stops it again a few seconds after the launcher and game close (a setting, on by default; see [Settings](#settings)).
- **Performance tab**: MangoHud, FSR 4, GameMode, and CPU core pinning with `taskset`. The settings are applied every time you start the server or launch SPT. Your launch scripts are never rewritten.
- **Greed.exe (SVM)**: run the official Server Value Modifier configurator under Proton or Wine, in a prefix you choose.
- **Fika compatibility badges** and clickable author profile links.
- **Update notice**: on startup the app asks GitHub for the latest SPT Stash release. If it is newer than the one you're running, a banner appears at the bottom of the sidebar and opens the release page. Nothing is downloaded or replaced automatically. To turn the check off, set `"check_app_updates": false` in `config.json`.
- **SPT updates**: a second banner above it says when there is a newer SPT you can extract over the install you're using, such as 4.1.7 for 4.1.6. It never suggests moving from 4.1 to 5.0, which needs a separate install. The ✕ hides that version for the active profile; the next one shows again.

---

## Screenshots

### Installed mods
Toggle mods on or off, filter by type or Fika status, run bulk actions, check for updates, and audit dependencies.

![Installed Mods Overview](docs/screenshots/installed_mods.png)

---

### Presets
Save, apply, export, and import loadouts. The detail view shows which mods in a preset are enabled or missing.

![Presets & Manifests](docs/screenshots/presets.png)

---

### Browse the Forge
Search sp-mod.com, filter by category and SPT version, and install with dependencies resolved for you.

**Select several** lets you tick mods and download them together, with everything they need. Your selection stays while you search or filter.

- **Download only** puts them in your stash, turned off. Nothing goes into the game until you enable them.
- **Download and enable** also turns them on.

Mods you already have and mods that aren't marked for your SPT version are skipped. They are downloaded one at a time, and you can stop at any point.

![Browse sp-mod.com Forge Catalog](docs/screenshots/browse_forge.png)

---

### Export mods as `.zip`
Select mods in Installed and click **Export Zips**. Each one becomes a `.zip` in the folder you pick, for example on a NAS, in a subfolder named after your profile. It holds the mod's files as they are in your stash, with your config changes, and a `spt-stash.json` with its title, author, version, description, Forge link, dependencies and supported SPT versions.

To restore a profile, for example after reinstalling SPT, drop that subfolder or its files on the Install tab. Every mod comes back with its details, and mods that were off stay off. That doesn't need the Forge. Stash saves what each mod needs as soon as it can ask the Forge, so a `.zip` made later has it too. Without the Forge, **Audit Dependencies** uses the dependencies saved in the `.zip` files.

Exports have each mod's short summary. To keep the author's full description too, select mods and use **Files > Save full descriptions** first. It asks the Forge about one mod at a time, every 3 seconds at most, so it is off unless you start it.

Mods installed before this version may have shipped files outside the two mod folders that the stash didn't keep. Select them and use **Files > Check for missing files** to find them, then **Download again**. That gets the same version, keeps the settings you changed, and only works while the Forge is online.

---

### Install a local archive
A mod that also puts files in the game folder (`BepInEx/patchers` or `EscapeFromTarkov_Data`) gets a **Game files** badge in Installed. Hover over it to see which ones. Deleting the mod removes them again, unless another mod needs them. This only works for mods installed or updated with a version that has the badge.

Drop in or choose a `.zip` or `.7z`. Client and server components are detected and staged automatically, including root-level files such as `Unity.VectorGraphics.dll` or `Greed.exe`.

![Install Local Mod Archive](docs/screenshots/install_archive.png)

---

### Performance
GPU and CPU are detected automatically. Pick the tweaks you want, then save. They take effect the next time you start the server or launch SPT.

![Linux Performance & Launch Tuning](docs/screenshots/linux_performance.png)

---

## Which version of a mod you get

SPT Stash only offers and installs a release the Forge lists as compatible with the SPT version you have installed. A mod's page shows its newest release at the top, but the **Versions** tab lists every release and the SPT versions each one works with.

Sometimes an author publishes a newer release that only targets an older SPT. In the example below, Headshot Damage Redirection 1.9.0 is for SPT 4.1.5 only, while 1.8.0 covers 4.1.6 and six more. On SPT 4.1.6, SPT Stash installs 1.8.0 (the Browse card has a "For your SPT" line saying so) and does not offer 1.9.0 as an update.

<img src="docs/screenshots/forge_versions.png" width="640" alt="The Versions tab of a Forge mod page: 1.9.0 is listed for SPT 4.1.5 only, 1.8.0 for SPT 4.1.6 and six more">

There is nothing SPT Stash can do about that. If the author's newest release isn't marked compatible with your SPT, it can't be offered, and a mod with no compatible release gets no update at all. Ask the author for a release for your version, or wait for one. If you want a release anyway, pick another SPT version in Browse: it asks before installing anything that isn't listed for your SPT, and a mod that wasn't built for your version may not work.

---

## Requirements

- Python 3.10+ and PySide6 if you run from source (the AppImage and binary bundle both).
- The SPT 4.x server needs the **.NET 10 runtime and the ASP.NET Core 10 runtime** installed on the host. On Arch-based distros that is `dotnet-runtime-10.0` and `aspnet-runtime-10.0`.
- `p7zip` (`7z`) to install `.7z` archives.
- Optional, for the Performance tab: `mangohud`, `gamemode` (plus `lib32-gamemode` or your distro's 32-bit equivalent), and `taskset`.
- Optional, for Greed.exe: `umu-launcher` and a Proton build such as GE-Proton, or Wine.

---

## Settings

Click **Settings** in the sidebar to configure paths:

| Setting | Description | Example |
| :--- | :--- | :--- |
| **SPT Installation Folder** | Root of your SPT install, the folder containing `BepInEx` and `SPT_Runtime`. Do not pick your Wine/Proton prefix. | `~/Games/SPT` |
| **Mod Staging Stash Directory** | Where SPT Stash keeps your mods. Enabled mods are symlinked from here into the game. | `~/Games/SPT/.staged` |
| **Start Server Script Path** | The program or script that starts the SPT server. If you pick `SPT.Server.exe`, the Linux server next to it is started instead. | `~/Games/SPT/SPT_Runtime/SPT.Server.Linux` |
| **Launch SPT / Launcher Script Path** | The program or script that starts the SPT launcher. If you pick `SPT.Launcher.exe`, the Linux launcher next to it is opened instead. | `~/Games/SPT/SPT_Runtime/SPT.Launcher.Linux` |
| **Wine / Proton Prefix** (optional) | An existing prefix to run `Greed.exe` in (for example one that already has the .NET Desktop Runtime), or a folder where a new one is created. Blank means the one set in SPT's launcher, or auto-detect if there is none. | `~/Games/SPT-Prefix` |
| **Proton / Compatibility Runner** | Which Proton or GE-Proton build, or system Wine, runs Windows tools. | `Auto-Detect (GE-Proton11-6)` |
| **Start the SPT server when I click Launch SPT, and stop it when the launcher closes** | On by default. Launch SPT starts the server first (unless one is already running), waits until it accepts connections, then opens the launcher. When the launcher and the game are both closed it stops that server again, with the same graceful stop as the sidebar button. A server that was already running, or that you started yourself, is never stopped this way. Turn it off if your server runs on another machine or you start it yourself, and Launch SPT only opens the launcher. | checkbox |
| **Launch Greed.exe (SVM)** | Starts `Greed.exe` from your SPT folder. The button shows "Launching..." while umu starts. If SVM is not installed it offers to open the Forge tab with the search filled in. | button |
| **Create Desktop Shortcut** | Adds SPT Stash to your application menu. | button |

If the server or launcher path doesn't exist when you click Start or Launch SPT, a warning tells you to fix it in Settings.

### Profiles

A new SPT version is a separate install, so SPT Stash keeps one **profile** per install. The dropdown at the top of the sidebar switches between them, with the SPT version of the active install shown under it, and **Manage** next to it has **New**, **Rename** and **Delete**.

- **What a profile holds:** the SPT folder, the staging folder, the server and launcher scripts, the Wine prefix, the ignored dependencies and the presets. Everything else (Performance settings, the Forge catalog cache, downloads) is shared.
- **First run:** your existing setup becomes a profile called **Default**, with nothing moved. The old `config.json` is kept next to the new one as `config.json.pre-profiles`.
- **New profile:** pick the SPT folder. The staging folder and scripts are filled in next to it the way first-run setup does, the SPT version is detected, and SPT Stash switches to it.
- **Switching** is refused while the server or game is running, or while a download or update is in progress, and says why. If the other install can't be opened (an unmounted drive, say), you stay on the one that works.
- **Each install has its own everything else too:** its mods, update badges, Browse list (for that install's SPT version) and presets. A mod ticked in one install is never ticked in another.
- **Two profiles can't share an SPT folder or a staging folder.** **Delete** only removes the profile entry; it never touches mods or folders, and your presets only if you say so.
- **Sharing presets:** presets belong to the profile they were saved in. Use **Export** and **Import** in the Presets tab to move one to another profile or to a friend. Import checks the file, warns when its SPT major version differs from the active install, and asks before replacing a preset of the same name.

Older builds of SPT Stash don't know about profiles. If you go back to one, it will not find your settings; copy `config.json.pre-profiles` back over `config.json`.

### Greed.exe (SVM)

SPT Stash runs the official [Server Value Modifier](https://sp-mod.com/mod/236/server-value-modifier-svm) configurator instead of reimplementing it:

- It runs from your SPT folder, so it sees all your installed server mods.
- `Greed.exe` is copied from the SVM mod to the SPT folder, and again after an SVM update.
- **First setup:** SVM does nothing until you apply a preset, so SPT Stash offers to open Greed.exe after installing it. Choose your settings, then **Save Preset** and **Apply**. On SPT 5 the server can't start while SVM is on without a preset: SPT Stash says so and offers to open Greed.exe or switch SVM off.
- **.NET:** Greed.exe needs the .NET Desktop Runtime. If the prefix doesn't have it, SPT Stash asks and installs it with winetricks (included with GE-Proton).
- **Proton:** auto-detect uses the Proton that made the prefix, or the newest GE-Proton for a new one. You can also pick a build or use system Wine.
- Close the game before you open Greed.exe, since both use the same prefix. SPT Stash reminds you if it's still running.
- Greed.exe runs without DXVK, which garbles its text, and with Windows 8.1 as its reported version. Neither changes the game.

### Where things are stored

| What | Location |
| :--- | :--- |
| Config | `~/.config/spt-mod-manager/config.json` (profiles and settings; `config.json.pre-profiles` is the file as it was before profiles) |
| Presets | `~/.config/spt-mod-manager/presets/` for the Default profile, `presets/profiles/<name>/` for the others |
| Mod stash | `<SPT folder>/.staged/` (`client/` and `server/`), one per profile |
| Catalog cache | `~/.cache/spt-mod-manager/catalog.json` |
| Forge request count, to stay under its API limits | `~/.cache/spt-mod-manager/forge_requests.json` |
| Download cache | `~/.cache/spt-mod-manager/downloads/` |

---

## Installation

### AppImage (recommended)
Download `SPT_Stash-x86_64.AppImage` from [GitHub Releases](https://github.com/j-cardell/spt-stash/releases):

```bash
chmod +x SPT_Stash-x86_64.AppImage
./SPT_Stash-x86_64.AppImage
```

It is built on Ubuntu 22.04, so it needs **glibc 2.35 or newer** (Debian 12+, Ubuntu 22.04+, and most current distros).

### Standalone binary
Releases also include a single `spt-stash` executable, with no AppImage wrapper and no Python needed:

```bash
chmod +x spt-stash
./spt-stash
```

### From source

```bash
git clone https://github.com/j-cardell/spt-stash.git
cd spt-stash
pip install PySide6 certifi
python3 spt_mod_manager.py
```

### Desktop shortcut
To add SPT Stash to your application menu, run `python3 install_desktop_shortcut.py`, or click **Create Desktop Shortcut** in Settings.

---

## Development

```bash
python3 run_tests.py   # lint plus headless unit tests
ruff check             # linter only
tests/ui/run.sh        # drives the real window in a Debian 13 container (needs podman), see tests/ui/README.md
```

---

## License
MIT. See [LICENSE](LICENSE).

---

## AI assisted

This project is developed with the help of AI coding tools (Claude). A person directs the work, reviews it, and tests it on a real SPT install; the unit tests and the Debian 13 UI suite run on every change.
