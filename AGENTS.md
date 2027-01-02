# AGENTS.md: SPT Stash

Guide for AI coding agents (and people) working on this repository or on a private copy of it. It explains what the app does, how the code works, what must never break, and how to test a change.

`README.md` describes the features for users. `tests/ui/README.md` describes the UI test suite.

## What this is

SPT Stash is a native Linux desktop app (Python 3.10+, PySide6/Qt Widgets) that manages mods for Single-Player Tarkov (SPT). It:

- keeps each mod once in a staging folder and turns it on or off with symlinks
- browses and installs mods from the Forge (`sp-mod.com`) through its public JSON API
- starts and stops the SPT server and opens the SPT launcher, with optional performance settings
- supports several SPT installs side by side, one profile each

The only runtime dependencies are PySide6 and certifi. Networking, JSON and zip handling use the standard library. `.7z` files need the system's `7z` program.

## Quick start

```bash
pip install PySide6 certifi ruff   # a virtual environment is fine
python3 run_tests.py     # lint and unit tests: fast, headless, offline
tests/ui/run.sh          # the real window in a Debian 13 container: about 5 minutes, needs podman, offline
```

## Sandboxing: how to try a change safely

**Never test against a real SPT install or your real home folder.** Just opening the app moves hand-installed mods into its stash and replaces them with symlinks, and **Stop** ends any SPT server running on the computer.

Pick one of these:

| | Use it for | Your files | Your running programs | The Forge |
| :--- | :--- | :--- | :--- | :--- |
| **A. UI suite** | Checking that nothing broke | safe | safe | not contacted |
| **B. Container script** | Trying one change and getting a screenshot. **Best choice for AI agents.** | safe | safe | not contacted |
| **C. Throwaway home** | Clicking around in a real window | safe, if you use the command below | **not isolated** | contacted at startup |

A and B need `podman`. Run every command from the repository folder.

### A. UI suite

```bash
tests/ui/run.sh
```

It creates its own fake SPT installs, mods, servers and Forge answers inside the container, and deletes the container afterwards. Your checkout is mounted read-only. Screenshots are saved in `tests/ui/out/`.

### B. Container script

Run `tests/ui/run.sh` once first: it builds the `spt-ui-test:debian13` image used here. Then save this as `try.py` in an empty folder **outside** the repository:

```python
import os, sys, time
from pathlib import Path

# a fake SPT 4.1.6 install, inside the container
spt = Path.home() / "Games/SPT"
(spt / "BepInEx/plugins/ExampleMod").mkdir(parents=True)
(spt / "SPT_Runtime/user/mods").mkdir(parents=True)
(spt / "SPT_Runtime/SPTarkov.Server.Core.dll").write_bytes(b"4.1.6-RELEASE+731d7a2\x00")

sys.path.insert(0, "/repo")
from PySide6.QtWidgets import QApplication
from spt_stash import config, paths
from spt_stash.ui.main_window import SPTModManagerWindow

paths.apply_spt_root(spt)
paths.ensure_dirs()
config.save_config({**config.load_config(), "check_app_updates": False})
app = QApplication([])
window = SPTModManagerWindow()
window.show()


def wait(seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


wait(1)
# ... click or change what you want to try here ...
window.grab().save("/out/window.png")
os._exit(0)
```

```bash
TRY=/path/to/that/folder
podman run --rm --network=none -v "$PWD":/repo:ro -v "$TRY":/out \
  -e QT_QPA_PLATFORM=offscreen -e PYTHONDONTWRITEBYTECODE=1 \
  spt-ui-test:debian13 /v/bin/python /out/try.py
```

Look at `window.png` in that folder. `ExampleMod` should be listed as an installed mod.

- Dialogs such as `QMessageBox` wait for a click and will hang the script. Replace them, as `ui_harness.py` does.
- `--network=none` means Browse has no mods to show. For a change to Browse, add a check to the UI suite, which has a fake Forge.
- The container only sees the two folders passed with `-v`. Never add your home folder or a real SPT folder.

### C. Throwaway home

The app keeps all its data under `$HOME` and looks for SPT in `$HOME/Games/SPT`, so give it a temporary one. Use a virtual environment, because packages from `pip install --user` are not found under another `HOME`:

