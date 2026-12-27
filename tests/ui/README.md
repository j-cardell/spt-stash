# UI tests

End-to-end checks that drive the real SPT Stash window in a Debian 13 container (the platform the AppImage most
needs to work on), with Qt running offscreen.

```bash
tests/ui/run.sh          # all offline checks (about 4 minutes the first time, the image is built once)
tests/ui/run.sh --live   # also touches the real Forge
```

Needs `podman`. Screenshots and exported files go to `tests/ui/out/` (git-ignored).

**What it covers:** installing archives through the Install tab (client+server bundles, pinned, bundled parts, game
folder files, Windows-path zips, `.7z`), the right-click and bulk actions, the update prompt, the Browse tab,
presets (save, apply, export, import round trip), performance and settings, server start/stop and the crash dialog
with fake servers, the update button, and the dependency audit.

**How it works:** `ui_harness.py` generates everything it needs: archives containing real `[BepInPlugin]` blobs, a
small Forge catalog, mocked Forge pages for the audit, and fake servers. Dialogs are intercepted and recorded; the
installer, matcher, update check, and process handling run for real. No network and none of anyone's own mods.

**Adding a check:** add a `check("what should be true", condition)` to the section it belongs to. A failing check
prints the last few dialogs shown, which is usually enough to see why.

**README screenshots:** `tests/ui/readme_shots.sh` retakes the Installed, Presets, Browse, Install and Performance shots in `docs/screenshots/` from made-up mods and presets, so no one's own mod list ends up in the repo. The container has no GPU or MangoHud, so the Performance shot's GPU line and tools check are stand-ins; its CPU line is whatever the machine reports. `forge_versions.png` is a capture of a Forge page and is not made by the script.

**Freezes (section 22):** the Forge is replaced by one that takes 0.4s per request and refuses images, and `Stall` measures the longest time the UI thread went without handling events while the window is clicked, scrolled and used to install.

It is not part of `run_tests.py`: that one stays fast and needs no container.

**Profiles (section 21):** two installs are built in the container (`/spt` as SPT 4.1.6 and `/spt2` as 5.0.0, via `build_install()`, with fake server and launcher scripts that log which install ran them). The server and game finders (`mw.is_server_running`, `mw.running_client_apps`) are replaced by a fake for that section, so it never looks at real processes. `tree()` lists an install's files and links, to prove nothing crossed over.