```bash
python3 -m venv venv && venv/bin/pip install PySide6 certifi

SANDBOX="$(mktemp -d)"
mkdir -p "$SANDBOX/Games/SPT/BepInEx/plugins" "$SANDBOX/Games/SPT/SPT_Runtime/user/mods"
printf '4.1.6-RELEASE+731d7a2\0' > "$SANDBOX/Games/SPT/SPT_Runtime/SPTarkov.Server.Core.dll"

env -u SPT_PATH HOME="$SANDBOX" venv/bin/python spt_mod_manager.py
```

- Set `HOME` on that one command only. Do not `export` it.
- In Settings, do not pick a folder outside the sandbox.
- Do not use **Start**, **Stop** or **Launch SPT** while a real SPT server or game is open: the app finds them by name, wherever they run.
- It uses the live Forge. Reuse the same sandbox instead of making a new one each time, so the mod list is not downloaded again.
- To start over, close the app and delete the sandbox folder.

## Code map

| Path | What it holds |
| :--- | :--- |
| `spt_mod_manager.py` | Entry point. Calls `spt_stash.ui.main_window.main()`. |
| `spt_stash/paths.py` | Every file location, and finding the SPT folder. |
| `spt_stash/config.py` | `config.json`, profiles, defaults. |
| `spt_stash/version.py` | `__version__`, version comparison, SPT version ranges and compatibility. |
| `spt_stash/presetfiles.py` | Reading and validating shared presets, which are untrusted input. |
| `spt_stash/manifest.py` | The exported HTML mod list. |
| `spt_stash/catalog/` | Everything about the Forge: requests, the saved mod list, matching, dependencies. Also the check for a new app release. |
| `spt_stash/staging/` | Mods on disk: extracting, staging, links, metadata, updates. |
| `spt_stash/system/` | Processes, CPU and GPU detection, Proton and Wine prefixes, the environment for external programs. |
| `spt_stash/ui/` | Main window, dialogs, widgets, stylesheet. |
| `spt_stash/ui/tabs/` | One module per tab: `installed`, `presets`, `browse`, `installer`, `performance`. |
| `tests/test_spt_mod_manager.py` | Unit tests. |
| `tests/ui/ui_harness.py` | End-to-end UI checks. |

Modules worth knowing inside those folders:

| Module | Role |
| :--- | :--- |
| `catalog/http.py` | The only way to talk to the Forge. Certificates, identity, rate limits. |
| `catalog/forgecompat.py` | Paged API reads, and which mods and releases fit an SPT version. |
| `catalog/workers.py` | `CatalogThread` loads the mod list. `ForgeQueryThread` runs any single lookup. |
| `catalog/dependencies.py` | A mod's details and dependencies, and whether each one is installed. |
| `catalog/matching.py` | Matches a folder name on disk to a Forge mod. |
| `catalog/authorhtml.py` | Cleans author descriptions before they are shown. |
| `staging/workers.py` | `ModInstallerThread` and `ModDownloaderThread`, and the safe folder swap on update. |
| `staging/links.py` | Creates and removes symlinks, and adopts hand-installed mods. |
| `staging/metadata.py` | The `.meta.json` record of each mod. |
| `staging/shipped.py` | The `.manifest.json` record of the files a release shipped. |
| `staging/modupdates.py` | Finds newer releases using the saved list, offline. |
| `system/process.py` | Starts and stops the server and launcher. |

## How it works

### Startup

`main()` loads the config, calls `paths.apply_spt_root()` to point the path constants at the active install, creates the app's folders and opens `SPTModManagerWindow`. The window builds all five tabs, then the mod list is refreshed in the background.

### Files on disk

```text
~/.config/spt-mod-manager/config.json      settings and profiles
~/.config/spt-mod-manager/presets/         presets (profiles/<name>/ for profiles other than the first)
~/.cache/spt-mod-manager/catalog.json      every Forge mod seen so far
~/.cache/spt-mod-manager/catalog_scopes.json   which mod ids belong to which SPT version
~/.cache/spt-mod-manager/downloads/        archives while they are being installed
~/.cache/spt-mod-manager/server.log        output of the server the app started

<SPT>/.staged/client/<mod>                 the real files of client mods
<SPT>/.staged/server/<mod>                 the real files of server mods
<SPT>/BepInEx/plugins/<mod>                symlink, present only while the mod is enabled
<SPT>/SPT_Runtime/user/mods/<mod>          symlink, present only while the mod is enabled
```

**The link is the state.** A mod is enabled when its live path exists. There is no separate "enabled" flag to keep in sync.

A mod folder carries two hidden files: `.meta.json` (title, Forge link, version, author, whether to check for updates) and `.manifest.json` (hashes of the files its release shipped). A mod that is a single file keeps its record next to it, as `.<file name>.meta.json`.

One Forge mod can have a client part and a server part. The Installed tab groups them into one row, so a change to a mod must handle both `client_items` and `server_items`.

### Installing and updating

1. `ModInstallerThread` extracts the archive into a temporary folder and repairs Windows-style paths.
2. It looks for `BepInEx/plugins` and `user/mods` inside, and handles each item in them separately.
3. `swap_in_staged()` keeps the old copy aside, moves the new one in and restores the old one if anything fails.
4. `carry_over_user_files()` uses the manifest to keep files the user added or edited. It never carries over old code.
5. A symlink is created and the metadata saved.

Files an archive ships for the game folder itself are copied only when nothing is there already.

The installed version is read from the plugin itself when possible, then from the file name. Never record the Forge's newest version as the installed one: that hides updates.

### The Forge list

`CatalogThread` loads one SPT version at a time, called a **scope** (`"4.1.6"`, or `"all"`). It shows the saved list first, then:

- **first time for a scope:** loads every page and saves the scope only when it is complete
- **after that:** asks for the most recently updated mods and stops at the first page it already has
- **every 14 days:** loads the whole scope again

Mods are identified by their **numeric Forge id**, taken from the link with `mod_id_from_link()`. Titles and the name part of a link can change.

If you add a field to `api_entry()`, raise `ENTRY_FORMAT` so saved lists are reloaded once.

### Which release fits

There are two answers, used in this order:

1. **Exact:** `compatible_releases()` asks the Forge which releases of a mod fit the installed SPT version.
2. **Offline fallback:** `spt_compatible()` compares the SPT version shown in the list. It only says no when it is certain.

For the exact answer, `None` means "could not ask" and `[]` means "asked, and nothing fits". Do not treat them the same.

### Threads

The UI thread must never wait on the network. For a Forge lookup, use the existing helper:

```python
self.run_forge(lambda stop: compatible_releases(mod_id, version, stop=stop), show_result)
```

The first function runs on a worker thread and must not touch widgets. The second runs on the UI thread and receives the result, or `None` if the lookup failed. Before using a result, check that the user is still on the same mod or profile.

Keep a reference to every running `QThread` and stop it with `requestInterruption()`. Destroying a running one crashes the app. Work that can take long should check `stop()` regularly.

### Tabs and the window

Tab modules are plain functions that take the main window as `self`. The functions other code calls are attached to `SPTModManagerWindow` at the bottom of `ui/main_window.py`. To add one, write it in the tab module and bind it there. Functions used only inside their own module are called directly: `_helper(self, ...)`.

### Profiles and settings

`load_config()` returns one flat dictionary: defaults, then global settings, then the active profile's own. `save_config()` splits it up again. Keys listed in `PROFILE_KEYS` belong to a profile and everything else is shared, so add a new per-install setting to that list.

Switching profile changes the path constants while the app is running. Always read them through the module:

```python
from .. import paths
paths.STAGED_CLIENT                      # right: follows the active profile

from ..paths import STAGED_CLIENT        # wrong: stuck on the first install
```

### Server, launcher and performance

Performance settings are applied when something is started, as a command prefix and environment variables from `perf_launch_spec()`. The user's own scripts are never edited.

**Launch SPT** starts the server if needed, waits until it accepts connections and then opens the launcher. It later stops the server only if it started it, and only once both the launcher and the game are closed.

Start external programs with `external_env()`. Without it, programs started from the AppImage load its bundled libraries and can fail.

## Rules that protect users

- **Never delete or overwrite a user's files as a side effect.** Disabling removes only the link. Deleting a mod is always the user's explicit choice.
- **Never touch `BepInEx/plugins/spt`.** It is part of SPT itself.
- **Keep updates reversible** until the new files are in place.
- **Treat outside data as untrusted:** archives, presets, Forge text and file names from downloads. Check names with `is_plain_name()` before joining them to a path, escape text with `html.escape()` before showing it, and pass author HTML through `clean_author_html()`.
- **Only download mods from `https://sp-mod.com/`.**
- **Never hide a failure.** If the Forge cannot be reached, say so and show what is saved.
- **Do not install a release that does not fit the user's SPT version without asking.**
- **Old config files, presets and saved lists must keep loading.**

## Forge rules

- Use the official API (`https://sp-mod.com/api/v0`, documented at `https://sp-mod.com/developers`). Do not read mod data from its web pages.
- Send every request through `catalog/http.py`. It identifies the app honestly, keeps every running copy under the limits below, and sends nothing during a block or ban.
- The Forge blocks an address for an hour over 50 requests in a minute, and bans it for a day or more over 1,500 in 24 hours ([rate limits](https://sp-mod.com/docs/#rate-limits)). Ignore its `X-RateLimit` headers. It has also blocked an address that stayed under 50, so `http.py` spreads requests evenly at 20 a minute. Do not raise that.
- Ask for several mods in one request where the API allows it, keep the delay between pages and cache answers.
- Do not request mod images. The Forge's image host refuses requests from apps, and working around that is not acceptable.
- Tests must not contact the Forge. Only `tests/ui/run.sh --live` does, and only when it is really needed: it counts against the user's own address, so ask first.

## Testing

| Change | Run |
| :--- | :--- |
| Any code | `python3 run_tests.py` |
| Anything the user can see or click, installing, profiles, processes, threads | also `tests/ui/run.sh` |
| Packaging, external programs, bundled libraries | also build the AppImage (`.github/workflows/appimage.yml`) and start it |

- GitHub runs the lint, unit tests and a security scan on every pull request, on Python 3.10, 3.11 and 3.12. **It does not run the UI suite**, so run that yourself.
- For a bug, first write a check that fails on the old code. Then fix it.
- Unit tests use temporary folders and replace network calls. Keep them offline.
- In the UI suite, add `check("what should be true", condition, details)` to the section it belongs to. The sections run in order and share one window, so leave settings the way you found them.
- UI test screenshots are saved in `tests/ui/out/`. Look at them after a layout change.
- Do not run two UI suites from the same checkout at once: they share that folder.

## Code style

- Match the code around you. Prefer the smallest change that fully solves the problem.
- Look for an existing helper before writing a new one. Add a dependency only when there is no reasonable way around it.
- Must run on Python 3.10. `ruff check` must pass (settings are in `pyproject.toml`).
- Comments explain why, not what.
- Use the colors in `ui/theme.py` and the button styles in `ui/styles.py` (`role`, `size` and `chip` properties) instead of new ones.
- Use a toast (`self.toast`) for something that just happened, and a dialog for a question or something the user must act on.
- Write interface text in plain American English. Say what happened and what the user can do about it.

## Common tasks

| Task | Where to start |
| :--- | :--- |
| Add a setting | `ui/dialogs.py` (`SettingsDialog`), `config.PROFILE_KEYS` if it is per install, the README's Settings table |
| Add a performance option | `ui/tabs/performance.py` and `perf_launch_spec()` in `system/process.py` |
| Change what a mod's page shows | `render_mod_detail_html()` in `ui/tabs/browse.py`, `fetch_about()` in `catalog/dependencies.py` |
| Use another field from the Forge | `api_entry()` in `catalog/workers.py`, then raise `ENTRY_FORMAT` |
| Change how archives are installed | `ModInstallerThread` in `staging/workers.py` |
| Change which updates are offered | `staging/modupdates.py`, then `_apply_forge_releases()` in `ui/tabs/installed.py` |
| A mod is matched to the wrong Forge entry | `catalog/matching.py` and `catalog/aliases.py` |
| Retake the README screenshots | `tests/ui/readme_shots.sh` |

## Making your own version

The project is MIT licensed: you can change it, keep it private or share it, as long as the `LICENSE` file stays with it. In a version of your own, change these first:

- **Data folders:** `CONFIG_DIR` and `CACHE_DIR` in `spt_stash/paths.py`. Otherwise your version shares settings, profiles and presets with the original on the same computer.
- **Identity:** the `User-Agent` in `catalog/http.py` and `catalog/updates.py`, so the Forge and GitHub can tell your version apart.
- **Update notice:** `LATEST_RELEASE_API` and the release link in `catalog/updates.py`. Otherwise it offers the original's releases as updates.
- **Name:** the window title and sidebar name in `ui/main_window.py`, and the names in `install_desktop_shortcut.py` and `.github/workflows/appimage.yml`.

Two versions pointed at the same SPT folder still share its `.staged` folder. Use separate SPT installs while you develop.

## Sending a change back

- Work on a branch from `main` and keep each pull request to one topic.
- Describe what was wrong, what changed, how you tested it and what you did not test.
- Update `README.md` when users will notice the change.
- Do not commit personal mod lists, real config files, logs or build output.
- Leave the version number alone. Releases change it in both `pyproject.toml` and `spt_stash/version.py`, and a `v*` tag on `main` builds the AppImage.
