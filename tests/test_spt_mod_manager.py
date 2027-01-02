#!/usr/bin/env python3
"""
SPT Stash — Native Unit Tests Suite
Tests catalog matching, semver parsing, metadata sidecars, preset exports, and staging helpers.
"""

import atexit
import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

# Add repo root to path
ROOT_DIR = Path(__file__).resolve().parent.parent
# The app finds its folders from HOME as it is imported. Opening the window loads, and may repair, the mods there: never the real ones.
_home = tempfile.TemporaryDirectory(prefix="spt-stash-tests-")
atexit.register(_home.cleanup)
os.environ["HOME"] = _home.name
os.environ.pop("SPT_PATH", None)

sys.path.insert(0, str(ROOT_DIR))

# Set headless Qt rendering environment
os.environ["QT_QPA_PLATFORM"] = "offscreen"

import spt_stash  # noqa: E402
from spt_stash import config, manifest, paths, version  # noqa: E402
from spt_stash.staging import links, metadata  # noqa: E402


class TestSPTModManagerCore(unittest.TestCase):

    def test_package_version(self):
        """The package version must match pyproject.toml so the update check compares the right number."""
        import re

        self.assertTrue(hasattr(spt_stash, "__version__"))
        pyproject = (Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(encoding="utf-8")
        self.assertEqual(spt_stash.__version__, re.search(r'^version = "([^"]+)"', pyproject, re.M).group(1))

    def test_find_app_icon(self):
        """Test application icon resolution."""
        icon = paths.find_app_icon()
        self.assertIsNotNone(icon)
        self.assertTrue(icon.exists())

    def test_version_parsing(self):
        """Test semver tuple parsing and comparison."""
        self.assertEqual(version.parse_version_tuple("v1.8.0"), (1, 8, 0))
        self.assertEqual(version.parse_version_tuple("2.2.3-beta"), (2, 2, 3))
        self.assertEqual(version.parse_version_tuple(""), (0, 0, 0))
        self.assertEqual(version.parse_version_tuple(None), (0, 0, 0))
        self.assertEqual(version.parse_version_tuple("invalid_text"), (0, 0, 0))

        self.assertTrue(version.is_version_newer("v2.0.0", "v1.8.0"))
        self.assertFalse(version.is_version_newer("v2.2.3", "v2.2.3"))
        self.assertFalse(version.is_version_newer("v1.9.9", "v2.0.0"))
        self.assertFalse(version.is_version_newer("1.0", "1.0"))

    def test_catalog_matching_and_aliases(self):
        """Test catalog resolution and alias mappings."""
        # Seed a temporary catalog cache so matching is deterministic.
        original_catalog_path = spt_stash.paths.CATALOG_CACHE_FILE
        with tempfile.TemporaryDirectory() as tmpdir:
            catalog_path = Path(tmpdir) / "catalog.json"
            catalog_path.write_text(json.dumps([
                {
                    "title": "ASBP - Acid's Scalable BepInEx Panel",
                    "link": "https://sp-mod.com/mod/1/acids-scalable-bepinex-panel",
                    "creator": "AcidPhantasm",
                },
                {
                    "title": "UI Fixes",
                    "link": "https://sp-mod.com/mod/2/ui-fixes",
                    "creator": "Tyfon",
                },
                {
                    "title": "SAIN - Solarint's AI Modifications",
                    "link": "https://sp-mod.com/mod/3/sain-solarints-ai-modifications",
                    "creator": "Solarint",
                },
            ]), encoding="utf-8")
            spt_stash.paths.CATALOG_CACHE_FILE = catalog_path
            try:
                match1 = spt_stash.find_best_catalog_match_global("acidphantasm-bepinexconfigurationmanager")
                self.assertIsNotNone(match1)
                self.assertIn("ASBP", match1["title"])

                match2 = spt_stash.find_best_catalog_match_global("Tyfon.UIFixes.dll")
                self.assertIsNotNone(match2)
                self.assertEqual(match2["title"], "UI Fixes")

                match3 = spt_stash.find_best_catalog_match_global("Solarint-SAIN-ServerMod")
                self.assertIsNotNone(match3)
                self.assertIn("SAIN", match3["title"])
            finally:
                spt_stash.paths.CATALOG_CACHE_FILE = original_catalog_path

    def test_metadata_load_and_save(self):
        """Test metadata sidecar reading and writing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmppath = Path(tmpdir) / "TestMod"
            tmppath.mkdir()

            test_meta = {
                "title": "Test Mod Package",
                "version": "1.2.3",
                "link": "https://sp-mod.com/mod/999/test-mod",
                "fika_status": "🟢 Compatible"
            }
            metadata.save_mod_meta(tmppath, test_meta)
            loaded = metadata.load_mod_meta(tmppath)
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded["title"], "Test Mod Package")
            self.assertEqual(loaded["version"], "1.2.3")
            self.assertEqual(loaded["fika_status"], "🟢 Compatible")

    def test_html_manifest_generator(self):
        """Test HTML manifest export generator output."""
        dummy_manifest = {
            "spt_version": "SPT 4.1.3",
            "total_packages": 1,
            "total_files": 2,
            "mods": [
                {
                    "name": "Tyfon.UIFixes",
                    "title": "UI Fixes",
                    "author": "Tyfon",
                    "version": "v1.8.0",
                    "type": "Dual (Client + Server)",
                    "link": "https://sp-mod.com/mod/538/ui-fixes",
                    "enabled": True
                }
            ]
        }
        html_out = manifest.generate_html_stash_manifest(dummy_manifest)
        self.assertIn("SPT Stash Manifest", html_out)
        self.assertIn("UI Fixes", html_out)
        self.assertIn("1 Mod Packages", html_out)
        self.assertIn("2 Component Files", html_out)

    def test_purge_helper(self):
        """Test purge helper removing staged and live symlinks."""
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            staged = base / "staged_test"
            live = base / "live_test"
            staged.mkdir()
            live.mkdir()

            mod_staged = staged / "SampleMod"
            mod_live = live / "SampleMod"
            mod_staged.mkdir()
            os.symlink(str(mod_staged), str(mod_live))

            self.assertTrue(mod_staged.exists())
            self.assertTrue(mod_live.exists())

            dummy_mod_dict = {
                "client_items": [(mod_staged, mod_live, True)],
                "server_items": []
            }
            links.purge_mod_files_and_symlinks(dummy_mod_dict)

            self.assertFalse(mod_staged.exists())
            self.assertFalse(mod_live.exists())

    def test_load_config_defaults(self):
        """Test load_config default paths."""
        cfg = config.load_config()
        self.assertIn("spt_path", cfg)
        self.assertIn("staged_dir", cfg)
        spt_root = Path(cfg["spt_path"]).resolve()
        staged_dir = Path(cfg["staged_dir"]).resolve()
        self.assertEqual(staged_dir, (spt_root / ".staged").resolve())

    def test_create_relative_symlink(self):
        """Test relative in-tree symlink helper."""
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            staged_mod = base / ".staged" / "server" / "SampleMod"
            staged_mod.mkdir(parents=True)
            (staged_mod / "mod.json").touch()

            live_dir = base / "user" / "mods"
            live_dir.mkdir(parents=True)
            live_target = live_dir / "SampleMod"

            links.create_relative_symlink(staged_mod, live_target)

            self.assertTrue(live_target.is_symlink())
            self.assertTrue(live_target.exists())
            self.assertEqual(live_target.resolve(), staged_mod.resolve())
            self.assertIn(".staged", os.readlink(live_target))

    def test_import_no_side_effects(self):
        """Importing spt_stash must not create directories under HOME."""
        with tempfile.TemporaryDirectory() as tmpdir:
            home = Path(tmpdir)
            old_home = os.environ.get("HOME")
            try:
                os.environ["HOME"] = str(home)
                # Force re-import in a clean sub-interpreter context is hard; reload instead.
                import importlib
                importlib.reload(spt_stash)
                self.assertFalse((home / ".cache" / "spt-mod-manager").exists())
                self.assertFalse((home / ".config" / "spt-mod-manager").exists())
                self.assertFalse((home / "Games" / "SPT" / ".staged").exists())
            finally:
                os.environ["HOME"] = old_home or "/home/jon"

    def test_app_stylesheet(self):
        """Test global QSS stylesheet generation."""
        from PySide6.QtWidgets import QApplication

        from spt_stash.ui import styles
        self._app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as d, mock.patch.object(styles, "CACHE_DIR", Path(d)):
            qss = styles.get_app_stylesheet()
            self.assertTrue((Path(d) / "combo-arrow.png").is_file())  # the dropdown arrow is drawn into the cache
            self.assertIn(f'image: url("{Path(d).as_posix()}/combo-arrow.png")', qss)  # quoted: a cache folder may hold spaces
        self.assertIn("#sidebar", qss)
        self.assertIn("QPushButton[role=\"primary\"]", qss)
        self.assertIn("QCheckBox", qss)
        # dropdown lists and menus highlight the item under the mouse
        self.assertIn("QComboBox QAbstractItemView::item:hover", qss)
        self.assertIn("QMenu::item:selected", qss)

    def test_dropdown_popup_ignores_a_light_system_palette(self):
        """The popup frame paints from the system palette, so a light theme showed white bars around the list."""
        from PySide6.QtGui import QColor, QPalette
        from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

        from spt_stash.ui.styles import get_app_stylesheet
        from spt_stash.ui.widgets import ThemedComboBox
        self._app = QApplication.instance() or QApplication([])
        old_qss = self._app.styleSheet()
        self.addCleanup(self._app.setStyleSheet, old_qss)
        self._app.setStyleSheet(get_app_stylesheet())  # as in the real app: the bars only showed with the stylesheet on
        host = QWidget()  # in a layout, as in the sidebar
        combo = ThemedComboBox(host)
        combo.addItems(["Default"])
        QVBoxLayout(host).addWidget(combo)
        host.show()
        self._app.processEvents()
        frame = combo.view().parentWidget()
        light = QPalette(frame.palette())
        light.setColor(QPalette.Window, QColor("white"))
        light.setColor(QPalette.Base, QColor("white"))
        frame.setPalette(light)  # what a light system theme does to it
        frame.setAutoFillBackground(True)
        combo.showPopup()
        self._app.processEvents()
        img = combo.view().window().grab().toImage()
        edge = [QColor(img.pixel(img.width() // 2, y)).name() for y in (1, 3, img.height() - 4, img.height() - 2)]
        combo.hidePopup()
        host.close()
        self.assertNotIn("#ffffff", edge)  # the rows above and below the list

    def test_main_window_init(self):
        """Test MainWindow and toast manager initialization in headless Qt."""
        from PySide6.QtWidgets import QApplication

        from spt_stash.catalog import http
        from spt_stash.ui.main_window import SPTModManagerWindow
        self._app = QApplication.instance() or QApplication([])  # keep a reference so Qt does not tear it down
        self._own_request_log()
        offline = mock.patch.object(http.urllib.request, "urlopen", side_effect=OSError("offline"))  # it asks the Forge as it starts
        offline.start()
        self.addCleanup(offline.stop)
        win = SPTModManagerWindow()
        self.assertEqual(win.tabs.count(), 5)
        self.assertEqual(len(win.nav_buttons), 5)
        self.assertTrue(hasattr(win, "toast"))
        self.assertTrue(win.server_dot.text().strip())  # the status dot must actually have a glyph to color
        # Test toast helper methods
        win.toast.info("Testing headless toast")
        win.close()

    def test_adopt_unmanaged_mods(self):
        with tempfile.TemporaryDirectory() as d:
            live, staged = Path(d) / "live", Path(d) / "staged"
            (live / "ManualMod").mkdir(parents=True)
            (live / "spt").mkdir()
            self.assertEqual(links.adopt_unmanaged_mods(staged, live), 1)
            self.assertTrue((staged / "ManualMod").is_dir())
            self.assertTrue((live / "ManualMod").is_symlink())
            self.assertFalse((live / "spt").is_symlink())
            self.assertEqual(links.adopt_unmanaged_mods(staged, live), 0)

    def test_spt_core_plugins_are_never_mods(self):
        with tempfile.TemporaryDirectory() as d:
            live, staged = Path(d) / "live", Path(d) / "staged"
            core, taken = live / "sptushonka", staged / "sptushonka"
            core.mkdir(parents=True)
            (core / "core.dll").write_text("x")
            self.assertEqual(links.adopt_unmanaged_mods(staged, live), 0)
            for enabled in (True, False):  # an older version took it, and it may have been switched off since
                core.rename(taken)
                if enabled:
                    links.create_relative_symlink(taken, core)
                links.adopt_unmanaged_mods(staged, live)
                self.assertFalse(core.is_symlink() or taken.exists())
                self.assertEqual((core / "core.dll").read_text(), "x")
            taken.mkdir()  # SPT was unpacked again since: its own copy wins
            links.adopt_unmanaged_mods(staged, live)
            self.assertTrue((core / "core.dll").exists())

    def test_apply_spt_root_is_seen_by_consumers(self):
        from spt_stash.catalog import dependencies  # reads paths.STAGED_DIR at call time

        old = (paths.STAGED_DIR, paths.CLIENT_MODS_DIR)
        try:
            with tempfile.TemporaryDirectory() as d:
                paths.apply_spt_root(Path(d), Path(d) / "custom_stash")
                self.assertEqual(paths.STAGED_DIR, (Path(d) / "custom_stash").resolve())
                self.assertEqual(paths.CLIENT_MODS_DIR, Path(d).resolve() / "BepInEx" / "plugins")
                self.assertIs(dependencies.paths, paths)
        finally:
            paths.STAGED_DIR, paths.CLIENT_MODS_DIR = old

    def test_normalize_windows_paths(self):
        import zipfile

        from spt_stash.staging.workers import normalize_windows_paths

        with tempfile.TemporaryDirectory() as d:
            zp, out = Path(d) / "m.zip", Path(d) / "out"
            with zipfile.ZipFile(zp, "w") as z:
                z.writestr("BepInEx\\plugins\\", "")
                z.writestr("BepInEx\\plugins\\Mod\\Mod.dll", "x")
            with zipfile.ZipFile(zp) as z:
                z.extractall(out)
            self.assertEqual(normalize_windows_paths(out), 1)
            self.assertTrue((out / "BepInEx" / "plugins" / "Mod" / "Mod.dll").is_file())
            self.assertEqual([p.name for p in out.iterdir()], ["BepInEx"])

    def test_newer_release(self):
        from spt_stash.catalog.updates import newer_release

        self.assertEqual(newer_release({"tag_name": "v1.3.0", "html_url": "u"}, "1.2.2"), ("v1.3.0", "u"))
        self.assertIsNone(newer_release({"tag_name": "v1.2.2", "html_url": "u"}, "1.2.2"))
        self.assertIsNone(newer_release({"tag_name": "v1.2.1"}, "1.2.2"))
        self.assertIsNone(newer_release({}, "1.2.2"))

    def test_log_tail(self):
        from spt_stash.system.process import log_tail

        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "s.log"
            f.write_text("a\n\nb\nc\n", encoding="utf-8")
            self.assertEqual(log_tail(f, 2), "b\nc")
            self.assertEqual(log_tail(Path(d) / "missing.log"), "")

    def test_backslash_aliases(self):
        from spt_stash.staging.winpaths import create_backslash_aliases, find_backslash_failures

        with tempfile.TemporaryDirectory() as d:
            mod = Path(d) / "Mod"
            (mod / "database").mkdir(parents=True)
            (mod / "database" / "a.json").write_text("A")
            (mod / "database" / "b.json").write_text("B")
            # Wrapped like rich does at 80 columns: newline in the middle of the path
            log = f"Could not find file \n'{mod}/data\nbase\\a.json'.\n   at Interop.X"
            fixes = find_backslash_failures(log)
            self.assertEqual(fixes, [(mod, "database/a.json")])
            self.assertEqual(create_backslash_aliases(mod, "database/a.json"), 2)
            self.assertEqual((mod / "database\\b.json").read_text(), "B")
            self.assertEqual(create_backslash_aliases(mod, "database/a.json"), 0)  # idempotent
            self.assertEqual(find_backslash_failures("Could not find file '/nope/x\\y.json'"), [])

    def test_download_only_puts_nothing_in_the_game_until_it_is_enabled(self):
        import zipfile

        from spt_stash.staging.links import _purge_single, create_relative_symlink, held_game_files, mod_game_files
        from spt_stash.staging.workers import ModInstallerThread

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            game = root / "SPT"
            patches = {"STAGED_CLIENT": root / "stash/client", "STAGED_SERVER": root / "stash/server", "CLIENT_MODS_DIR": game / "BepInEx/plugins",
                       "SERVER_MODS_DIR": game / "SPT_Runtime/user/mods"}
            for k, p in patches.items():
                p.mkdir(parents=True)
                patch = mock.patch.object(paths, k, p)
                patch.start()
                self.addCleanup(patch.stop)

            def install(**kw):
                z = root / "m.zip"
                with zipfile.ZipFile(z, "w") as f:
                    f.writestr("BepInEx/plugins/Mod/Mod.dll", b"MZ")
                    f.writestr("BepInEx/patchers/ModPatch.dll", b"MZ")
                done = []
                t = ModInstallerThread(z, mod_info={"title": "Mod", "link": "https://sp-mod.com/mod/5/mod", "version": "1.0.0"}, **kw)
                t.finished.connect(lambda ok, msg: done.append((ok, msg)))
                t.run()
                self.assertTrue(done[0][0], done)

            staged, live, patcher = patches["STAGED_CLIENT"] / "Mod", patches["CLIENT_MODS_DIR"] / "Mod", game / "BepInEx/patchers/ModPatch.dll"
            install(enable=False)
            self.assertTrue((staged / "Mod.dll").exists())
            self.assertFalse(live.is_symlink() or patcher.exists())  # a patcher runs even without its plugin
            create_relative_symlink(staged, live)
            self.assertTrue((live / "Mod.dll").exists() and patcher.exists())
            self.assertEqual(mod_game_files(staged), ["BepInEx/patchers/ModPatch.dll"])
            patcher.unlink()
            install(enable=False)  # it was on: it stays on
            self.assertTrue(live.is_symlink() and patcher.exists())
            live.unlink()
            install(enable=False)
            self.assertTrue(held_game_files(staged).exists())
            _purge_single(staged, live)
            self.assertEqual(list(patches["STAGED_CLIENT"].iterdir()), [])

    def test_exported_zip_installs_again_with_its_details_and_without_the_forge(self):
        import zipfile

        from spt_stash.staging import export as X
        from spt_stash.staging import workers as W
        from spt_stash.staging.links import _purge_single, mod_game_files
        from spt_stash.staging.metadata import load_mod_meta

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            game, out = root / "SPT", root / "nas"
            dirs = {"STAGED_CLIENT": root / "stash/client", "STAGED_SERVER": root / "stash/server", "CLIENT_MODS_DIR": game / "BepInEx/plugins",
                    "SERVER_MODS_DIR": game / "SPT_Runtime/user/mods"}
            for k, p in dirs.items():
                p.mkdir(parents=True)
                patch = mock.patch.object(paths, k, p)
                patch.start()
                self.addCleanup(patch.stop)
            client, server = dirs["STAGED_CLIENT"] / "Mod", dirs["STAGED_SERVER"] / "ModServer"

            def install(z, **kw):
                done = []
                t = W.ModInstallerThread(z, **kw)
                t.finished.connect(lambda ok, msg: done.append((ok, msg)))
                t.run()
                self.assertTrue(done[0][0], done)

            z = root / "author.zip"
            with zipfile.ZipFile(z, "w") as f:
                for n in ("BepInEx/plugins/Mod/Mod.dll", "SPT_Runtime/user/mods/ModServer/config.json", "BepInEx/patchers/P.dll", "BepInEx/config/mod.cfg", "README.txt"):
                    f.writestr(n, n)
            link = "https://sp-mod.com/mod/5/mod"
            install(z, mod_info={"title": "Mod: X", "link": link, "version": "1.0.0", "creator": "Ann", "description": "<p>hi</p>", "category": "QoL"})
            (server / "config.json").write_text("mine")
            (server / "log.txt").write_text("made later")
            entry = {"title": "Mod: X", "link": link, "spt_versions": ["5.0.1"], "downloads": 9}
            with mock.patch.object(X, "catalog_entry", lambda _l: dict(entry)):
                dest = X.export_mod("Mod: X", [client, server], out, "5.0.1", [{"title": "Lib", "link": "https://sp-mod.com/mod/7/lib", "path": client}])
            self.assertEqual(dest.name, "Mod X 1.0.0.zip")
            with zipfile.ZipFile(dest) as f:
                self.assertEqual(sorted(f.namelist()), sorted(["spt-stash.json", "BepInEx/plugins/Mod/Mod.dll", "SPT_Runtime/user/mods/ModServer/config.json",
                                 "SPT_Runtime/user/mods/ModServer/log.txt", "BepInEx/patchers/P.dll", "BepInEx/config/mod.cfg", "README.txt"]))
                self.assertEqual(f.read("SPT_Runtime/user/mods/ModServer/config.json"), b"mine")
            self.assertFalse((game / "BepInEx/config").exists())
            self.assertEqual(X.export_mod("Mod: X", [client, server], out), dest)  # again: replaced
            dest2 = out / "Other 1.zip"
            dest2.write_bytes(b"somebody's file")
            self.assertEqual(X.export_mod("Other 1", [client], out).name, "Other 1 1.0.0.zip")
            with mock.patch.object(X, "catalog_entry", lambda _l: dict(entry)):
                X.export_mod("Mod: X", [client, server], out, "5.0.1", [{"title": "Lib", "link": "https://sp-mod.com/mod/7/lib"}])

            _purge_single(client, dirs["CLIENT_MODS_DIR"] / "Mod")
            _purge_single(server, dirs["SERVER_MODS_DIR"] / "ModServer")
            lookups = mock.Mock(side_effect=AssertionError("looked up"))
            with mock.patch.object(W, "find_best_catalog_match_global", lookups), mock.patch.object(W, "find_exact_catalog_match", lookups):
                install(dest)
            for part in (client, server):
                m = load_mod_meta(part)
                self.assertEqual((m["title"], m["version"], m["author"], m["link"], m["category"], m["description"]), ("Mod: X", "1.0.0", "Ann", link, "QoL", "<p>hi</p>"))
                self.assertEqual((m["forge"]["spt_versions"], m["forge"]["dependencies"][0]["title"]), (["5.0.1"], "Lib"))
            self.assertEqual(mod_game_files(client), ["BepInEx/patchers/P.dll"])
            self.assertTrue((game / "BepInEx/patchers/P.dll").exists() and not (client.parent / "spt-stash.json").exists())
            from spt_stash.catalog.dependencies import saved_dependencies

            with mock.patch("spt_stash.catalog.dependencies.check_dep_status", lambda *_: ("MISSING", None)):
                self.assertEqual([(d["title"], d["status"]) for d in saved_dependencies(load_mod_meta(client))], [("Lib", "MISSING")])
                self.assertEqual(saved_dependencies({"forge": {"dependencies": [3, {"link": 4}, {"link": "https://evil.example/mod/5/x"}]}}), [])
            self.assertIsNone(saved_dependencies({}))
            # a newer export of the same mod next to the old one, and one that was off
            live = (dirs["CLIENT_MODS_DIR"] / "Mod", dirs["SERVER_MODS_DIR"] / "ModServer")
            meta = load_mod_meta(client)
            W.save_mod_meta(client, {**meta, "version": "1.10.0"})
            W.save_mod_meta(server, {**meta, "version": "1.10.0"})
            for p in live:
                p.unlink()
            newer = X.export_mod("Mod: X", [client, server], out)
            self.assertEqual(X.newest_only([newer, dest2, dest]), [newer, dest2])
            self.assertEqual(X.newest_only([dest, dest2, newer]), [dest2, newer])
            install(newer)
            self.assertFalse(any(p.exists() for p in live))
            install(dest)
            self.assertTrue(all(p.exists() for p in live))
            self.assertEqual(X.profile_folder(out, "My/SPT: 5").name, "My SPT 5")
            with mock.patch.object(X, "catalog_entry", lambda _l: None):  # the Forge and its list are gone: the details still travel
                with zipfile.ZipFile(X.export_mod("Mod: X", [client, server], root / "nas2")) as f:
                    self.assertEqual(json.loads(f.read("spt-stash.json"))["forge"]["dependencies"][0]["title"], "Lib")
                    self.assertIn("README.txt", f.namelist())
            with self.assertRaises(X.Canceled):
                X.export_mod("Mod: X", [client, server], root / "nas3", stop=lambda: True)
            self.assertEqual(list((root / "nas3").iterdir()), [])

            # files an old version unpacked with Windows paths as their names
            odd = {dirs["STAGED_CLIENT"] / n: b for n, b in {"BepInEx\\plugins\\Old\\Old.dll": b"1", "SPT_Runtime\\user\\mods\\OldS\\config\\c.json": b"2", "BepInEx\\plugins\\": b""}.items()}
            for p, body in odd.items():
                p.write_bytes(body)
                W.save_mod_meta(p, {"title": "Old", "link": "https://sp-mod.com/mod/6/old", "version": "1.1.1", "creator": "Bo"})
            with zipfile.ZipFile(X.export_mod("Old", list(odd), out)) as f:
                self.assertEqual(sorted(f.namelist()), ["BepInEx/plugins/Old/Old.dll", "SPT_Runtime/user/mods/OldS/config/c.json", "spt-stash.json"])
                self.assertEqual(sorted(json.loads(f.read("spt-stash.json"))["parts"]), ["client/Old", "server/OldS"])
            self.assertEqual([X.is_leftover(p) for p in odd], [False, False, True])
            install(out / "Old 1.1.1.zip")
            self.assertEqual(load_mod_meta(dirs["STAGED_SERVER"] / "OldS")["author"], "Bo")

            (root / "x").mkdir()
            (root / "x/spt-stash.json").write_text(json.dumps({"parts": {"client/Mod": {"title": ["no"], "link": "https://evil.example/mod/5/x", "version": "1"}}, "forge": {"link": "https://evil.example"}}))
            self.assertEqual(X.take_info(root / "x"), ({"client/Mod": {"version": "1", "link": ""}}, True))
            for bad in ("nonsense", "[]", '{"parts": 3}'):
                (root / "x/spt-stash.json").write_text(bad)
                self.assertEqual(X.take_info(root / "x"), ({}, True))

    def test_needs_of_a_version_the_forge_lost_come_from_the_newest(self):
        from spt_stash.staging import needs as N

        asked = []

        def fetch(pairs, spt, tries=1):
            asked.append(list(pairs))
            return {p: [p] for p in pairs if p in ((1, "1.0.0"), (2, "3.0.0"))}

        metas = {"a": {"link": "l1"}, "b": {"link": "l2"}, "c": {"link": "l3"}}
        with (mock.patch.object(N, "fetch_dependencies_of", fetch), mock.patch.object(N, "load_mod_meta", metas.get),
              mock.patch.object(N, "catalog_entry", lambda link: {"l2": {"version": "3.0.0"}}.get(link))):
            got = N.fetch_needs({(1, "1.0.0"): ["a"], (2, "2.0.0"): ["b"], (3, "1.0.0"): ["c"]}, "4.1.6")
        self.assertEqual(got, {(1, "1.0.0"): [(1, "1.0.0")], (2, "2.0.0"): [(2, "3.0.0")]})
        self.assertEqual(len(asked), 2)

    def test_missing_files_from_the_forges_list(self):
        from spt_stash.staging.filecheck import missing_files
        from spt_stash.staging.links import keep_game_files

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            client, server = root / "client/mpstark-dynamicmaps", root / "server/mpstark-dynamicmaps"
            for p in (client / "Maps/a.svg", client / "DynamicMaps.dll", server / "config.json"):
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"x")
            vec = "EscapeFromTarkov_Data/Managed/Unity.VectorGraphics.dll"
            listed = ["BepInEx/plugins/mpstark-dynamicmaps/DynamicMaps.dll", "BepInEx/plugins/mpstark-dynamicmaps/maps/A.svg", "BepInEx\\plugins\\mpstark-dynamicmaps\\DynamicMaps.dll",
                      "SPT_Runtime/user/mods/mpstark-dynamicmaps/config.json", "BepInEx/plugins/mpstark-dynamicmaps/", "README.md", "LICENSE", vec]
            self.assertEqual(missing_files(listed, [client, server]), [vec])
            (root / "x" / vec).parent.mkdir(parents=True)
            (root / "x" / vec).write_bytes(b"x")
            keep_game_files(root / "x", client)
            self.assertEqual(missing_files(listed, [client, server]), [])
            (server / "config.json").unlink()
            self.assertEqual(missing_files(listed, [client, server]), ["SPT_Runtime/user/mods/mpstark-dynamicmaps/config.json"])
            self.assertEqual(missing_files(["mpstark-dynamicmaps/DynamicMaps.dll"], [client]), [])  # no folders around it

    def test_finding_installed_releases_and_their_file_lists(self):
        import urllib.error

        from spt_stash.catalog import forgecompat as F

        dl = "https://sp-mod.com/mod/download/{}/m/{}"
        two = [{"spt_version_constraint": "~5.0.0", "link": dl.format(1, "2.0.0/11")}, {"spt_version_constraint": "~4.1.2", "link": dl.format(1, "2.0.0/12")}]
        self.assertEqual(F.build_for({"link": "plain", "builds": two}, "4.1.6"), two[1]["link"])
        self.assertEqual(F.build_for({"link": "plain", "builds": two}, "5.0.1"), two[0]["link"])
        self.assertEqual(F.build_for({"link": "plain", "builds": two}, "3.11.0"), "plain")
        asked = []

        def api(path, **_):
            asked.append(path)
            if path.startswith("/mods?"):
                ids = [int(i) for i in re.search(r"filter\[id\]=([\d,]+)", path).group(1).split(",")]
                return [{"id": i, "versions": [{"id": i * 10, "version": "2.0.0", "link": dl.format(i, "2.0.0"), "content_length": 5, "builds": two if i == 1 else []}]} for i in ids if i != 3]
            if "filter[version]=9.9.9" in path:
                raise urllib.error.HTTPError(path, 404, "Not Found", {}, None)
            if "filter[version]=1.0.0" in path:
                return [{"id": 77, "version": "1.0.0", "link": dl.format(2, "1.0.0"), "content_length": None}]
            if path.endswith("/versions/404/file-tree"):
                raise urllib.error.HTTPError(path, 404, "Not Found", {}, None)
            return {"files": ["a/b.dll"]}

        with tempfile.TemporaryDirectory() as d, mock.patch.object(F, "api_get", api), mock.patch.object(paths, "CACHE_DIR", Path(d)):
            got = F.find_releases([(1, "2.0.0"), (4, "9.9.9"), (2, "1.0.0"), (3, "2.0.0")], "4.1.6")
            self.assertEqual(got, {(1, "2.0.0"): {"id": 10, "link": two[1]["link"], "size": 5}, (2, "1.0.0"): {"id": 77, "link": dl.format(2, "1.0.0"), "size": 0}})
            self.assertEqual(len(asked), 3)
            asked.clear()
            F.find_releases([(i, "2.0.0") for i in range(10, 110)], "4.1.6")
            self.assertEqual(len(asked), 2)  # 100 mods
            asked.clear()
            self.assertEqual([F.file_list(1, 10), F.file_list(1, 10), len(asked)], [["a/b.dll"], ["a/b.dll"], 1])
            self.assertEqual([F.file_list(1, 404), F.file_list(1, 404), len(asked)], [[], [], 3])

    def test_game_folder_files_are_tracked_per_mod(self):
        from spt_stash.staging.links import _purge_single, keep_game_files, mod_game_files, put_game_files

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            game, stash = root / "SPT", root / "stash/client"
            for k, p in {"STAGED_CLIENT": stash, "STAGED_SERVER": root / "stash/server", "CLIENT_MODS_DIR": game / "BepInEx/plugins"}.items():
                p.mkdir(parents=True)
                patch = mock.patch.object(paths, k, p)
                patch.start()
                self.addCleanup(patch.stop)
            pdir = game / "BepInEx/patchers"
            pdir.mkdir()
            (pdir / "spt.dll").write_bytes(b"spt's own")
            n = 0

            def install(mod, **files):
                nonlocal n
                n += 1
                src = root / f"x{n}/BepInEx/patchers"
                src.mkdir(parents=True)
                for name, body in files.items():
                    (src / f"{name}.dll").write_bytes(body)
                (stash / mod).mkdir(exist_ok=True)
                keep_game_files(root / f"x{n}", stash / mod)
                put_game_files(stash / mod)

            def there():
                return {p.stem: p.read_bytes() for p in pdir.iterdir()}

            def delete(mod):
                _purge_single(stash / mod, game / "BepInEx/plugins" / mod)

            own = {"spt": b"spt's own"}
            install("A", a=b"1", lib=b"L", spt=b"other")
            self.assertEqual(there(), {**own, "a": b"1", "lib": b"L"})  # never over a file that isn't ours
            self.assertEqual(len(mod_game_files(stash / "A")), 3)
            install("A", a=b"2", lib=b"L", spt=b"other")
            self.assertEqual(there()["a"], b"2")  # an update replaces its own file
            install("B", lib=b"L", b=b"1")
            delete("A")
            self.assertEqual(there(), {**own, "lib": b"L", "b": b"1"})  # B needs lib too
            install("B", lib=b"L")
            self.assertEqual(there(), {**own, "lib": b"L"})  # the update dropped b
            delete("B")
            self.assertEqual(there(), own)
            install("C", c=b"1")
            (pdir / "c.dll").write_bytes(b"changed by the user")
            delete("C")
            self.assertEqual(there(), {**own, "c": b"changed by the user"})
            self.assertEqual(list(stash.iterdir()), [])

    def test_everything_many_mods_need_in_one_request(self):
        from spt_stash.catalog import dependencies as D

        node = lambda i, v, deps=(): {"id": i, "name": f"Dep {i}", "slug": f"d{i}", "dependencies": list(deps),  # noqa: E731
                                      "latest_compatible_version": v and {"version": v, "link": f"https://sp-mod.com/mod/download/{i}/d/{v}"}}
        asked = []
        answer = {"1:1.0.0": [node(7, "2.0.0", [node(8, "3.0.0")])], "2:1.0.0": [node(7, "2.0.0"), node(9, None)]}
        with mock.patch.object(D, "api_get", lambda path, **k: asked.append(path) or answer), mock.patch.object(D, "check_dep_status", lambda *a: ("MISSING", None)):
            got = D.fetch_needed_by([(1, "1.0.0"), (2, "1.0.0"), (3, "1,4:2")], "5.0.1")
            self.assertEqual(len(asked), 1)
            self.assertNotIn("4%3A2", asked[0])
            self.assertEqual({i: (d.get("version"), d.get("resolved")) for i, d in got.items()}, {7: ("2.0.0", True), 8: ("3.0.0", True), 9: (None, None)})
            D.fetch_needed_by([(i, "1.0.0") for i in range(1, 251)], "5.0.1")
            self.assertEqual(len(asked), 4)

    def test_install_game_root_files(self):
        from spt_stash.staging.workers import install_game_root_files

        with tempfile.TemporaryDirectory() as d:
            ex, game = Path(d) / "ex", Path(d) / "game"
            (ex / "EscapeFromTarkov_Data" / "Managed").mkdir(parents=True)
            (ex / "EscapeFromTarkov_Data" / "Managed" / "New.dll").write_text("new")
            (ex / "EscapeFromTarkov_Data" / "Managed" / "Old.dll").write_text("from-mod")
            (ex / "BepInEx" / "plugins" / "M").mkdir(parents=True)
            (ex / "BepInEx" / "plugins" / "M" / "M.dll").write_text("m")
            (ex / "README.txt").write_text("r")
            (game / "EscapeFromTarkov_Data" / "Managed").mkdir(parents=True)
            (game / "EscapeFromTarkov_Data" / "Managed" / "Old.dll").write_text("original")
            added = install_game_root_files(ex, game)
            self.assertEqual(added, ["EscapeFromTarkov_Data/Managed/New.dll"])
            self.assertEqual((game / "EscapeFromTarkov_Data" / "Managed" / "Old.dll").read_text(), "original")
            self.assertFalse((game / "README.txt").exists())
            self.assertFalse((game / "BepInEx").exists())

    def test_external_env_restores_ld_library_path(self):
        from unittest import mock

        from spt_stash.system.procenv import external_env

        with mock.patch.dict(os.environ, {"LD_LIBRARY_PATH": "/tmp/_MEIx:/opt/mine", "LD_LIBRARY_PATH_ORIG": "/opt/mine"}):
            env = external_env()
            self.assertEqual(env["LD_LIBRARY_PATH"], "/opt/mine")
            self.assertNotIn("LD_LIBRARY_PATH_ORIG", env)
        with mock.patch.dict(os.environ, {"LD_LIBRARY_PATH": "/tmp/_MEIx"}, clear=False):
            os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
            with mock.patch.object(sys, "frozen", True, create=True):
                self.assertNotIn("LD_LIBRARY_PATH", external_env())  # bundle-only value: drop it
            self.assertEqual(external_env()["LD_LIBRARY_PATH"], "/tmp/_MEIx")  # source run: leave alone

    def test_bepinplugin_version_and_compare(self):
        from spt_stash.staging.versions import bepinplugin_version, detect_version, guess_version

        def sstr(x):
            return bytes([len(x)]) + x.encode()

        blob = b"junk\x00\x01\x00" + sstr("com.acme.thing") + sstr("Thing") + sstr("3.1.0") + b"\x00\x00tail"
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "Thing.dll").write_bytes(b"MZ" + blob)
            self.assertEqual(bepinplugin_version(Path(d) / "Thing.dll"), "3.1.0")
            self.assertEqual(detect_version(d, "Thing"), "3.1.0")
            (Path(d) / "Thing.dll").write_bytes(b"MZ no attribute here")
            self.assertEqual(detect_version(d, "Pappy-Thing-1.2.1"), "1.2.1")  # falls back to the name
            self.assertEqual(detect_version(d, "Thing"), "")  # genuinely unknown
        self.assertEqual(guess_version("Pappy-TacticalSelector-1.2.1.zip"), "1.2.1")
        self.assertEqual(guess_version("SAIN.4.5.1"), "4.5.1")  # dot-separated, as in SAIN.4.5.1.zip
        self.assertFalse(version.is_version_newer("1.8.0", "1.8.0.0"))  # same version
        self.assertTrue(version.is_version_newer("1.8.1", "1.8.0.0"))

    @staticmethod
    def _api_mod(i, updated="2026-01-01", ver="1.0.0", spt="4.1.6", name=None, **extra):
        return {
            "id": i, "name": name or f"Mod {i}", "detail_url": f"https://sp-mod.com/mod/{i}/m{i}", "teaser": f"Tea & <b>{i}</b>", "updated_at": updated,
            "published_at": "2025-01-01", "downloads": 5, "favourites_count": 2, "endorsements_count": 9, "owner": {"id": 1, "name": "tester"},
            "category": {"title": "Weapons"}, "thumbnail": "",
            "versions": [{"version": ver, "link": f"https://sp-mod.com/mod/download/{i}/m{i}/{ver}/77", "spt_version_constraint": spt}], **extra,
        }

    def test_api_entry(self):
        from spt_stash.catalog import workers as W

        known = ["5.0.1", "5.0.0", "4.1.7", "4.1.6", "4.0.13"]
        e = W.api_entry(self._api_mod(3, spt="~5.0.0 || ~4.1.6"), known)
        self.assertEqual((e["title"], e["creator"], e["category"], e["version"]), ("Mod 3", "tester", "Weapons", "1.0.0"))
        self.assertEqual((e["spt_version"], e["spt_versions"]), ("SPT 4.1.7 / 5.0.1", ["4.1.6", "4.1.7", "5.0.0", "5.0.1"]))
        self.assertTrue(version.spt_compatible("SPT 4.1.6", e["spt_version"]) and version.spt_compatible("SPT 5.0.1", e["spt_version"]))
        self.assertEqual((e["favorites"], e["endorsements"]), (2, 9))
        self.assertEqual(e["description"], "<p>Tea &amp; &lt;b&gt;3&lt;/b&gt;</p>")  # shown as text, never as markup
        self.assertEqual((e["author_url"], e["fika_status"]), ("https://sp-mod.com/user/1/tester", "Unknown"))
        gap = W.api_entry(self._api_mod(3, spt="4.1.4 || 4.1.5"), known)  # versions missing from the Forge's own list
        self.assertEqual((gap["spt_version"], gap["spt_versions"]), ("SPT 4.1.5", ["4.1.4", "4.1.5"]))
        self.assertIsNone(W.api_entry(self._api_mod(3, versions=[]), known))  # nothing to install
        self.assertIsNone(W.api_entry(self._api_mod(3, detail_url="https://evil.example/mod/3/x"), known))
        bad = self._api_mod(3)
        bad["versions"][0]["link"] = "https://evil.example/x.zip"
        self.assertEqual(W.api_entry(bad, known)["download_url"], "")  # only the Forge's own links reach the downloader
        self.assertNotIn("source_code", e)
        links = [{"url": "javascript:alert(1)"}, {"url": "https://github.com/a/b"}, {"url": "https://codeberg.org/a/b"}]
        src = W.api_entry(self._api_mod(3, source_code_links=links, license={"name": "MIT"}), known)
        self.assertEqual((src["source_code"], len(src["source_links"]), src["license"]), ("https://github.com/a/b", 2, "MIT"))

    def test_a_saved_link_beats_a_look_alike_name(self):
        from spt_stash.catalog import matching as M

        def entry(i, title, ver, desc):
            return {"title": title, "link": f"https://sp-mod.com/mod/{i}/{title.lower()}", "version": ver, "description": desc}

        mods = [entry(1, "Aster", "1.1.0", "<p>A trader for you</p>"), entry(2, "Quartermaster", "0.1.0", "<p>Sell everything</p>")]
        with mock.patch.object(M, "_catalog", lambda: (M._names(mods), {M.mod_id_from_link(m["link"]): m for m in mods})):
            self.assertIsNone(M.find_best_catalog_match_global("ZZMasterProgressionThing"))  # has "aster" in it
            good = {"link": mods[1]["link"], "version": "0.1.0", "description": "<p>Sell everything</p>"}
            self.assertEqual(M.installed_entry(good, "Aster")["title"], "Quartermaster")
            self.assertIsNone(M.installed_entry({"link": "https://sp-mod.com/mod/9/gone"}, "Aster"))  # left the Forge
            self.assertIsNone(M.original_entry(good))
            self.assertEqual(M.original_entry({**good, "link": mods[0]["link"]})["title"], "Quartermaster")
            self.assertEqual(M.original_entry({**good, "link": mods[0]["link"], "description": "x https://sp-mod.com/mod/2/q"})["title"], "Quartermaster")
            self.assertIsNone(M.original_entry({**good, "link": mods[0]["link"], "description": "<p>An old teaser of Aster</p>"}))

    def test_sources_are_kept_in_the_stash(self):
        from spt_stash.staging import needs as N
        from spt_stash.staging.metadata import load_mod_meta, save_mod_meta

        link = "https://sp-mod.com/mod/3/m3"
        with tempfile.TemporaryDirectory() as d:
            part = Path(d) / "Mod3"
            part.mkdir()
            deps = [{"title": "Lib", "link": "https://sp-mod.com/mod/7/lib"}]
            save_mod_meta(part, {"title": "Mod 3", "link": link, "version": "1.0.0", "forge": {"link": link, "dependencies": deps}})
            entry = {"link": link, "title": "Mod 3", "source_code": "https://github.com/a/b", "license": "MIT"}
            with mock.patch.object(N, "stash_by_release", lambda: {(3, "1.0.0"): [part]}):
                with mock.patch.object(N, "catalog_entry", lambda _: dict(entry)):
                    N.save_sources()
                with mock.patch.object(N, "catalog_entry", lambda _: None):  # gone from the Forge
                    N.save_sources()
            forge = load_mod_meta(part)["forge"]
            self.assertEqual((forge["source_code"], forge["license"], forge["dependencies"]), ("https://github.com/a/b", "MIT", deps))

    def test_spt_versions_matching(self):
        known = ["3.11.4", "4.0.0", "4.0.10", "4.0.13", "4.1.0", "4.1.1", "4.1.3", "4.1.6", "4.1.7", "5.0.0", "5.0.1"]
        for text, want in (  # every one of these is written like this on the Forge
            ("4.1.6", ["4.1.6"]), (" 4.0.10 ", ["4.0.10"]), ("", []), (None, []), ("whatever", []),
            ("~4.1.3", ["4.1.3", "4.1.6", "4.1.7"]), ("~4.1. > 4.1.1", ["4.1.3", "4.1.6", "4.1.7"]),
            ("~4.0 <4.1.0", ["4.0.0", "4.0.10", "4.0.13"]), ("~4 <4.1.0", ["4.0.0", "4.0.10", "4.0.13"]), (">=4.0 <4.1.0", ["4.0.0", "4.0.10", "4.0.13"]),
            ("4.0.X", ["4.0.0", "4.0.10", "4.0.13"]), ("5.0.* || 4.0.*", ["4.0.0", "4.0.10", "4.0.13", "5.0.0", "5.0.1"]),
            ("5.0.0 - 5.0.1", ["5.0.0", "5.0.1"]), (">=5.0.0 <=5.0.1", ["5.0.0", "5.0.1"]), ("~5.0.0 || ~4.1.6", ["4.1.6", "4.1.7", "5.0.0", "5.0.1"]),
            ("4.1.6, 4.1.7", ["4.1.6", "4.1.7"]), ("^4.1.6", ["4.1.6", "4.1.7"]), ("4.0.0 - 4.1", known[1:9]), ("*", known), (">4.1.6 <4.1.6", []),
        ):
            self.assertEqual(version.spt_versions_matching(text, known), want, text)
        self.assertEqual(version.spt_badge(["4.1.6"]), "SPT 4.1.6")
        self.assertEqual(version.spt_badge([]), "")

    def test_spt_updates_stay_in_the_installed_line(self):
        known = ["5.0.1", "5.0.0", "4.1.10", "4.1.7", "4.1.6", "4.0.14"]
        for have, want in (("SPT 5.0.0", "5.0.1"), ("SPT 5.0.1", None), ("SPT 4.1.6", "4.1.10"), ("SPT 4.1.10", None),
                           ("SPT 4.0.9", "4.0.14"), ("SPT 3.11.4", None), (None, None)):
            self.assertEqual(version.newer_spt_patch(have, known), want, have)
        self.assertIsNone(version.newer_spt_patch("SPT 4.1.6", []))

    def test_spt_release_link_comes_from_the_forge_and_only_goes_to_github(self):
        from spt_stash.catalog import workers as W

        every = "https://github.com/SP-Tushonka/build/releases"
        with tempfile.TemporaryDirectory() as d, mock.patch.object(paths, "CATALOG_CACHE_FILE", Path(d) / "catalog.json"):
            self.assertEqual(W.spt_release_url("5.0.1"), every)
            (Path(d) / "spt_releases.json").write_text(json.dumps({"5.0.1": every + "/tag/5.0.1", "5.0.0": "https://evil.example/x", "4.1.6": None}))
            self.assertEqual([W.spt_release_url(v) for v in ("5.0.1", "5.0.0", "4.1.6")], [every + "/tag/5.0.1", every, every])

    def _forge(self, d, mods, versions=("5.0.1", "4.1.6"), per=2):
        """A stand-in for the Forge's API over `mods` (a dict: SPT version or 'all' -> its mods), and the URLs it was asked for."""
        import urllib.parse

        calls = []

        def fake(url, timeout=8, tries=4, on_wait=None, stop=None):
            calls.append(url)
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
            if "/spt/versions" in url:
                items = [{"version": v, "mod_count": 1} for v in versions]
            else:
                line = q.get("filter[spt_version]", "all").strip("~")  # '~4.1.0' asks for the whole line
                items = mods[line if line in mods else next(k for k in mods if k.split(".")[:2] == line.split(".")[:2])]
                if "filter[id]" in q:
                    items = [m for m in items if str(m["id"]) in q["filter[id]"].split(",")]
                if "query" in q:
                    items = [m for m in items if q["query"].split()[0].lower() in m["name"].lower()]
                items = sorted(items, key=lambda m: m["updated_at"], reverse=True)
            n = int(q["page"])
            body = {"success": True, "data": items[(n - 1) * per:n * per], "meta": {"last_page": max(1, -(-len(items) // per)), "total": len(items)}}
            return mock.Mock(read=lambda: json.dumps(body).encode())

        from spt_stash.catalog import forgecompat as F
        from spt_stash.catalog import workers as W

        for p in (mock.patch.object(paths, "CATALOG_CACHE_FILE", Path(d) / "catalog.json"), mock.patch.object(paths, "STAGED_CLIENT", Path(d) / "client"),
                  mock.patch.object(paths, "STAGED_SERVER", Path(d) / "server"), mock.patch.object(F, "urlopen_retry", fake), mock.patch.object(W, "PAGE_DELAY", 0)):
            p.start()
            self.addCleanup(p.stop)
        return calls

    def _load(self, scope, **attrs):
        from spt_stash.catalog import workers as W

        t, out = W.CatalogThread(scope), {"fetched": [], "page": [], "error": []}
        for k, v in attrs.items():
            setattr(t, k, v)
        t.fetched.connect(out["fetched"].append)
        t.page.connect(lambda *a: out["page"].append(a))
        t.error.connect(out["error"].append)
        t.run()
        return out

    def test_catalog_load_sync_and_scopes(self):
        from spt_stash.catalog import workers as W

        ids = lambda mods: [W.mod_id_from_link(m["link"]) for m in mods]  # noqa: E731
        with tempfile.TemporaryDirectory() as d:
            forge = {"4.1.6": [self._api_mod(i, f"2026-01-{i:02d}") for i in range(1, 6)], "all": [self._api_mod(i, f"2026-01-{i:02d}") for i in range(1, 9)]}
            calls = self._forge(d, forge)
            self.assertIsNone(W.scope_ids("4.1.6"))
            out = self._load("4.1.6")
            self.assertEqual(out["error"], [])
            self.assertEqual([(len(p[1][0]), p[2]) for p in out["page"]], [(2, 5), (4, 5), (5, 5)])  # shown as it loads, with the Forge's total
            self.assertEqual(ids(out["fetched"][-1]), [5, 4, 3, 2, 1])
            self.assertEqual(W.scope_ids("4.1.6"), {1, 2, 3, 4, 5})
            self.assertEqual(W.spt_versions(), ["5.0.1", "4.1.6"])
            self.assertTrue(all("filter[spt_version]=~4.1.0" in u for u in calls if "/mods?" in u))
            # nothing new: one page. An updated and a new mod: only as far as what was already here
            calls.clear()
            out = self._load("4.1.6")
            self.assertEqual((len(calls), out["page"]), (1, []))
            forge["4.1.6"][0] = self._api_mod(1, "2026-02-01", ver="2.0.0", name="Renamed", detail_url="https://sp-mod.com/mod/1/renamed")
            forge["4.1.6"].append(self._api_mod(9, "2026-02-02"))
            out = self._load("4.1.6")
            self.assertEqual(ids(out["fetched"][-1]), [9, 5, 4, 3, 2, 1])
            self.assertEqual([(m["title"], m["version"]) for m in out["fetched"][-1]][-1], ("Renamed", "2.0.0"))
            self.assertEqual(W.scope_ids("4.1.6"), {1, 2, 3, 4, 5, 9})
            # another version is a list of its own, and what was here stays
            forge["all"] = forge["4.1.6"] + [self._api_mod(i, "2020-01-01", spt="3.11.4") for i in (6, 7)]
            out = self._load(W.ALL)
            self.assertEqual((W.scope_ids(W.ALL), W.scope_ids("4.1.6")), ({1, 2, 3, 4, 5, 6, 7, 9}, {1, 2, 3, 4, 5, 9}))
            # a mod the Forge took down leaves the list with the next full load
            del forge["4.1.6"][1]
            self._load("4.1.6")
            self.assertIn(2, W.scope_ids("4.1.6"))
            self._load("4.1.6", force_refresh=True)
            self.assertNotIn(2, W.scope_ids("4.1.6"))
            saved = json.loads((Path(d) / "catalog_scopes.json").read_text())
            saved["4.1.6"]["full"] -= (W.FULL_REFRESH_DAYS + 1) * 86400
            (Path(d) / "catalog_scopes.json").write_text(json.dumps(saved))
            self.assertEqual(len(self._load("4.1.6")["page"]), 3)  # due again
            saved = json.loads((Path(d) / "catalog_scopes.json").read_text())
            self.assertTrue(W.has_links("4.1.6"))
            del saved["4.1.6"]["format"]  # as 1.6.3 saved it: its entries lack author links and Fika
            (Path(d) / "catalog_scopes.json").write_text(json.dumps(saved))
            self.assertTrue(W.has_links("4.1.6"))  # the list of every version, loaded above, has them
            with mock.patch.object(W, "ALL", "not loaded"):
                self.assertFalse(W.has_links("4.1.6"))
            self.assertEqual((len(self._load("4.1.6")["page"]), len(self._load("4.1.6")["page"])), (3, 0))  # once
            # an unknown installed version gets the newest one the Forge has
            forge["5.0.1"] = [self._api_mod(20, spt="5.0.1")]
            self._load(None)
            self.assertEqual(W.scope_ids("5.0.1"), {20})

    def test_mods_for_another_patch_of_the_line_are_kept_apart(self):
        from spt_stash.catalog import workers as W

        self.assertEqual(version.same_spt_line(["4.1.6", "5.0.0", "5.0.1", "5.1.0"], "5.0.1"), ["5.0.0", "5.0.1"])
        self.assertEqual(version.same_spt_line(None, "5.0.1"), [])
        known = ("5.1.0", "5.0.1", "5.0.0", "4.1.6")
        with tempfile.TemporaryDirectory() as d:
            older = self._api_mod(3)  # the newest release is for 5.1 only, an older one for 5.0.0
            older["versions"] = [{"version": v, "link": f"https://sp-mod.com/mod/download/3/m3/{v}/1", "spt_version_constraint": s} for v, s in (("2.0.0", "~5.1.0"), ("1.0.0", "5.0.0"))]
            fits_old = self._api_mod(4)  # likewise, but the older one is for 5.0.1
            fits_old["versions"] = [dict(older["versions"][0]), {**older["versions"][1], "spt_version_constraint": "~5.0.0"}]
            forge = {"5.0.1": [self._api_mod(1, spt="~5.0.0"), self._api_mod(2, spt="5.0.0"), older, fits_old]}
            self._forge(d, forge, versions=known)
            out = self._load("5.0.1")
            self.assertEqual(out["error"], [])
            self.assertEqual((W.scope_ids("5.0.1"), W.near_ids("5.0.1")), ({1, 4}, {2, 3}))
            self.assertEqual(sum(map(len, out["page"][-1][1])), 4)
            entry = next(m for m in out["fetched"][-1] if W.mod_id_from_link(m["link"]) == 3)
            self.assertEqual((entry["spt_versions"], entry["spt_all"]), (["5.1.0"], ["5.0.0", "5.1.0"]))
            # the author marks it for 5.0.1 too: it moves over with the next short refresh
            forge["5.0.1"][1] = self._api_mod(2, "2026-02-01", spt="~5.0.0")
            self._load("5.0.1")
            self.assertEqual((W.scope_ids("5.0.1"), W.near_ids("5.0.1")), ({1, 2, 4}, {3}))
            # nothing is marked for your version yet, as on the day a patch comes out: still a list
            forge["5.0.1"] = [self._api_mod(2, spt="5.0.0")]
            self.assertEqual(self._load("5.0.1", force_refresh=True)["error"], [])
            self.assertEqual((W.scope_ids("5.0.1"), W.near_ids("5.0.1"), W.near_ids("4.1.6")), (set(), {2}, set()))

    def test_catalog_load_that_does_not_finish_saves_nothing(self):
        from spt_stash.catalog import forgecompat as F
        from spt_stash.catalog import workers as W

        with tempfile.TemporaryDirectory() as d:
            self._forge(d, {"4.1.6": [self._api_mod(i, f"2026-01-{i:02d}") for i in range(1, 6)], "5.0.1": []})
            real, n = F.urlopen_retry, []

            def dies(url, **kw):
                n.append(url)
                if len(n) == 3:
                    raise OSError("offline")
                return real(url, **kw)

            old = {"title": "Old", "link": "https://sp-mod.com/mod/50/old", "version": "1", "spt_version": ""}
            paths.CATALOG_CACHE_FILE.write_text(json.dumps([old]))
            with mock.patch.object(F, "urlopen_retry", dies):
                out = self._load("4.1.6")
            self.assertEqual((out["error"], [m["title"] for m in out["fetched"][0]]), (["offline"], ["Old"]))  # the saved list is still shown
            self.assertEqual((W.scope_ids("4.1.6"), json.loads(paths.CATALOG_CACHE_FILE.read_text())), (None, [old]))
            self.assertTrue(self._load("5.0.1")["error"])  # an empty answer is not taken for the list
            self.assertIsNone(W.scope_ids("5.0.1"))
            paths.CATALOG_CACHE_FILE.write_text("{broken")
            self.assertEqual(len(self._load("4.1.6")["fetched"][-1]), 5)

    def test_installed_mods_are_looked_up_whatever_the_version(self):
        with tempfile.TemporaryDirectory() as d:
            other = [self._api_mod(70, spt="3.11.4"), self._api_mod(71, spt="3.11.4", name="Quest Tracker"), self._api_mod(72, spt="3.11.4", name="Quest Tracker Extended"),
                     self._api_mod(73, spt="3.11.4")]
            calls = self._forge(d, {"4.1.6": [self._api_mod(1)], "all": [self._api_mod(1), *other]}, per=50)
            for name, meta in (("Linked", {"link": "https://sp-mod.com/mod/70/old-name"}), ("Drakia-QuestTracker", None), ("NotOnTheForge", None),
                               ("Pinned", {"link": "https://sp-mod.com/mod/73/x", "check_updates": False}), ("Mod 1", None)):
                (Path(d) / "client" / name).mkdir(parents=True)
                if meta:
                    metadata.save_mod_meta(Path(d) / "client" / name, meta)
            titles = [m["title"] for m in self._load("4.1.6")["fetched"][-1]]
            self.assertEqual(titles, ["Quest Tracker", "Mod 70", "Mod 1"])  # by id, by name (only an equal one), and the pinned one not at all
            self.assertEqual(len([u for u in calls if "&query=" in u]), 2)
            calls.clear()
            self._load("4.1.6")
            self.assertEqual([u for u in calls if "&query=" in u], [])  # a name with no answer is not asked again on every start

    def test_catalog_entry_by_link(self):
        from spt_stash.catalog.matching import catalog_entry

        with tempfile.TemporaryDirectory() as d, mock.patch.object(paths, "CATALOG_CACHE_FILE", Path(d) / "catalog.json"):
            self.assertIsNone(catalog_entry("https://sp-mod.com/mod/5/a"))
            paths.CATALOG_CACHE_FILE.write_text(json.dumps([{"title": "A", "link": "https://sp-mod.com/mod/5/new-name"}]))
            self.assertEqual(catalog_entry("https://sp-mod.com/mod/5/old-name")["title"], "A")
            self.assertIsNone(catalog_entry(""))

    def test_the_forge_is_told_who_is_asking(self):
        from spt_stash.catalog import http

        self._own_request_log()
        sent = []
        with mock.patch.object(http.urllib.request, "urlopen", lambda req, **kw: sent.append(req.headers)):
            http.urlopen_with_certs("https://sp-mod.com/api/v0/mods?page=1")
            http.urlopen_with_certs("https://sp-mod.com/mod/download/1/x/1.0.0")
        self.assertEqual([h for h in sent], [{"User-agent": f"SPT-Stash/{version.__version__}"}] * 2)

    def test_a_long_pause_the_forge_asks_for_is_kept(self):
        import io
        import urllib.error

        from spt_stash.catalog import http

        sent, now = [], [1000.0]

        def refuse(req, **kw):
            sent.append(req.full_url)
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many", {"Retry-After": "3588"}, io.BytesIO(b""))

        self._own_request_log()
        with mock.patch.object(http.urllib.request, "urlopen", refuse), mock.patch.object(http.time, "time", lambda: now[0]), \
                mock.patch.object(http.time, "sleep", side_effect=AssertionError("must not wait it out")):
            for _ in range(3):
                with self.assertRaises(http.ForgeBusy) as got:
                    http.urlopen_retry("https://sp-mod.com/api/v0/mods?page=1")
            self.assertEqual(str(got.exception), "The Forge asked us to wait about 60 minutes.")
            self.assertEqual(len(sent), 1)  # asked once, then left alone
            with self.assertRaises(urllib.error.HTTPError):
                http.urlopen_with_certs("https://github.com/x")  # others are not affected
            self.assertEqual(len(sent), 2)
            now[0] += 3600
            with self.assertRaises(http.ForgeBusy):
                http.urlopen_with_certs("https://sp-mod.com/api/v0/mods?page=1")
            self.assertEqual(len(sent), 3)  # the pause is over: it asks again

    def test_descriptions_stay_under_the_limits(self):
        import io

        from spt_stash.catalog import dependencies, http

        now, sent = [1_000_000.0], []

        def answer(req, **kw):
            sent.append(now[0])
            return io.BytesIO(b'{"success": true, "data": {"description": "<p>Hi</p>"}}')

        self._own_request_log()
        with mock.patch.object(http.urllib.request, "urlopen", answer), mock.patch.object(http.time, "time", lambda: now[0]), \
                mock.patch.object(http.time, "sleep", lambda s: now.__setitem__(0, now[0] + s)):
            for i in range(50):
                self.assertEqual(dependencies.fetch_about(f"https://sp-mod.com/mod/{i + 1}"), {"about": "<p>Hi</p>"})
            self.assertGreaterEqual(min(b - a for a, b in zip(sent, sent[1:])), 60 / http.PER_MINUTE)
            with mock.patch.object(http, "PER_DAY", 50), self.assertRaises(http.ForgeBusy):
                dependencies.fetch_about("https://sp-mod.com/mod/51")
            self.assertEqual(len(sent), 50)  # over the day's share: not sent at all
            http._pause("https://sp-mod.com/api/v0/x", 3600)
            with self.assertRaises(http.ForgeBusy):
                dependencies.fetch_about("https://sp-mod.com/mod/51")
            self.assertEqual(len(sent), 50)

    def _own_request_log(self):
        from spt_stash.catalog import http

        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for p in (mock.patch.object(paths, "CACHE_DIR", Path(d.name)), mock.patch.object(http, "_memory", {})):
            p.start()
            self.addCleanup(p.stop)
        return Path(d.name) / "forge_requests.json"

    def _forge_clock(self, answer=lambda url: None):
        """A clock that only moves when something sleeps, and the times at which requests went out on it."""
        from spt_stash.catalog import http

        now, sent = [1_000_000.0], []

        def send(url, timeout):
            sent.append(now[0])
            now[0] += 0.05
            return answer(url)

        for p in (mock.patch.object(http, "_urlopen", send), mock.patch.object(http.time, "time", lambda: now[0]),
                  mock.patch.object(http.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))):
            p.start()
            self.addCleanup(p.stop)
        return now, sent

    def test_api_requests_stay_under_the_forges_limit_per_minute(self):
        from spt_stash.catalog import http

        for broken_cache in (False, True):
            log = self._own_request_log()
            now, sent = self._forge_clock()
            if broken_cache:
                paths.CACHE_DIR = log / "missing"  # _own_request_log puts it back
            for i in range(300):
                http.urlopen_with_certs("https://sp-mod.com/api/v0/mods")
                if i % 70 == 0 and not broken_cache:
                    http._memory.clear()  # the app was started again: what it sent before still counts
            busiest = max(sum(t <= x < t + 60 for x in sent) for t in sent)
            self.assertLessEqual(busiest, 20)
            self.assertGreaterEqual(min(b - a for a, b in zip(sent, sent[1:])), 3)  # no bursts
            n = len(sent)
            before = now[0]
            for _ in range(200):
                http.urlopen_with_certs("https://sp-mod.com/mod/download/1/x/1.0.0")
                http.urlopen_with_certs("https://github.com/x")
            self.assertEqual(len(sent), n + 400)
            self.assertLess(now[0] - before, 21)  # downloads and other sites don't wait

    def test_api_requests_stop_before_the_forges_daily_ban(self):
        from spt_stash.catalog import http

        self.assertLess(http.PER_DAY, 1500)
        self._own_request_log()
        now, sent = self._forge_clock()
        with mock.patch.object(http, "PER_DAY", 200), self.assertRaises(http.ForgeBusy) as got:
            for _ in range(300):
                http.urlopen_with_certs("https://sp-mod.com/api/v0/mods")
        self.assertEqual(len(sent), 200)
        self.assertTrue(str(got.exception).startswith("SPT Stash stopped asking"), str(got.exception))
        now[0] += 86400
        http.urlopen_with_certs("https://sp-mod.com/api/v0/mods")

    def test_a_block_or_ban_is_remembered_after_a_restart(self):
        import io
        import urllib.error

        from spt_stash.catalog import http

        for code, body, says in ((429, b'{"code": "RATE_LIMITED", "message": "Too <b>many</b> requests."}', 'The Forge asked us to wait about 60 minutes. It said: "Too b many /b requests."'),
                                 (403, b'{"code": "API_BANNED"}', "The Forge banned your network")):
            self._own_request_log()

            def refuse(url, code=code, body=body):
                raise urllib.error.HTTPError(url, code, "no", {}, io.BytesIO(body))

            now, sent = self._forge_clock(refuse)
            for _ in range(3):
                with self.assertRaises(http.ForgeBusy) as got:
                    http.urlopen_retry("https://sp-mod.com/api/v0/mods")
                http._memory.clear()
            self.assertTrue(str(got.exception).startswith(says), str(got.exception))
            self.assertEqual(len(sent), 1)
            self.assertEqual(json.loads((paths.CACHE_DIR / "forge_requests.json").read_text())["block"]["last_300s"], 1)
            now[0] += 3601
            with self.assertRaises(http.ForgeBusy):
                http.urlopen_retry("https://sp-mod.com/api/v0/mods")
            self.assertEqual(len(sent), 2)  # an hour later it looks again

    def test_waiting_for_a_turn_ends_when_the_app_closes(self):
        from spt_stash.catalog import http

        self._own_request_log()
        _, sent = self._forge_clock()
        for _ in range(http.PER_MINUTE):
            http.urlopen_with_certs("https://sp-mod.com/api/v0/mods")
        with self.assertRaises(InterruptedError):
            http.urlopen_with_certs("https://sp-mod.com/api/v0/mods", stop=lambda: True)
        http.this_thread.stop = lambda: True
        self.addCleanup(delattr, http.this_thread, "stop")
        with self.assertRaises(InterruptedError):
            http.urlopen_with_certs("https://sp-mod.com/api/v0/mods")
        self.assertEqual(len(sent), http.PER_MINUTE)

    def test_every_kind_of_pause_is_named(self):
        from spt_stash.catalog import http

        self._own_request_log()
        now, _sent = self._forge_clock()
        url, notes = "https://sp-mod.com/api/v0/mods", []
        tick = http.time.sleep

        def sleep(s):
            notes.append(http.pause_note())
            tick(s)

        with mock.patch.object(http.time, "sleep", sleep):
            for _ in range(5):
                http.urlopen_with_certs(url)
            self.assertEqual(set(notes), {""})  # the usual seconds in between
            notes.clear()
            with mock.patch.object(http, "PER_MINUTE", 2):
                http.urlopen_with_certs(url)
        self.assertEqual(notes[-1], "Going slowly to stay under the Forge's limit")
        self.assertEqual(http.pause_note(), "")  # gone once it goes on
        with http._waiting(now[0] + 20):
            self.assertEqual(http.pause_note(), "The Forge asked us to wait 20s")
        with mock.patch.object(http, "PER_DAY", 6):
            self.assertEqual(http.pause_note(), "Paused to stay under the Forge's daily limit. Back in about 24 hours")
        http._pause(url, 3600)
        self.assertEqual(http.pause_note(), "The Forge asked us to pause. Back in about 60 minutes")
        http._pause(url, 3600, "ban")
        self.assertIn("banned your network for now", http.pause_note())
        now[0] += 3601
        self.assertEqual(http.pause_note(), "")

    def test_two_running_copies_share_one_limit(self):
        import subprocess

        log = self._own_request_log()
        code = ("import sys; from pathlib import Path; from spt_stash import paths; from spt_stash.catalog import http; "
                "paths.CACHE_DIR = Path(sys.argv[1]); http.PER_MINUTE = 6000; http._urlopen = lambda *a: None; "
                "[http.urlopen_with_certs('https://sp-mod.com/api/v0/mods') for _ in range(15)]")
        root = Path(__file__).resolve().parent.parent
        copies = [subprocess.Popen([sys.executable, "-c", code, str(log.parent)], cwd=root) for _ in range(2)]
        self.assertEqual([c.wait(30) for c in copies], [0, 0])
        self.assertEqual(len(json.loads(log.read_text())["times"]), 30)

    def test_urlopen_retry_backs_off_on_429(self):
        import io
        import urllib.error
        from unittest import mock

        from spt_stash.catalog import http

        err = urllib.error.HTTPError("u", 429, "Too Many", {"Retry-After": "2"}, io.BytesIO(b""))
        waits = []
        with mock.patch.object(http, "urlopen_with_certs", side_effect=[err, "ok"]), mock.patch.object(
            http.time, "sleep", lambda s: waits.append(s)
        ):
            self.assertEqual(http.urlopen_retry("u", on_wait=lambda w: None), "ok")
        self.assertEqual(sum(waits), 2)  # honors Retry-After; slept in 0.25s slices so a stop request can cut in

    def test_manifest_round_trips_and_is_script_safe(self):
        preset = {
            "name": "Round Trip",
            "spt_version": "SPT 4.1.6",
            "mods": [{"name": "m", "title": "Evil </script><b>x</b>", "author": "a", "version": "1.0", "type": "Client", "link": ""}],
        }
        out = manifest.generate_html_stash_manifest(preset)
        m = re.search(r'<script id="(?:stash-)?manifest-data" type="application/json">\s*(\{.*?\})\s*</script>', out, re.DOTALL)
        self.assertIsNotNone(m)  # the importer's pattern finds what the exporter wrote
        self.assertEqual(json.loads(m.group(1))["mods"][0]["title"], "Evil </script><b>x</b>")
        self.assertEqual(out.count("</script>"), out.count("<script"))  # mod text did not close the data block

    def test_meta_keeps_update_flag_and_bundle_note(self):
        with tempfile.TemporaryDirectory() as d:
            mod = Path(d) / "Mod"
            mod.mkdir()
            metadata.save_mod_meta(mod, {"title": "T", "check_updates": False, "bundled_in": {"title": "Big Bundle"}})
            got = metadata.load_mod_meta(mod)
            self.assertIs(got["check_updates"], False)
            self.assertEqual(got["bundled_in"]["title"], "Big Bundle")
            metadata.save_mod_meta(mod, {"title": "T"})  # ordinary mods stay clean: no flag, no note
            self.assertNotIn("check_updates", metadata.load_mod_meta(mod))
            self.assertNotIn("bundled_in", metadata.load_mod_meta(mod))

    def test_exact_match_does_not_guess(self):
        from spt_stash.catalog.matching import find_exact_catalog_match

        cat = [
            {"title": "Project Refresh", "link": "https://sp-mod.com/mod/3456/project-refresh"},
            {"title": "Coop Quest Tracker", "link": "https://sp-mod.com/mod/1140/coop-quest-tracker"},
        ]
        with tempfile.TemporaryDirectory() as d:
            cache = Path(d) / "catalog.json"
            cache.write_text(json.dumps(cat))
            with mock.patch.object(paths, "CATALOG_CACHE_FILE", cache):
                self.assertEqual(find_exact_catalog_match("ProjectRefresh")["link"], cat[0]["link"])
                self.assertIsNone(find_exact_catalog_match("DrakiaXYZ-QuestTracker"))  # close, not equal: no match
                self.assertIsNone(find_exact_catalog_match("SAIN"))

    def test_dependency_status_uses_the_forge_link_and_clean_titles(self):
        from spt_stash.catalog import dependencies as D

        need = {"id": 2310, "name": "WTT - CommonLib", "slug": "wtt-commonlib", "detail_url": "https://sp-mod.com/mod/2310/wtt-commonlib"}
        asked = []

        def api(path, **kw):
            asked.append(path)
            if path.startswith("/mods/dependencies"):
                return {"1:1.0.0+b": [need]}  # 7:2.0.0 is not a release the Forge has
            if "/versions" in path:
                return [{"dependencies": [need], "virus_total_links": [{"url": "https://www.virustotal.com/x"}]}]
            return {"description": "<p onclick='x()'>Hi<img src='https://e.example/a.png'></p>", "guid": "a.b", "license": {"name": "MIT"},
                    "source_code_links": [{"url": "javascript:x"}, {"url": "https://github.com/a/b"}]}

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            old = (paths.STAGED_DIR, paths.STAGED_CLIENT, paths.STAGED_SERVER, paths.CLIENT_MODS_DIR, paths.SERVER_MODS_DIR)
            try:
                paths.apply_spt_root(root)
                for side in (paths.STAGED_CLIENT, paths.STAGED_SERVER):
                    side.mkdir(parents=True)
                # installed under folder names that look nothing like the Forge title
                for side, live, name in ((paths.STAGED_CLIENT, paths.CLIENT_MODS_DIR, "WTT-ClientCommonLib"),
                                         (paths.STAGED_SERVER, paths.SERVER_MODS_DIR, "WTT-ServerCommonLib")):
                    (side / name).mkdir()
                    metadata.save_mod_meta(side / name, {"title": "WTT - CommonLib", "link": "https://sp-mod.com/mod/2310/wtt-commonlib"})
                    live.mkdir(parents=True)
                    links.create_relative_symlink(side / name, live / name)
                D._index_cache = (0.0, {})
                with mock.patch.object(D, "api_get", api), mock.patch.object(D, "find_spt_root", lambda: root):
                    deps = D.fetch_mod_dependencies_sync({"link": "https://sp-mod.com/mod/1/self", "version": "1.0.0+b"})
                    self.assertEqual(len(asked), 1)  # only what it needs, for a mod that is just being turned on
                    self.assertTrue(asked[0].endswith("filter[version]=1.0.0%2Bb"))
                    entry = {"title": "Self", "link": "https://sp-mod.com/mod/1/self", "version": "1.0.0+b"}
                    D.fetch_mod_dependencies_sync(entry)
                    many = D.fetch_dependencies_of([(1, "1.0.0+b"), (7, "2.0.0")], "4.1.6")
                self.assertEqual((entry["about"], entry["guid"], entry["license"], entry["source_code"], entry["virustotal"]),
                                 ("<p>Hi</p>", "a.b", "MIT", "https://github.com/a/b", "https://www.virustotal.com/x"))
                self.assertEqual({k: [x["title"] for x in v] for k, v in many.items()}, {(1, "1.0.0+b"): ["WTT - CommonLib"]})
                self.assertIn("mods=1:1.0.0%2Bb,7:2.0.0&spt_version=4.1.6", asked[-1])
                self.assertEqual([x["title"] for x in deps], ["WTT - CommonLib"])
                self.assertEqual(deps[0]["status"], "ENABLED")  # found by Forge id, not by guessing the folder name
                self.assertEqual(D.check_dep_status("Something Else", "https://sp-mod.com/mod/9999/nope")[0], "MISSING")
                (paths.CLIENT_MODS_DIR / "WTT-ClientCommonLib").unlink()
                (paths.SERVER_MODS_DIR / "WTT-ServerCommonLib").unlink()
                D._index_cache = (0.0, {})
                self.assertEqual(D.check_dep_status("WTT - CommonLib", "https://sp-mod.com/mod/2310/x")[0], "STAGED_DISABLED")
            finally:
                paths.STAGED_DIR, paths.STAGED_CLIENT, paths.STAGED_SERVER, paths.CLIENT_MODS_DIR, paths.SERVER_MODS_DIR = old
                D._index_cache = (0.0, {})

    def test_author_description_is_cleaned(self):
        from spt_stash.catalog.authorhtml import clean_author_html as clean

        for raw, want in (
            (None, ""), ("a < b & c", "a &lt; b &amp; c"),
            ("<script>x()</script><style>p{}</style><p style='color:red' onclick='x()'>ok</p>", "<p>ok</p>"),
            ("<img src='https://e.example/x.png'><a href='https://x.example/?a=1&b=2'>go</a>", "<a href='https://x.example/?a=1&amp;b=2'>go</a>"),
            ("<a href='javascript:x()'>no</a> <a href='file:///etc/passwd'>no</a>", "no no"),
            ("<a href=\"https://x.example/'onx='\">q</a>", "<a href='https://x.example/&#x27;onx=&#x27;'>q</a>"),
            ("<h1>Big</h1><div class='tab-title'>Tab</div>", "<h4>Big</h4><h4>Tab</h4>"),
            ("<ul><li><p>one</p><p>two</p></li></ul>", "<ul><li>one<br/>two</li></ul>"),
            ("<b><i>open</b> after", "<b><i>open</i></b> after"), ("</p>stray<b>x", "stray<b>x</b>"),
        ):
            self.assertEqual(clean(raw), want, raw)

    def test_author_links(self):
        from spt_stash.catalog import matching as M

        self.assertEqual(M.author_url({"id": 7, "name": "Some One!"}), "https://sp-mod.com/user/7/some-one")
        self.assertEqual(M.author_url({"id": 7, "name": "作者"}), "https://sp-mod.com/user/7/author")
        self.assertEqual((M.author_url(None), M.author_url({"name": "x"})), ("", ""))
        with mock.patch.object(M, "find_best_catalog_match_global", lambda n: {"link": "https://sp-mod.com/mod/5/x", "creator": "A B"}):
            with mock.patch.object(M, "api_get", lambda path, **k: {"owner": {"id": 3, "name": "A B"}}):
                self.assertEqual(M.resolve_author_profile_url({"name": "X"}), "https://sp-mod.com/user/3/a-b")
            with mock.patch.object(M, "api_get", side_effect=OSError("offline")):
                self.assertEqual(M.resolve_author_profile_url({"name": "X"}), "https://sp-mod.com/mods?query=A%20B")

    def test_failed_dependency_fetch_is_reported(self):
        import io
        import urllib.error

        from spt_stash.catalog import dependencies as D

        err = urllib.error.HTTPError("u", 429, "Too Many", {"Retry-After": "0"}, io.BytesIO(b""))
        errors = []
        with mock.patch.object(D, "api_get", side_effect=err):
            self.assertEqual(D.fetch_mod_dependencies_sync({"link": "https://sp-mod.com/mod/5/x", "version": "1.0"}, errors=errors), [])
        self.assertEqual(errors, ["https://sp-mod.com/mod/5/x"])  # caller can tell "Forge said no" from "no dependencies"

    def test_list_7z_paths_parses_the_machine_readable_listing(self):
        from spt_stash.ui import dialogs

        # real `7z l -slt -ba` output from 7-Zip 25.01 (folders carry 'Attributes = D ...', no 'Folder =' line)
        out = (
            "Path = BepInEx\nSize = 0\nPacked Size = 0\nAttributes = D drwxr-xr-x\nCRC = \n\n"
            "Path = BepInEx/plugins\nSize = 0\nPacked Size = 0\nAttributes = D drwxr-xr-x\nCRC = \n\n"
            "Path = BepInEx/plugins/DrakiaXYZ-BigBrain.dll\nSize = 43520\nPacked Size = 16558\nAttributes = A -rw-r--r--\n\n"
            "Path = old/style\nFolder = +\n\n"  # older 7-Zip builds
        )
        done = mock.Mock(returncode=0, stdout=out, stderr="")
        with mock.patch.object(dialogs.subprocess, "run", return_value=done) as run:
            self.assertEqual(
                dialogs.list_7z_paths("x.7z"),
                ["BepInEx/", "BepInEx/plugins/", "BepInEx/plugins/DrakiaXYZ-BigBrain.dll", "old/style/"],
            )
        self.assertIn("-slt", run.call_args.args[0])  # never the human table with its banner
        with mock.patch.object(dialogs.subprocess, "run", return_value=mock.Mock(returncode=2, stdout="", stderr="boom")):
            with self.assertRaises(RuntimeError):
                dialogs.list_7z_paths("x.7z")

    def test_catalog_thread_stops_when_asked(self):
        from PySide6.QtWidgets import QApplication

        from spt_stash.catalog import forgecompat
        from spt_stash.catalog import workers as W

        self._qapp = QApplication.instance() or QApplication([])  # the window test shares this one: it must be a QApplication
        with tempfile.TemporaryDirectory() as d:
            cache = Path(d) / "catalog.json"
            cache.write_text(json.dumps([{"title": "A", "link": "https://sp-mod.com/mod/5/a", "version": "1", "spt_version": ""}]))
            with mock.patch.object(paths, "CATALOG_CACHE_FILE", cache):
                t = W.CatalogThread("4.1.6")

                def slow_page(url, **kw):  # a request that is still in flight when the window closes
                    while not t.isInterruptionRequested():
                        time.sleep(0.01)
                    raise InterruptedError

                patched = mock.patch.object(forgecompat, "urlopen_retry", slow_page)
                patched.start()
                self.addCleanup(patched.stop)
                t.start()
                time.sleep(0.3)
                t.requestInterruption()
                self.assertTrue(t.wait(3000), "the thread must finish when asked, not be killed")

    def test_spt_compatibility(self):
        ok = version.spt_compatible
        # (installed SPT, the Forge badge, allowed?) The badge is the HIGHEST version the release is listed for.
        cases = [
            ("SPT 4.1.6", "SPT 4.1.6", True),
            ("SPT 4.1.6", "SPT 4.1.5", False),  # nothing newer than 4.1.5 is supported: a sure no
            ("SPT 4.1.6", "SPT 4.1.3", False),
            ("SPT 4.1.3", "SPT 4.1.6", True),  # a maybe: the Forge check decides later
            ("SPT 4.1.6", "SPT 5.0.0", False),  # lowest major above the installed one
            ("SPT 5.0.1", "SPT 4.1.6", False),
            ("SPT 5.0.1", "SPT 5.0.1", True),
            ("SPT 5.0.1", "SPT 5", False),  # a bare major is read as 5.0.0
            ("SPT 4.1.6", "SPT 4.1.x", True),  # a wildcard covers every patch
            ("SPT 4.1.6", "4.0.0 - 4.1.6", True),
            ("SPT 4.1.6", "4.0.0 - 4.1.5", False),
            ("SPT 5.0.1", "SPT 4.0.0 - 5.0.0", False),  # highest end 5.0.0 is below 5.0.1
            ("SPT 4.1.6", "4.2.0 - 5.0.0", True),  # a maybe
            ("SPT 4.1.6", "SPT 4.2.0", True),
            ("SPT 6.0.0", "4.2.0 - 5.0.0", False),
            ("SPT 4.1.6", "", True),  # unknown on either side is never a reason to block
            ("", "SPT 5.0.0", True),
            (None, None, True),
            ("SPT 4.1.6", ">=4.1.0 <5", True),  # '<' is an exclusive upper bound
            ("SPT 5.0.1", ">=4.1.0 <5", False),
            ("SPT 4.1.6", "<5.0.0", True),
            ("SPT 4.1.6", "<4.1.6", False),
            ("SPT 4.1.6", "<=4.1.6", True),
            ("SPT 4.1.5", "<4.1.6", True),
            ("SPT 4.1.6", "<=5.0.0", True),  # '<=' only caps the range; it is not a lower end
            ("SPT 4.1.6", "<=4.1.5", False),
            ("SPT 4.1.6", ">=4.1.0 <=5.0.0", True),
            ("SPT 5.0.1", ">=4.1.0 <=5.0.0", False),
            ("SPT 4.1.6", ">=5.0.0 <=5.1.0", False),
        ]
        for installed, target, want in cases:
            with self.subTest(installed=installed, target=target):
                self.assertEqual(ok(installed, target), want)
        self.assertEqual(version.spt_versions_in("SPT 4.1.6"), [(4, 1, 6)])
        self.assertEqual(version.spt_versions_in("<5.0.0"), [(4, 999999, 999999)])
        self.assertEqual(version.spt_versions_in("<4.2.0"), [(4, 1, 999999)])
        self.assertEqual(version.spt_versions_in("<4.1.6"), [(4, 1, 5)])
        self.assertEqual(version.spt_versions_in("<=4.1.6"), [(4, 1, 6)])
        self.assertEqual(version.spt_versions_in("9" * 5000 + ".1.1"), [])  # an absurd number is no version, and no crash
        self.assertEqual(version.spt_versions_in("SPT 4.1.6 " + "9" * 12 + ".1.1"), [(4, 1, 6)])
        self.assertEqual(version.spt_versions_in("1.2.3.4"), [])  # a four-part number is not an SPT version

    def test_human_size(self):
        from spt_stash.ui.format import human_size

        self.assertEqual(human_size(12), "12 B")
        self.assertEqual(human_size(17448), "17.0 KB")  # was shown as "0.0 MB"
        self.assertEqual(human_size(541623), "528.9 KB")
        self.assertEqual(human_size(3_500_000), "3.3 MB")
        self.assertEqual(human_size(2 * 1024**3), "2.00 GB")

    def test_update_keeps_user_files_but_replaces_code(self):
        from spt_stash.staging.workers import swap_in_staged

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            old = root / "staged" / "Mod"
            (old / "presets").mkdir(parents=True)
            (old / "Mod.dll").write_bytes(b"old code")
            (old / "Removed.dll").write_bytes(b"code the new release dropped")
            (old / "config.json").write_text("user settings")
            (old / "shipped.txt").write_text("old default")
            (old / "presets" / "mine.json").write_text("my preset")
            new = root / "extracted" / "Mod"
            new.mkdir(parents=True)
            (new / "Mod.dll").write_bytes(b"new code")
            (new / "shipped.txt").write_text("new default")
            swap_in_staged(new, old)
            self.assertEqual((old / "Mod.dll").read_bytes(), b"new code")
            self.assertFalse((old / "Removed.dll").exists())  # old code is not left running beside the new
            self.assertEqual((old / "config.json").read_text(), "user settings")  # not shipped by the release: kept
            self.assertEqual((old / "presets" / "mine.json").read_text(), "my preset")
            self.assertEqual((old / "shipped.txt").read_text(), "new default")  # shipped by both: the release wins
            self.assertFalse((old.parent / ".Mod.bak").exists())  # the safety copy is cleaned up

    def test_update_with_a_manifest_tells_release_files_from_user_files(self):
        from spt_stash.staging import shipped
        from spt_stash.staging.links import _purge_single
        from spt_stash.staging.workers import swap_in_staged

        def write(folder, files):
            for rel, data in files.items():
                (folder / rel).parent.mkdir(parents=True, exist_ok=True)
                (folder / rel).write_text(data)

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            staged = root / "staged" / "Mod"
            v1 = root / "x1" / "Mod"
            write(v1, {"Mod.dll": "code1", "Dropped.dll": "c", "DroppedNotes.txt": "n", "settings.ini": "default1", "kept.txt": "same"})
            swap_in_staged(v1, staged)  # first install: no old copy, just records what was shipped
            self.assertEqual(sorted(shipped.read_manifest(staged)), ["Dropped.dll", "DroppedNotes.txt", "Mod.dll", "kept.txt", "settings.ini"])

            write(staged, {"settings.ini": "my edit", "config.json": "mine", "presets/p.json": "preset", "userplugin.dll": "u"})
            v2 = root / "x2" / "Mod"
            write(v2, {"Mod.dll": "code2", "settings.ini": "default2", "kept.txt": "same", "New.txt": "new"})
            swap_in_staged(v2, staged)

            def read(rel):
                return (staged / rel).read_text() if (staged / rel).exists() else None

            self.assertEqual(read("Mod.dll"), "code2")  # shipped by both: the new release wins
            self.assertIsNone(read("Dropped.dll"))  # shipped by v1, dropped by v2: removed
            self.assertIsNone(read("DroppedNotes.txt"))  # ... even though it is not code (the old rule would have kept it)
            self.assertEqual(read("settings.ini"), "my edit")  # a shipped file the user edited is kept
            self.assertEqual(read("config.json"), "mine")  # made after install: kept
            self.assertEqual(read("presets/p.json"), "preset")
            self.assertEqual(read("userplugin.dll"), "u")  # the user's own code is not treated as old release code
            self.assertEqual(read("New.txt"), "new")
            self.assertEqual(sorted(shipped.read_manifest(staged)), ["Mod.dll", "New.txt", "kept.txt", "settings.ini"])  # v2's record only
            self.assertEqual(list(staged.rglob(".manifest.json")), [staged / ".manifest.json"])  # exactly one

            _purge_single(staged, root / "live" / "Mod")  # deleting the mod takes the record with it
            self.assertEqual(list(root.rglob(".manifest.json")), [])
            self.assertFalse(staged.exists())

    def test_stop_server_only_force_kills_what_it_signalled(self):
        """The follow-up SIGKILL after a stop must not hit a server that was started afterwards.

        Hermetic: the process finder is replaced so it only ever sees the throwaway processes spawned here, never a real
        SPT server running on the machine.
        """
        import subprocess
        import time

        from spt_stash.system import process

        spawned = []

        def spawn(cmd):
            pr = subprocess.Popen(cmd)
            spawned.append(pr)
            return pr

        def visible_pids():
            return [pr.pid for pr in spawned if pr.poll() is None]

        try:
            with mock.patch.object(process, "_server_pids", visible_pids):
                # an old server that takes a moment to go down (it ignores SIGTERM for 0.8 s, like a slow shutdown)
                old = spawn(["bash", "-c", "trap '' TERM; sleep 0.8"])
                time.sleep(0.2)
                self.assertEqual(process.stop_server(grace=2), 1)
                new = spawn(["sleep", "60"])  # a new server starts while the old stop's follow-up is still waiting
                old.wait(timeout=5)
                time.sleep(3)  # well past the old stop's 2 s grace
                self.assertIsNone(new.poll(), "the old stop's follow-up killed a server that started afterwards")
        finally:
            for pr in spawned:
                if pr.poll() is None:
                    pr.kill()
                pr.wait()

    def test_a_different_forge_mod_is_not_matched_by_name(self):
        """SAIN is installed; '[SAIN] Twitch Players' (a different Forge mod) must not read as installed because of it."""
        from spt_stash.catalog import dependencies as D

        sain = "https://sp-mod.com/mod/791/sain-solarints-ai-modifications"
        twitch = "https://sp-mod.com/mod/1895/sain-twitch-players"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            old = (paths.STAGED_DIR, paths.STAGED_CLIENT, paths.STAGED_SERVER, paths.CLIENT_MODS_DIR, paths.SERVER_MODS_DIR)
            try:
                paths.apply_spt_root(root)
                paths.STAGED_CLIENT.mkdir(parents=True)
                (paths.STAGED_CLIENT / "SAIN").mkdir()
                metadata.save_mod_meta(paths.STAGED_CLIENT / "SAIN", {"title": "SAIN", "link": sain})
                paths.CLIENT_MODS_DIR.mkdir(parents=True)
                links.create_relative_symlink(paths.STAGED_CLIENT / "SAIN", paths.CLIENT_MODS_DIR / "SAIN")
                D._index_cache = (0.0, {})
                with mock.patch.object(D, "find_spt_root", lambda: root):
                    self.assertEqual(D.check_dep_status("[SAIN] Twitch Players", twitch)[0], "MISSING")
                    self.assertEqual(D.check_dep_status("SAIN", sain)[0], "ENABLED")  # the real one still matches
                    # a mod with no recorded link (hand-installed) still falls back to the name guess
                    (paths.STAGED_CLIENT / "SAIN" / ".meta.json").unlink()
                    self.assertEqual(D.check_dep_status("SAIN", sain)[0], "ENABLED")
            finally:
                paths.STAGED_DIR, paths.STAGED_CLIENT, paths.STAGED_SERVER, paths.CLIENT_MODS_DIR, paths.SERVER_MODS_DIR = old
                D._index_cache = (0.0, {})

    def test_dependency_issues_and_ignore(self):
        import json
        import tempfile
        from pathlib import Path

        from spt_stash import config
        from spt_stash.staging import depissues

        fika = {"title": "Project Fika", "link": "https://sp-mod.com/mod/1/fika"}
        big = {"title": "BigBrain", "link": "https://sp-mod.com/mod/2/bigbrain"}
        issues = [
            {"mod_name": "A", "missing": [fika, big], "disabled": []},
            {"mod_name": "B", "missing": [fika], "disabled": []},
        ]
        with tempfile.TemporaryDirectory() as d:
            old = config.CONFIG_FILE
            config.CONFIG_FILE = Path(d) / "config.json"
            try:
                depissues.ignore_dep(fika)
                depissues.ignore_dep(fika)  # twice: still one entry
                self.assertEqual(config.load_config()["ignored_deps"], [fika["link"]])
                on_disk = json.load(open(config.CONFIG_FILE))  # it is kept per profile, not as a global
                self.assertNotIn("ignored_deps", on_disk)
                self.assertEqual(on_disk["profiles"]["Default"]["ignored_deps"], [fika["link"]])
                out = depissues.issues_by_mod(issues, depissues.ignored_deps())
            finally:
                config.CONFIG_FILE = old
        self.assertEqual(out["A"]["missing"], [big])
        self.assertEqual([i["dep"] for i in out["A"]["ignored"]], [fika])
        self.assertEqual(out["B"]["missing"], [])  # B only needed the ignored mod: no active problem, but it stays listed
        self.assertEqual(depissues.active_count(out["B"]), 0)
        with tempfile.TemporaryDirectory() as d:
            config.CONFIG_FILE = Path(d) / "config.json"
            try:
                depissues.ignore_dep(fika)
                depissues.unignore_dep(fika)
                depissues.unignore_dep(fika)  # not ignored any more: harmless
                self.assertEqual(depissues.ignored_deps(), set())
            finally:
                config.CONFIG_FILE = old

    def test_find_mod_updates(self):
        from spt_stash.staging.modupdates import find_mod_updates

        def e(i, slug, title, ver):
            return {"title": title, "link": f"https://sp-mod.com/mod/{i}/{slug}", "version": ver, "download_url": f"https://x/{i}"}

        cat = [e(1, "a", "Alpha Mod", "2.0.0"), e(2, "b", "Beta Mod", "1.0.0"), e(3, "c", "Gamma Mod", "3.0.0"), e(4, "d", "Delta Mod", "2.0.0")]
        with tempfile.TemporaryDirectory() as d:
            cache = Path(d) / "catalog.json"
            cache.write_text(json.dumps(cat))

            def mod(name, version, **extra):
                p = Path(d) / name
                p.mkdir()
                metadata.save_mod_meta(p, {"title": name, "version": version, **extra})
                return {"name": name, "staged_path": p, **{k: v for k, v in extra.items() if k in ("bundled_in", "track_updates")}}

            mods = [
                mod("Alpha Mod", "1.0.0"),  # older than the Forge's 2.0.0: an update
                mod("Beta Mod", "1.0.0"),  # same version: nothing
                mod("Gamma Mod", "2.0.0", skip_version="3.0.0"),  # the user skipped 3.0.0
                mod("Delta Mod", "1.0.0", track_updates=False),  # pinned
            ]
            with mock.patch.object(paths, "CATALOG_CACHE_FILE", cache):
                r = find_mod_updates(mods)
                self.assertEqual(list(r["updates"]), ["Alpha Mod"])
                self.assertEqual(r["updates"]["Alpha Mod"]["latest"], "2.0.0")
                self.assertEqual((r["pinned"], r["bundled"], r["unknown"]), (1, 0, []))
                # a newer release than the one skipped brings the badge back
                cache.write_text(json.dumps([e(3, "c", "Gamma Mod", "3.1.0")]))
                self.assertEqual(list(find_mod_updates(mods[2:3])["updates"]), ["Gamma Mod"])

    def test_detect_installed_spt_version(self):
        from spt_stash.system.hardware import detect_installed_spt_version

        def detect(blob):
            with tempfile.TemporaryDirectory() as d:
                dll = Path(d) / "SPT_Runtime" / "SPTarkov.Server.Core.dll"
                dll.parent.mkdir()
                dll.write_bytes(blob)
                return detect_installed_spt_version(d)

        noise = b"\x00" + b"10.0.14.42308\x00" + b"0.0.0.0\x00" + b"3.1.4\x00"
        self.assertEqual(detect(noise + b"4.1.6\x004.1.6-RELEASE+731d7a2.20260918.731d7a2a44\x00"), "SPT 4.1.6")
        self.assertEqual(detect(noise + b"5.0.1-RELEASE+abcdef1.2027\x00" + noise), "SPT 5.0.1")
        self.assertEqual(detect(b"5.2.0-beta.1+abcdef1234\x00"), "SPT 5.2.0")
        utf16 = "\x0210.0.14.42308\x00".encode("utf-16-le") + "6.0.0-RELEASE+0123abc".encode("utf-16-le")
        self.assertEqual(detect(utf16), "SPT 6.0.0")
        self.assertIsNone(detect(b"4.1.6.2+731d7a2\x00"))  # a four-part number is not 1.6.2 or 4.1.6
        self.assertIsNone(detect(b"1.2.3.4-RELEASE+731d7a2\x00"))
        self.assertEqual(detect(b"junk4.1.6.2+731d7a2\x00" + b"\x005.0.0+abcdef1\x00"), "SPT 5.0.0")
        self.assertIsNone(detect(noise))  # version-like noise alone is not a version
        self.assertIsNone(detect(b""))
        with tempfile.TemporaryDirectory() as d:  # no dll at all
            self.assertIsNone(detect_installed_spt_version(d))

    def test_find_mod_updates_respects_spt_version(self):
        from spt_stash.staging.modupdates import find_mod_updates

        def e(i, title, spt):
            return {"title": title, "link": f"https://sp-mod.com/mod/{i}/x", "version": "2.0.0", "download_url": f"https://x/{i}", "spt_version": spt}

        cat = [e(1, "Fits Mod", "SPT 4.1.6"), e(2, "Five Mod", "SPT 5.0.0"), e(3, "Newer Mod", "SPT 4.2.0"), e(5, "Old Mod", "SPT 3.9.0"), e(6, "Stale Mod", "SPT 4.1.3"), e(4, "Plain Mod", "")]
        with tempfile.TemporaryDirectory() as d:
            cache = Path(d) / "catalog.json"
            cache.write_text(json.dumps(cat))
            mods = []
            for name in ("Fits Mod", "Five Mod", "Newer Mod", "Plain Mod", "Old Mod", "Stale Mod"):
                p = Path(d) / name
                p.mkdir()
                metadata.save_mod_meta(p, {"title": name, "version": "1.0.0"})
                mods.append({"name": name, "staged_path": p})
            with mock.patch.object(paths, "CATALOG_CACHE_FILE", cache):
                r = find_mod_updates(mods, "SPT 4.1.6")
                # 4.1.6 installed: a badge at or above it is a maybe (offered); one below it, or for another major, is not
                self.assertEqual(sorted(r["updates"]), ["Fits Mod", "Newer Mod", "Plain Mod"])
                self.assertEqual(sorted(r["needs_other_spt"]), ["Five Mod", "Old Mod", "Stale Mod"])
                # the hidden ones keep their details, so the Forge can be asked for an older release that fits
                self.assertEqual(sorted(r["hidden"]), ["Five Mod", "Old Mod", "Stale Mod"])
                self.assertTrue(all(i["link"] and i["latest"] and i["compare_current"] == "1.0.0" for i in r["hidden"].values()), r["hidden"])
                # a 4.1.3 install is still offered the release badged 4.1.6 (and the 4.1.3 one)
                self.assertEqual(sorted(find_mod_updates(mods, "SPT 4.1.3")["updates"]), ["Fits Mod", "Newer Mod", "Plain Mod", "Stale Mod"])
                r = find_mod_updates(mods, None)  # unknown installed version: nothing is blocked
                self.assertEqual((len(r["updates"]), r["needs_other_spt"]), (6, []))
                r = find_mod_updates(mods, "SPT 5.0.0")
                self.assertEqual(sorted(r["updates"]), ["Five Mod", "Plain Mod"])  # 5.0.0 install

    def test_forgecompat(self):
        """The Forge's exact compatibility answers: paging, caches, failures, newest first, id parsing. No network."""
        from spt_stash.catalog import forgecompat as F

        self.assertEqual(F.forge_version("SPT 4.1.6"), "4.1.6")
        self.assertIsNone(F.forge_version("SPT 4.1"))
        self.assertIsNone(F.forge_version(None))
        self.assertEqual(F.mod_id_from_link("https://sp-mod.com/mod/2530/vertical-hideout"), 2530)
        self.assertEqual(F.mod_id_from_link("https://sp-mod.com/mod/download/2530/vertical-hideout/1.1.1"), 2530)
        self.assertIsNone(F.mod_id_from_link("https://sp-mod.com/mods?page=2"))
        self.assertIsNone(F.mod_id_from_link(""))

        calls = []

        def fake(pages):
            def get(url, timeout=8, tries=4, on_wait=None, stop=None):
                calls.append(url)
                if isinstance(pages, Exception):
                    raise pages
                n = int(re.search(r"[?&]page=(\d+)", url).group(1))
                body = pages[n - 1]
                return mock.Mock(read=lambda: body if isinstance(body, bytes) else json.dumps(body).encode())

            return get

        def page(data, last):
            return {"success": True, "data": data, "meta": {"last_page": last}}

        with tempfile.TemporaryDirectory() as d, mock.patch.object(paths, "CACHE_DIR", Path(d)):
            F.clear_cache()
            two = [page([{"id": 1}, {"id": 2}], 2), page([{"id": 3}], 2)]
            with mock.patch.object(F, "urlopen_retry", fake(two)):
                self.assertEqual(F.compatible_mod_ids("SPT 4.1.6"), {1, 2, 3})  # pages followed to last_page
            self.assertEqual(len(calls), 2)
            self.assertIn("filter[spt_version]=4.1.6", calls[0])
            with mock.patch.object(F, "urlopen_retry", fake(OSError("offline"))):
                self.assertEqual(F.compatible_mod_ids("SPT 4.1.6"), {1, 2, 3})  # memory cache hit, no request
                F.clear_cache()
                self.assertEqual(F.compatible_mod_ids("SPT 4.1.6"), {1, 2, 3})  # disk cache hit
                self.assertIsNone(F.compatible_mod_ids("SPT 4.1.3"))  # nothing cached, Forge down: None, no raise
            self.assertEqual(len(calls), 3)
            self.assertFalse(list(Path(d).glob("*.tmp")))
            # expiry: an old disk file is not trusted
            F.clear_cache()
            f = Path(d) / "forge_compat_4.1.6.json"
            old = json.loads(f.read_text())
            f.write_text(json.dumps(dict(old, time=time.time() - F.IDS_TTL - 5)))
            with mock.patch.object(F, "urlopen_retry", fake([page([{"id": 9}], 1)])):
                self.assertEqual(F.compatible_mod_ids("SPT 4.1.6"), {9})
            # a corrupt cache file is ignored, and so are malformed answers
            F.clear_cache()
            f.write_text("{not json")
            with mock.patch.object(F, "urlopen_retry", fake([page([{"id": 7}], 1)])):
                self.assertEqual(F.compatible_mod_ids("SPT 4.1.6"), {7})
            for bad in (b"<html>", {"success": False}, {"success": True, "data": "x"}, page([{"nope": 1}], 1)):
                F.clear_cache()
                f.unlink(missing_ok=True)
                with mock.patch.object(F, "urlopen_retry", fake([bad])):
                    self.assertIsNone(F.compatible_mod_ids("SPT 4.1.6"))
            self.assertIsNone(F.compatible_mod_ids(None))  # unknown installed version: no request at all

            # releases: newest first whatever the order, bad rows and foreign links dropped, cached, [] is an answer
            F.clear_cache()
            rel = lambda v, link=None: {"version": v, "link": link or f"https://sp-mod.com/mod/download/5/x/{v}"}  # noqa: E731
            rows = [page([rel("1.9.0"), rel("1.10.0"), rel("2.0.0", "https://evil.example/x"), {"version": "", "link": "https://sp-mod.com/a"}], 2),
                    page([rel("1.2.0")], 2)]
            del calls[:]
            with mock.patch.object(F, "urlopen_retry", fake(rows)):
                got = F.compatible_releases(5, "SPT 4.1.6")
                self.assertEqual([r["version"] for r in got], ["1.10.0", "1.9.0", "1.2.0"])
                self.assertEqual(got[0]["link"], "https://sp-mod.com/mod/download/5/x/1.10.0")
                self.assertEqual(F.compatible_releases(5, "SPT 4.1.6"), got)
                self.assertEqual(F.cached_releases(5, "SPT 4.1.6"), got)
                self.assertIsNone(F.cached_releases(5, "SPT 4.1.3"))
            self.assertEqual(len(calls), 2)  # two pages once, then the cache
            with mock.patch.object(F, "urlopen_retry", fake([page([], 1)])):
                self.assertEqual(F.compatible_releases(6, "SPT 5.0.0"), [])
                self.assertEqual(F.cached_releases(6, "SPT 5.0.0"), [])
            with mock.patch.object(F, "urlopen_retry", fake(OSError("offline"))):
                self.assertIsNone(F.compatible_releases(7, "SPT 4.1.6"))
                self.assertIsNone(F.cached_releases(7, "SPT 4.1.6"))  # a failure is never remembered as an answer
                self.assertIsNone(F.compatible_releases(None, "SPT 4.1.6"))
            with mock.patch.object(F, "urlopen_retry", fake(InterruptedError("stop"))):
                self.assertIsNone(F.compatible_releases(8, "SPT 4.1.6"))
            real = F.time.time
            with mock.patch.object(F.time, "time", lambda: real() + F.RELEASES_TTL + 1):
                self.assertIsNone(F.cached_releases(5, "SPT 4.1.6"))  # expired
            F.clear_cache()

    def test_forgecompat_hardening(self):
        """Stop checks, empty/future/corrupt cache handling, one fetch for concurrent callers, ordering, ASCII digits."""
        import threading

        from spt_stash.catalog import forgecompat as F

        self.assertIsNone(F.forge_version("SPT \u0664.\u0661.\u0666"))  # non-ASCII digits are not a version
        calls = []

        def get(body, delay=0):
            def fn(url, timeout=8, tries=4, on_wait=None, stop=None):
                calls.append(url)
                time.sleep(delay)
                return mock.Mock(read=lambda: json.dumps(body(url)).encode())

            return fn

        def paged(url):
            n = int(re.search(r"[?&]page=(\d+)", url).group(1))
            return {"success": True, "data": [{"id": n, "version": f"{n}.0.0", "link": f"https://sp-mod.com/{n}"}], "meta": {"last_page": 5}}

        with tempfile.TemporaryDirectory() as d, mock.patch.object(paths, "CACHE_DIR", Path(d)):
            F.clear_cache()
            # stop is checked before every page: asked after page 2, no page 3 is requested
            ask = iter([False, False, True, True, True])
            with mock.patch.object(F, "urlopen_retry", get(paged)):
                self.assertIsNone(F.compatible_mod_ids("SPT 4.1.6", stop=lambda: next(ask)))
            self.assertEqual(len(calls), 2)
            self.assertIsNone(F.compatible_releases(1, "SPT 4.1.6", stop=lambda: True))
            # an empty answer is not trusted and not cached anywhere
            empty = get(lambda url: {"success": True, "data": [], "meta": {"last_page": 1}})
            with mock.patch.object(F, "urlopen_retry", empty):
                self.assertIsNone(F.compatible_mod_ids("SPT 5.0.0"))
            self.assertFalse(list(Path(d).glob("forge_compat_*")))
            F.clear_cache()
            (Path(d) / "forge_compat_5.0.0.json").write_text(json.dumps({"version": "5.0.0", "time": time.time(), "ids": []}))
            with mock.patch.object(F, "urlopen_retry", get(paged)):
                self.assertEqual(F.compatible_mod_ids("SPT 5.0.0"), {1, 2, 3, 4, 5})  # an empty cache file is not an answer either
            # a truncated list is never taken for the whole one
            def shaped(meta, data=None):
                body = {"success": True, "data": data if data is not None else [{"id": 1}, {"id": 2}]}
                if meta is not None:
                    body["meta"] = meta
                return get(lambda url: body)

            for meta in (None, {}, {"last_page": None}, {"last_page": "3"}, {"last_page": 0}, {"last_page": True}, {"last_page": 1, "total": "2"},
                         {"last_page": 1, "total": 3}, {"last_page": 3, "total": 7}):
                F.clear_cache()
                with mock.patch.object(F, "urlopen_retry", shaped(meta)):
                    self.assertIsNone(F.compatible_mod_ids("SPT 4.1.6"), meta)
                    self.assertIsNone(F.compatible_releases(4, "SPT 4.1.6"), meta)
                self.assertFalse(list(Path(d).glob("forge_compat_4.1.6*")), meta)
            F.clear_cache()
            with mock.patch.object(F, "urlopen_retry", shaped({"last_page": 1, "total": 2})):
                self.assertEqual(F.compatible_mod_ids("SPT 4.1.6"), {1, 2})  # a matching total is fine
            (Path(d) / "forge_compat_4.1.6.json").unlink(missing_ok=True)
            # a timestamp in the future is stale
            F.clear_cache()
            (Path(d) / "forge_compat_4.1.6.json").write_text(json.dumps({"version": "4.1.6", "time": time.time() + 9999, "ids": [42]}))
            with mock.patch.object(F, "urlopen_retry", get(paged)):
                self.assertEqual(F.compatible_mod_ids("SPT 4.1.6"), {1, 2, 3, 4, 5})
            # concurrent callers for one version fetch once
            F.clear_cache()
            (Path(d) / "forge_compat_4.1.6.json").unlink()
            del calls[:]
            out = []
            with mock.patch.object(F, "urlopen_retry", get(paged, delay=0.05)):
                ts = [threading.Thread(target=lambda: out.append(F.compatible_mod_ids("SPT 4.1.6"))) for _ in range(4)]
                [t.start() for t in ts]
                [t.join() for t in ts]
            self.assertEqual((len(calls), out), (5, [{1, 2, 3, 4, 5}] * 4))
            self.assertFalse(list(Path(d).glob("*.tmp")))
            # an expired release answer is still readable (shown while it refreshes) but no longer fresh
            F.clear_cache()
            with mock.patch.object(F, "urlopen_retry", get(paged)):
                got = F.compatible_releases(3, "SPT 4.1.6")
            self.assertTrue(got)
            with mock.patch.object(F, "RELEASES_TTL", -1):
                self.assertIsNone(F.cached_releases(3, "SPT 4.1.6"))
                self.assertEqual(F.last_releases(3, "SPT 4.1.6"), got)
            self.assertIsNone(F.last_releases(4, "SPT 4.1.6"))
            # a pre-release sorts below its release, ties keep the Forge's order
            F.clear_cache()
            vers = ["1.0.0-rc2", "2.0-beta", "2.0.0", "1.0.0", "1.10", "v1.9", "2.0"]
            body = {"success": True, "data": [{"version": v, "link": f"https://sp-mod.com/{i}"} for i, v in enumerate(vers)], "meta": {"last_page": 1}}
            with mock.patch.object(F, "urlopen_retry", get(lambda url: body)):
                order = [r["version"] for r in F.compatible_releases(9, "SPT 4.1.6")]
            self.assertEqual(order, ["2.0.0", "2.0", "2.0-beta", "1.10", "v1.9", "1.0.0", "1.0.0-rc2"])
            F.clear_cache()

    def test_find_mod_updates_skip_is_judged_on_the_final_target(self):
        from spt_stash.staging.modupdates import find_mod_updates

        cat = [{"title": "M", "link": "https://sp-mod.com/mod/1/m", "version": "3.0.0", "download_url": "https://x/1", "spt_version": "SPT 4.1.6"}]
        with tempfile.TemporaryDirectory() as d:
            cache = Path(d) / "catalog.json"
            cache.write_text(json.dumps(cat))
            p = Path(d) / "M"
            p.mkdir()
            mods = [{"name": "M", "staged_path": p}]
            with mock.patch.object(paths, "CATALOG_CACHE_FILE", cache):
                metadata.save_mod_meta(p, {"title": "M", "version": "1.0.0", "skip_version": "3.0.0"})
                r = find_mod_updates(mods, "SPT 4.1.6")  # the offline latest is skipped: held back, not dropped
                self.assertEqual((list(r["updates"]), list(r["skipped"])), ([], ["M"]))
                metadata.save_mod_meta(p, {"title": "M", "version": "1.0.0", "skip_version": "2.0.0", "skip_latest": "3.0.0"})
                r = find_mod_updates(mods, "SPT 4.1.6")  # a refined version was skipped: the same catalog state stays skipped
                self.assertEqual((list(r["updates"]), list(r["skipped"])), ([], ["M"]))
                metadata.save_mod_meta(p, {"title": "M", "version": "1.0.0", "skip_version": "2.0.0", "skip_latest": "2.5.0"})
                self.assertEqual(list(find_mod_updates(mods, "SPT 4.1.6")["updates"]), ["M"])  # the catalog moved on: offered again
                # the same for a mod whose catalog release does not fit this SPT: still held back (so the Forge's release that
                # fits can be judged against the skip), not dropped and not named as 'not listed for your SPT'
                cat[0]["spt_version"] = "SPT 4.1.5"
                cache.write_text(json.dumps(cat))
                metadata.save_mod_meta(p, {"title": "M", "version": "1.0.0", "skip_version": "2.0.0", "skip_latest": "3.0.0"})
                r = find_mod_updates(mods, "SPT 4.1.6")
                self.assertEqual((list(r["skipped"]), list(r["hidden"]), r["needs_other_spt"]), (["M"], [], []))

    def test_is_version_newer_prerelease_aware_and_unchanged_for_plain_versions(self):
        """Pre-releases are older than their release and '+build' is ignored; every other comparison is as before."""
        import itertools

        def old_newer(latest, current):  # the implementation before pre-release awareness, verbatim
            def trim(t):
                while len(t) > 1 and t[-1] == 0:
                    t = t[:-1]
                return t

            return trim(version.parse_version_tuple(latest)) > trim(version.parse_version_tuple(current))

        plain = ["", None, "0", "0.0.0", "1", "1.0", "1.0.0", "1.0.0.0", "v1.8.0", "V1.8.0", "1.8", "1.8.1", "1.8.0.1", "1.10", "1.9",
                 "2.2.3", "10.0.0", "1.2.3.4.5", "1.2.3.5.1", "latest", "invalid_text", "1.0 build 5", "version 2", " 3.1.4 ", "3.1.04", "00.1",
                 "1..2", "1.x", "Release 1.2", "1.2.3 (hotfix)", "2024.01.05", "4.1.6", 7, 1.5]
        self.assertGreater(len(plain), 30)
        for a, b in itertools.product(plain, repeat=2):
            self.assertEqual(version.is_version_newer(a, b), old_newer(a, b), (a, b))
        # real Forge strings: pre-releases below their release, higher pre-releases above lower ones, build metadata ignored
        n = version.is_version_newer
        self.assertTrue(n("2.0.0", "2.0.0-rc.1"))
        self.assertFalse(n("2.0.0-rc.1", "2.0.0"))
        self.assertTrue(n("2.0.0-rc.1", "1.9.9"))
        self.assertTrue(n("2.0.0-alpha.2", "2.0.0-alpha.1"))
        self.assertTrue(n("2.0.0-beta", "2.0.0-alpha.9"))
        self.assertTrue(n("4.0.0-beta.2", "4.0.0-beta.1"))
        self.assertTrue(n("1.36.0", "1.36.0-beta"))
        self.assertFalse(n("1.36.0-beta", "1.36.0"))
        self.assertFalse(n("0.13.1+pre1", "0.13.1"))
        self.assertFalse(n("0.13.1", "0.13.1+pre1"))
        self.assertTrue(n("1.22.1", "1.22.0+preview.7"))
        self.assertFalse(n("1.22.0+preview.7", "1.22.0+preview.8"))
        self.assertTrue(n("2.0.0", "2.0.0-alpha.1"))
        self.assertFalse(n("v2.2.3-beta", "2.2.3"))

    def test_versions_never_raise_on_garbage_and_detected_versions_compare_on_their_numeric_core(self):
        from spt_stash.staging import modupdates
        from spt_stash.staging.modupdates import find_mod_updates

        for junk in ("9" * 5000, "1." + "9" * 5000, "1.0.0-" + "9" * 5000, "1.0.0-a." + "9" * 5000, "\u00b2", "1.0.0-\u00b2", "\u0663.\u0661", "v" + "0" * 9000):
            for other in ("1.0.0", junk):
                self.assertIsInstance(version.is_version_newer(junk, other), bool)
                self.assertIsInstance(version.is_version_newer(other, junk), bool)
            self.assertIsInstance(version.parse_version_tuple(junk), tuple)
        self.assertTrue(version.is_version_newer("2.0.0", "1." + "9" * 5000))
        self.assertEqual(version.parse_version_tuple("20240105123456"), (20240105123456,))  # up to 18 digits as before

        cat = [{"title": "M", "link": "https://sp-mod.com/mod/1/m", "version": "1.4.0", "download_url": "https://x/1", "spt_version": "SPT 4.1.6"}]
        with tempfile.TemporaryDirectory() as d:
            cache = Path(d) / "catalog.json"
            cache.write_text(json.dumps(cat))
            p = Path(d) / "M"
            p.mkdir()
            mods = [{"name": "M", "staged_path": p}]
            with mock.patch.object(paths, "CATALOG_CACHE_FILE", cache):
                # a version read out of a file ('1.4.0-3f2a1b', '1.4.0-dev', '1.4.0+7') is the same release as the Forge's 1.4.0
                for detected, offered in (("1.4.0-3f2a1b", False), ("1.4.0-dev", False), ("1.4.0+7", False), ("1.3.9-dev", True), ("1.4.0", False),
                                      ("r-12", False), ("2024-05-01", False)):  # not version-shaped: compared as written, never collapsed to a bare "r" or "2024"
                    with mock.patch.object(modupdates, "detect_version", lambda *a, v=detected: v):
                        self.assertEqual(bool(find_mod_updates(mods, "SPT 4.1.6")["updates"]), offered, detected)
                # a version recorded from the Forge is exact: its pre-release is older than the release
                metadata.save_mod_meta(p, {"title": "M", "version": "1.4.0-rc.1"})
                self.assertEqual(list(find_mod_updates(mods, "SPT 4.1.6")["updates"]), ["M"])
                metadata.save_mod_meta(p, {"title": "M", "version": "1.4.0"})
                self.assertEqual(list(find_mod_updates(mods, "SPT 4.1.6")["updates"]), [])

    def test_stale_release_answers_stop_after_a_day(self):
        from spt_stash.catalog import forgecompat as F

        F.clear_cache()
        now = [1000.0]
        body = {"success": True, "data": [{"version": "1.0.0", "link": "https://sp-mod.com/a"}], "meta": {"last_page": 1}}
        with mock.patch.object(F.time, "time", lambda: now[0]), \
                mock.patch.object(F, "urlopen_retry", lambda *a, **k: mock.Mock(read=lambda: json.dumps(body).encode())):
            got = F.compatible_releases(5, "SPT 4.1.6")
            now[0] += F.RELEASES_TTL + 1
            self.assertIsNone(F.cached_releases(5, "SPT 4.1.6"))
            self.assertEqual(F.last_releases(5, "SPT 4.1.6"), got)  # expired but still shown
            now[0] += F.STALE_TTL
            self.assertIsNone(F.last_releases(5, "SPT 4.1.6"))  # a day later: the offline result is better
        F.clear_cache()

    def test_batched_update_check(self):
        import urllib.parse

        from spt_stash.catalog import forgecompat as F

        cur = lambda i, v: {"id": 1, "mod_id": i, "name": f"M{i}", "version": v}  # noqa: E731
        new = lambda v, link: {"id": 2, "version": v, "link": link, "spt_versions": ["4.1.6"]}  # noqa: E731
        data = {  # shaped like a real answer
            "spt_version": "4.1.6",
            "updates": [{"current_version": cur(1, "1.0.0"), "recommended_version": new("1.1.0", "https://sp-mod.com/mod/download/1/m/1.1.0/9"), "update_reason": "newer_version_available"},
                        {"current_version": cur(6, "1.0.0"), "recommended_version": new("1.1.0", "https://evil.example/x")},
                        {"current_version": cur(99, "1.0.0"), "recommended_version": new("1.1.0", "https://sp-mod.com/mod/download/99/m/1.1.0/9")}],
            "blocked_updates": [{"current_version": cur(2, "1.0.0"), "latest_version": {"id": 3, "version": "3.0.0"}, "block_reason": "dependency_constraint_violation",
                                 "blocking_mods": [{"mod_id": 3, "mod_name": "M3", "current_version": "2.0.0", "constraint": "^1.0.0"}]}],
            "up_to_date": [cur(3, "2.0.0")],
            "incompatible_with_spt": [{**cur(4, "1.0.0"), "reason": "no_version_for_spt", "latest_compatible_version": None}],
        }
        installed, calls = {1: "1.0.0", 2: "1.0.0", 3: "2.0.0", 4: "1.0.0", 5: "1.0.0", 6: "1.0.0", 7: "1,8:2"}, []

        def forge(body):
            return mock.patch.object(F, "urlopen_retry", lambda url, **k: calls.append(url) or mock.Mock(read=lambda: json.dumps(body).encode()))

        ask = lambda i, have=installed, **k: F.update_answer(i, have.get(i), "SPT 4.1.6", have, **k)  # noqa: E731
        F.clear_cache()
        self.addCleanup(F.clear_cache)
        with forge({"success": True, "data": data}):
            self.assertEqual(F.check_updates(installed, "SPT 4.1.6"), {1, 2, 3, 4})
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(calls[0]).query))
            self.assertEqual((len(calls), q), (1, {"mods": "1:1.0.0,2:1.0.0,3:2.0.0,4:1.0.0,5:1.0.0,6:1.0.0", "spt_version": "4.1.6"}))  # 7 would spoil the list
            self.assertEqual(ask(1), [{"version": "1.1.0", "link": "https://sp-mod.com/mod/download/1/m/1.1.0/9"}])
            self.assertEqual((ask(2)[0]["version"], ask(2)[0]["blocked_by"][0]["name"]), ("3.0.0", "M3"))
            self.assertEqual((ask(3)[0]["version"], ask(4)), ("2.0.0", []))
            self.assertEqual([ask(i) for i in (5, 6, 7)], [None] * 3)  # left out, a foreign link, never asked
            self.assertIsNone(F.update_answer(99, "1.0.0", "SPT 4.1.6", installed))  # nobody asked about it
            # an answer is for that version on that SPT; a blocked one only while the mod in the way is the same
            self.assertIsNone(F.update_answer(1, "1.1.0", "SPT 4.1.6", installed))
            self.assertIsNone(F.update_answer(1, "1.0.0", "SPT 5.0.1", installed))
            self.assertIsNone(ask(2, {**installed, 3: "2.1.0"}))
            self.assertIsNone(ask(2, {2: "1.0.0"}))
            with mock.patch.object(F, "RELEASES_TTL", -1):
                self.assertIsNone(ask(1, fresh=True))
                self.assertIsNotNone(ask(1))
            calls.clear()
            self.assertIsNotNone(F.check_updates({i: "1.0.0" for i in range(1, 251)}, "SPT 4.1.6"))
            self.assertEqual(len(calls), 3)  # 100 at a time
            calls.clear()
            self.assertEqual((F.check_updates({}, "SPT 4.1.6"), F.check_updates(installed, None)), (None, None))
            self.assertEqual(calls, [])
        F.clear_cache()
        for bad in ({"success": False}, {"success": True, "data": {}}, {"success": True, "data": dict(data, updates=[{"nope": 1}])}, []):
            with forge(bad):
                self.assertIsNone(F.check_updates(installed, "SPT 4.1.6"))
            self.assertIsNone(ask(1))

    def test_refined_update_compares_a_detected_version_on_its_numeric_core(self):
        import types

        from spt_stash.catalog import forgecompat as F
        from spt_stash.ui.tabs import installed as installed_tab

        F.clear_cache()
        body = {"success": True, "data": [{"version": "1.4.0", "link": "https://sp-mod.com/mod/download/9/m/1.4.0"}], "meta": {"last_page": 1}}
        info = {"current": "1.4.0-dev", "compare_current": "1.4.0", "latest": "1.5.0", "title": "M", "download_url": "u", "link": "https://sp-mod.com/mod/9/m"}
        me = types.SimpleNamespace(offline_updates={"M": info}, offline_skipped={}, offline_hidden={}, installed_spt_ver="SPT 4.1.6", update_summary={}, update_info={})
        with mock.patch.object(F, "urlopen_retry", lambda *a, **k: mock.Mock(read=lambda: json.dumps(body).encode())):
            F.compatible_releases(9, "SPT 4.1.6")
        installed_tab._apply_forge_releases(me)
        self.assertEqual(me.update_info, {})  # the Forge's 1.4.0 is not newer than the installed 1.4.0-dev
        me.offline_updates = {"M": dict(info, compare_current="1.3.0", current="1.3.0")}
        installed_tab._apply_forge_releases(me)
        self.assertEqual(me.update_info["M"]["latest"], "1.4.0")
        F.clear_cache()

    def test_spt_mismatch_follows_the_forge_list_when_it_is_known(self):
        import types

        from spt_stash.ui.tabs import browse as browse_tab

        item = {"title": "H", "link": "https://sp-mod.com/mod/9/h", "spt_version": "SPT 4.1.3"}  # its newest release is badged for 4.1.3
        fits = dict(item, spt_version="SPT 4.1.6")

        def mismatch(it, ids, remote=()):
            me = types.SimpleNamespace(remote_mods=list(remote), installed_spt_ver="SPT 4.1.6", forge_ids=ids)
            return browse_tab._spt_mismatch(me, it)

        self.assertEqual(mismatch(item, None), "SPT 4.1.3")  # the Forge has not answered: the badge rule
        self.assertIsNone(mismatch(item, {9}))  # the Forge lists a release for 4.1.6 (an older one): it fits
        self.assertIsNone(mismatch(item, {9}, remote=[item]))
        self.assertEqual(mismatch(item, {5}), "SPT 4.1.3")  # the Forge has none
        self.assertIsNone(mismatch(fits, {5}))  # badged fine: the release lookup decides (it says so if none fits)
        self.assertEqual(mismatch({"title": "H", "spt_version": "SPT 4.1.3"}, {9}), "SPT 4.1.3")  # no link: no id to look up, the badge rule

    def test_a_renamed_mod_is_one_catalog_entry(self):
        from spt_stash.catalog import workers as W

        def e(i, slug, title):
            return {"title": title, "link": f"https://sp-mod.com/mod/{i}/{slug}", "version": "1.0.0"}

        old, new = e(3310, "world-mail-16", "World Mail -> 16 Translations"), e(3310, "world-mail-add-16", "World Mail -> Add 16 Translations")
        merged = W.merge_catalog([e(1, "a", "A"), old], [new])  # the Forge renamed the page: same mod id
        self.assertEqual([m["title"] for m in merged], ["World Mail -> Add 16 Translations", "A"])
        self.assertEqual(W.merge_catalog(merged, []), merged)

    def test_hidden_mod_is_offered_only_when_the_forge_has_a_newer_compatible_release(self):
        import types

        from spt_stash.catalog import forgecompat as F
        from spt_stash.ui.tabs import installed as installed_tab

        hidden = {"current": "1.0.0", "compare_current": "1.0.0", "latest": "3.0.0", "title": "H", "download_url": "u", "link": "https://sp-mod.com/mod/9/h", "skip_version": None}

        def run(releases, **over):
            F.clear_cache()
            if releases is not None:
                body = {"success": True, "data": [{"version": v, "link": f"https://sp-mod.com/mod/download/9/h/{v}"} for v in releases], "meta": {"last_page": 1}}
                with mock.patch.object(F, "urlopen_retry", lambda *a, **k: mock.Mock(read=lambda: json.dumps(body).encode())):
                    F.compatible_releases(9, "SPT 4.1.6")
            me = types.SimpleNamespace(offline_updates={}, offline_skipped={}, offline_hidden={"H": dict(hidden, **over)}, installed_spt_ver="SPT 4.1.6", update_summary={}, update_info={})
            installed_tab._apply_forge_releases(me)
            return me

        me = run(["2.0.0", "1.0.0"])
        self.assertEqual(me.update_info["H"]["latest"], "2.0.0")  # newer than installed, and not the catalog's 3.0.0
        self.assertTrue(me.update_info["H"]["download_url"].endswith("/h/2.0.0") and me.update_info["H"]["resolved"])
        self.assertEqual(me.update_summary["needs_other_spt"], [])
        for releases, over in ((["1.0.0"], {}), ([], {}), (None, {}), (["2.0.0"], {"skip_version": "2.0.0"})):
            me = run(releases, **over)  # not newer / nothing fits / not answered yet / the user skipped it: stays hidden
            self.assertEqual((me.update_info, me.update_summary["needs_other_spt"]), ({}, ["H"]), (releases, over))
        F.clear_cache()


class TestProfiles(unittest.TestCase):
    """Profiles: config migration, flattening, rules, per-profile presets, and reading shared presets."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cfg_file = self.root / "cfg" / "config.json"
        self.cfg_file.parent.mkdir()
        self.presets = self.root / "cfg" / "presets"
        for target, attr, val in ((config, "CONFIG_FILE", self.cfg_file), (paths, "CONFIG_FILE", self.cfg_file), (paths, "PRESETS_DIR", self.presets)):
            p = mock.patch.object(target, attr, val)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self._tmp.cleanup)
        self.a, self.b = self.root / "installA", self.root / "installB"
        self.a.mkdir()
        self.b.mkdir()
        self.backup = self.cfg_file.with_name("config.json.pre-profiles")

    def flat_config(self, **extra):
        cfg = {"spt_path": str(self.a), "staged_dir": str(self.a / ".staged"), "server_script": str(self.a / "s.sh"),
               "launcher_script": str(self.a / "l.sh"), "wine_prefix": "/pfx", "ignored_deps": ["x"], "enable_gamemode": True,
               "proton_runner": "GE", **extra}
        self.cfg_file.write_text(json.dumps(cfg))
        return cfg

    def disk(self):
        return json.loads(self.cfg_file.read_text())

    def test_flat_config_reads_as_default_profile_without_touching_the_file(self):
        flat = self.flat_config()
        before = self.cfg_file.read_bytes()
        loaded = config.load_config()
        self.assertEqual(config.profile_names(), ["Default"])
        for k, v in flat.items():
            self.assertEqual(loaded[k], v)
        self.assertEqual(loaded["active_profile"], "Default")
        self.assertEqual(self.cfg_file.read_bytes(), before)  # loading never rewrites
        self.assertFalse(self.backup.exists())

    def test_first_save_migrates_keeps_data_and_backs_up_once(self):
        flat = self.flat_config()
        original = self.cfg_file.read_text()
        cfg = config.load_config()
        cfg["enable_gamemode"] = False
        config.save_config(cfg)
        disk = self.disk()
        self.assertEqual(disk["active_profile"], "Default")
        prof = disk["profiles"]["Default"]
        self.assertEqual({k: prof.get(k) for k in config.PROFILE_KEYS}, {k: flat.get(k) for k in config.PROFILE_KEYS})
        self.assertEqual(prof["presets_slug"], "")  # the existing presets folder stays Default's
        self.assertIs(disk["enable_gamemode"], False)
        self.assertEqual(disk["proton_runner"], "GE")
        for k in config.PROFILE_KEYS:
            self.assertNotIn(k, disk)  # per-install keys are no longer global
        self.assertEqual(self.backup.read_text(), original)
        # saving again never replaces the backup
        config.save_config(dict(config.load_config(), enable_gamemode=True))
        self.assertEqual(self.backup.read_text(), original)
        self.assertTrue(config.load_config()["enable_gamemode"])

    def test_already_migrated_file_gets_no_backup_and_roundtrips(self):
        self.flat_config()
        config.save_config(config.load_config())
        self.backup.unlink()
        before = self.disk()
        config.save_config(config.load_config())
        self.assertEqual(self.disk(), before)
        self.assertFalse(self.backup.exists())

    def test_corrupt_file_behaves_as_before_and_is_not_overwritten_by_loading(self):
        self.cfg_file.write_text("{ not json")
        cfg = config.load_config()
        self.assertEqual(cfg["active_profile"], "Default")
        self.assertIn("spt_path", cfg)
        self.assertEqual(self.cfg_file.read_text(), "{ not json")
        for text in ("[1, 2]", '"x"', "null"):
            self.cfg_file.write_text(text)
            self.assertIn("staged_dir", config.load_config())
            self.assertEqual(self.cfg_file.read_text(), text)
        self.assertFalse(self.backup.exists())

    def test_saving_over_a_corrupt_file_keeps_a_copy(self):
        self.cfg_file.write_text("{ not json")
        config.save_config(config.load_config())
        self.assertEqual(self.backup.read_text(), "{ not json")
        self.assertEqual(config.profile_names(), ["Default"])

    def test_no_config_at_all_then_first_save(self):
        self.assertFalse(self.cfg_file.exists())
        self.assertEqual(config.profile_names(), ["Default"])
        config.save_config(config.load_config())
        self.assertTrue(self.cfg_file.exists())
        self.assertFalse(self.backup.exists())  # nothing to back up

    def test_save_writes_profile_keys_to_the_profile_and_the_rest_global(self):
        self.flat_config()
        config.save_config(config.load_config())
        config.add_profile("Beta", self.b)
        config.set_active_profile("Beta")
        cfg = config.load_config()
        self.assertEqual(cfg["spt_path"], str(self.b.resolve()))
        self.assertEqual(cfg["enable_gamemode"], True)  # global, shared
        self.assertNotIn("ignored_deps", cfg)  # Default's list is not Beta's
        cfg["ignored_deps"] = ["beta-only"]
        cfg["wine_prefix"] = "/beta-pfx"
        cfg["enable_gamemode"] = False
        config.save_config(cfg)
        disk = self.disk()
        self.assertEqual(disk["profiles"]["Beta"]["ignored_deps"], ["beta-only"])
        self.assertEqual(disk["profiles"]["Default"]["ignored_deps"], ["x"])
        self.assertEqual(disk["profiles"]["Default"]["wine_prefix"], "/pfx")
        self.assertEqual(disk["profiles"]["Beta"]["wine_prefix"], "/beta-pfx")
        self.assertIs(disk["enable_gamemode"], False)
        config.set_active_profile("Default")
        self.assertEqual(config.load_config()["ignored_deps"], ["x"])
        self.assertEqual(config.load_config()["wine_prefix"], "/pfx")
        self.assertIs(config.load_config()["enable_gamemode"], False)

    def test_a_stale_flat_dict_saves_into_its_own_profile(self):
        self.flat_config()
        config.save_config(config.load_config())
        config.add_profile("Beta", self.b)
        stale = config.load_config()  # Default
        config.set_active_profile("Beta")
        stale["wine_prefix"] = "/changed"
        config.save_config(stale)
        self.assertEqual(self.disk()["profiles"]["Default"]["wine_prefix"], "/changed")
        self.assertNotIn("wine_prefix", self.disk()["profiles"]["Beta"])
        self.assertEqual(config.active_profile_name(), "Beta")

    def test_find_spt_root_follows_the_active_profile(self):
        self.flat_config()
        config.save_config(config.load_config())
        config.add_profile("Beta", self.b)
        config.set_active_profile("Beta")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SPT_PATH", None)
            self.assertEqual(paths.find_spt_root(), self.b.resolve())
            config.set_active_profile("Default")
            self.assertEqual(paths.find_spt_root(), self.a.resolve())

    def test_new_profile_fills_defaults_from_its_spt_folder(self):
        self.flat_config()
        config.add_profile("  Beta  ", self.b)
        self.assertEqual(config.profile_names(), ["Default", "Beta"])
        s = config.profile_settings("Beta")
        root = self.b.resolve()
        self.assertEqual((s["spt_path"], s["staged_dir"], s["server_script"], s["launcher_script"]),
                         (str(root), str(root / ".staged"), str(root / "server.sh"), str(root / "launcher.sh")))
        self.assertEqual(config.active_profile_name(), "Default")  # creating does not switch; the window does

    def test_name_rules(self):
        self.flat_config()
        for bad in ("", "   ", "x" * 41, "tab\there"):
            with self.assertRaises(config.ProfileError, msg=repr(bad)):
                config.add_profile(bad, self.b)
        config.add_profile("x" * 40, self.b)  # exactly the limit is fine
        c = self.root / "installC"
        c.mkdir()
        for dup in ("default", "DEFAULT", " Default ", "X" * 40):
            with self.assertRaises(config.ProfileError, msg=dup):
                config.add_profile(dup, c)
        self.assertEqual(len(config.profile_names()), 2)

    def test_two_profiles_cannot_share_an_spt_folder(self):
        self.flat_config()
        with self.assertRaises(config.ProfileError):
            config.add_profile("Same", self.a)
        with self.assertRaises(config.ProfileError):
            config.add_profile("Same", self.root / "installA" / ".." / "installA")  # same folder, spelled differently
        link = self.root / "link"
        link.symlink_to(self.a)
        with self.assertRaises(config.ProfileError):
            config.add_profile("Same", link)
        self.assertEqual(config.profile_using_spt(str(link)), "Default")
        self.assertIsNone(config.profile_using_spt(str(self.a), exclude="Default"))
        with self.assertRaises(config.ProfileError):
            config.add_profile("Gone", self.root / "does-not-exist")
        self.assertEqual(config.profile_names(), ["Default"])

    def test_rename_rules_and_presets_follow(self):
        self.flat_config()
        config.add_profile("Beta", self.b)
        slug_dir = config.presets_dir("Beta")
        config.rename_profile("Beta", "Gamma")
        self.assertEqual(config.profile_names(), ["Default", "Gamma"])
        self.assertEqual(config.presets_dir("Gamma"), slug_dir)  # same folder: presets are not lost
        self.assertEqual(config.profile_settings("Gamma")["spt_path"], str(self.b.resolve()))
        config.rename_profile("Gamma", "GAMMA")  # only the case changes: allowed
        self.assertEqual(config.profile_names(), ["Default", "GAMMA"])
        for bad in ("default", "", "y" * 41):
            with self.assertRaises(config.ProfileError):
                config.rename_profile("GAMMA", bad)
        with self.assertRaises(config.ProfileError):
            config.rename_profile("nope", "Z")
        config.rename_profile("Default", "Main")  # the legacy profile keeps the old presets folder
        self.assertEqual(config.presets_dir("Main"), self.presets)
        self.assertEqual(config.active_profile_name(), "Main")

    def test_delete_rules(self):
        self.flat_config()
        config.add_profile("Beta", self.b)
        staged = self.b / ".staged"
        (staged / "client" / "M").mkdir(parents=True)
        pdir = config.presets_dir("Beta")
        pdir.mkdir(parents=True)
        (pdir / "p.json").write_text("{}")
        with self.assertRaises(config.ProfileError):
            config.delete_profile("Default")  # the one in use
        with self.assertRaises(config.ProfileError):
            config.delete_profile("nope")
        config.delete_profile("Beta")
        self.assertEqual(config.profile_names(), ["Default"])
        self.assertTrue((staged / "client" / "M").exists() and self.b.exists())  # never touches mods or installs
        self.assertTrue((pdir / "p.json").exists())  # presets kept unless asked
        config.set_active_profile("Default")
        with self.assertRaises(config.ProfileError):
            config.delete_profile("Default")  # the last one

    def test_delete_can_also_delete_that_profiles_presets_only(self):
        self.flat_config()
        config.add_profile("Beta", self.b)
        config.add_profile("Gamma", self.root)
        for n in ("Beta", "Gamma"):
            d = config.presets_dir(n)
            d.mkdir(parents=True)
            (d / "p.json").write_text("{}")
        self.presets.mkdir(exist_ok=True)
        (self.presets / "default.json").write_text("{}")
        config.delete_profile("Beta", delete_presets=True)
        self.assertFalse(config.presets_dir("Gamma").parent.joinpath("beta").exists())
        self.assertTrue((config.presets_dir("Gamma") / "p.json").exists())
        self.assertTrue((self.presets / "default.json").exists())
        self.assertTrue(self.b.exists())

    def test_a_profile_whose_folder_is_gone_can_still_be_deleted(self):
        self.flat_config()
        config.add_profile("Beta", self.b)
        self.b.rmdir()
        self.assertEqual(config.profile_settings("Beta")["spt_path"], str(self.b.resolve()))
        config.delete_profile("Beta")
        self.assertEqual(config.profile_names(), ["Default"])

    def test_presets_dir_per_profile_and_slug_safety(self):
        self.flat_config()
        self.assertEqual(config.presets_dir(), self.presets)  # Default: the existing folder, nothing moved
        tricky = ["../x", "..", "a/b\\c", "Ünï cödé", "日本語", "X", "x", "A B", "a_b"]
        made = {}
        for i, name in enumerate(tricky):
            folder = self.root / f"inst{i}"
            folder.mkdir()
            try:
                config.add_profile(name, folder)
            except config.ProfileError:
                self.assertIn(name.casefold(), [n.casefold() for n in config.profile_names()], name)  # only the case twin
                continue
            made[name] = config.presets_dir(name)
        self.assertNotIn("x", made)  # 'x' collides with 'X' case-insensitively
        base = (self.presets / "profiles").resolve()
        for name, d in made.items():
            self.assertEqual(d.resolve().parent, base, name)  # always directly inside presets/profiles/
            self.assertNotIn("..", d.name)
        self.assertEqual(len(set(made.values())), len(made))  # 'A B' and 'a_b' got different folders
        self.assertGreaterEqual(len(made), 6)

    def test_a_new_profile_never_inherits_a_deleted_profiles_kept_presets(self):
        self.flat_config()
        config.add_profile("Beta", self.b)
        d = config.presets_dir("Beta")
        d.mkdir(parents=True)
        (d / "old.json").write_text("{}")
        config.delete_profile("Beta")
        config.add_profile("Beta", self.b)
        self.assertNotEqual(config.presets_dir("Beta"), d)
        self.assertEqual(list(config.presets_dir("Beta").glob("*.json")), [])

    def test_set_active_unknown_profile_is_refused(self):
        self.flat_config()
        with self.assertRaises(config.ProfileError):
            config.set_active_profile("nope")
        self.assertEqual(config.active_profile_name(), "Default")

    def test_unwritable_config_reports_and_does_not_raise(self):
        self.flat_config()
        with mock.patch.object(config, "CONFIG_FILE", self.root / "no-such-dir" / "deep" / "config.json"), \
                mock.patch.object(Path, "mkdir", side_effect=OSError("read-only")):
            self.assertFalse(config.save_config({"a": 1}))
            with self.assertRaises(config.ProfileError):
                config.add_profile("Beta", self.b)

    def test_preset_filename_is_safe(self):
        from spt_stash.presetfiles import preset_filename

        self.assertEqual(preset_filename("../../etc/passwd"), "etcpasswd")
        self.assertEqual(preset_filename("..."), "Untitled_Preset")
        self.assertEqual(preset_filename(""), "Untitled_Preset")
        self.assertEqual(preset_filename('a:b*c?"d'), "abcd")
        self.assertEqual(preset_filename("x\x00y\ny"), "xyy")
        self.assertLessEqual(len(preset_filename("z" * 500)), 100)
        self.assertEqual(preset_filename(None, "F"), "F")

    def test_a_preset_names_folders_not_paths(self):
        from spt_stash.presetfiles import PresetError, is_plain_name, parse_preset_text, read_preset_file

        for bad in ("../..", "..", ".", "", "  ", "a/b", "a\\b", "/etc", "x/../y", "a\x00b", None, 5):
            self.assertFalse(is_plain_name(bad), repr(bad))
        for good in ("SAIN", "Some Mod 1.2", "tarkin-HideoutCat", "Ünï cödé", "WTT-ServerCommonLib", "a..b", ".hidden"):
            self.assertTrue(is_plain_name(good), good)
        for bad in ("../..", "a/b", "a\\b", ".."):
            with self.assertRaises(PresetError, msg=bad):
                parse_preset_text(json.dumps({"name": "x", "mods": [{"name": "ok"}, {"name": bad, "type": "Client"}]}))
        self.assertEqual(len(parse_preset_text(json.dumps({"name": "x", "mods": [{"name": "ok"}, {"name": "a..b"}]}))["mods"]), 2)
        bom = self.root / "bom.json"
        bom.write_bytes(b"\xef\xbb\xbf" + json.dumps({"name": "with bom", "mods": []}).encode())  # some editors add one
        self.assertEqual(read_preset_file(bom)["name"], "with bom")

    def test_a_profile_cannot_share_a_staging_folder_and_a_hand_edited_slug_stays_inside(self):
        self.flat_config()
        a, b = self.root / "instA", self.root / "instB"
        a.mkdir()
        b.mkdir()
        config.add_profile("A", a)
        staged_a = config.profile_settings("A")["staged_dir"]
        self.assertEqual(config.profile_using_staged_dir(staged_a), "A")
        self.assertEqual(config.profile_using_staged_dir(staged_a, exclude="A"), None)
        self.assertEqual(config.profile_using_staged_dir(str(Path(staged_a) / ".." / ".staged")), "A")  # spelled differently
        self.assertEqual(config.profile_using_staged_dir(str(b / ".staged")), None)
        self.assertEqual(config.profile_using_staged_dir(""), None)
        state = self.disk()
        state["profiles"]["A"]["presets_slug"] = "../escape"  # a hand-edited config
        self.cfg_file.write_text(json.dumps(state))
        d = config.presets_dir("A").resolve()
        self.assertEqual(d.parent, (self.presets / "profiles").resolve(), d)

    def test_preset_import_validation(self):
        from spt_stash.presetfiles import MAX_PRESET_BYTES, PresetError, parse_preset_text, read_preset_file, spt_major

        good = {"name": " My Setup ", "description": "d", "spt_version": "SPT 4.1.6", "created_at": "t", "file_path": "/home/me/x",
                "evil": 1, "mods": [{"name": "A", "title": "A mod", "type": "Client", "version": "1", "link": "l", "extra": {"x": 1}}]}
        out = parse_preset_text(json.dumps(good))
        self.assertEqual(out["name"], "My Setup")
        self.assertEqual(out["mods"], [{"name": "A", "title": "A mod", "type": "Client", "version": "1", "link": "l"}])
        self.assertNotIn("file_path", out)  # a path from someone else's machine never lands in our presets
        self.assertNotIn("evil", out)
        self.assertEqual(out["spt_version"], "SPT 4.1.6")
        for bad in ("", "not json", "[]", "null", "42", '{"name": "x"}', '{"mods": []}', '{"name": "", "mods": []}',
                    '{"name": 5, "mods": []}', '{"name": "x", "mods": "A"}', '{"name": "x", "mods": ["A"]}',
                    '{"name": "x", "mods": [{"title": "no name"}]}', '{"name": "x", "mods": [{"name": 3}]}'):
            with self.assertRaises(PresetError, msg=bad):
                parse_preset_text(bad)
        with self.assertRaises(PresetError):
            parse_preset_text('{"name": "x", "mods": [], "pad": "' + "a" * (MAX_PRESET_BYTES + 1) + '"}')
        self.assertEqual(parse_preset_text('{"name": "empty", "mods": []}')["mods"], [])
        garbage = self.root / "g.json"
        garbage.write_bytes(b"\xff\xfe\x00garbage")
        with self.assertRaises(PresetError):
            read_preset_file(garbage)
        with self.assertRaises(PresetError):
            read_preset_file(self.root / "missing.json")
        html_file = self.root / "m.html"
        html_file.write_text('<html><script id="stash-manifest-data" type="application/json">' + json.dumps(good) + "</script></html>")
        self.assertEqual(read_preset_file(html_file)["name"], "My Setup")
        html_file.write_text("<html>nothing</html>")
        with self.assertRaises(PresetError):
            read_preset_file(html_file)
        self.assertEqual((spt_major("SPT 4.1.6"), spt_major("5.0.0"), spt_major(""), spt_major(None), spt_major("unknown")), (4, 5, None, None, None))


class TestSVM(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.svm = self.root / "SPT/SPT_Runtime/user/mods/[SVM] Server Value Modifier"
        (self.svm / "Loader").mkdir(parents=True)
        (self.svm / "ServerValueModifier.dll").touch()

    def test_needs_a_preset_until_one_is_applied(self):
        from spt_stash.system.svm import find_svm, needs_preset

        self.assertEqual(find_svm(self.root / "SPT"), self.svm)
        self.assertIsNone(find_svm(self.root / "nowhere"))
        loader = self.svm / "Loader/loader.json"
        for text in (None, "broken", "[]", '{"CurrentlySelectedPreset":"null"}', '{"CurrentlySelectedPreset":"Mine"}'):
            if text is not None:
                loader.write_text(text)
            self.assertTrue(needs_preset(self.svm), text)
        (self.svm / "Presets").mkdir()
        (self.svm / "Presets/Mine.json").write_text("{}")
        self.assertFalse(needs_preset(self.svm))

    def test_greed_in_the_spt_folder_follows_svm_updates(self):
        from spt_stash.system.svm import refresh_greed

        spt = self.root / "SPT"
        self.assertIsNone(refresh_greed(spt, self.svm))
        for build in (b"one", b"two"):  # same size, so only the content tells them apart
            (self.svm / "Greed.exe").write_bytes(build)
            self.assertEqual(refresh_greed(spt, self.svm).read_bytes(), build)

    def test_launch_command_installs_only_what_the_prefix_lacks(self):
        from spt_stash.system.svm import launch_command, missing_dotnet

        greed, prefix = self.root / "Greed.exe", self.root / "my prefix"
        greed.write_bytes(b'\x00{"name": "Microsoft.WindowsDesktop.App",\r\n  "version": "10.0.0"}\x00')
        shared = prefix / "drive_c/Program Files/dotnet/shared/Microsoft.WindowsDesktop.App"
        (shared / "9.0.7").mkdir(parents=True)
        self.assertEqual(missing_dotnet(greed, prefix), 10)
        script = launch_command(greed, prefix, ["umu"], ["umu", "winetricks"], 10)[2].splitlines()
        self.assertEqual(script[0], "umu winetricks -q dotnetdesktop10 || exit 3")
        self.assertIn("reg add", script[1])
        self.assertEqual(script[2], f"exec umu {greed}")
        (shared / "10.0.16").mkdir()
        self.assertIsNone(missing_dotnet(greed, prefix))
        (prefix / "user.reg").write_text('[Software\\\\Wine\\\\AppDefaults\\\\Greed.exe] 1787951530\n"Version"="win81"\n')
        self.assertEqual(launch_command(greed, prefix, ["umu"], ["umu", "winetricks"])[2], f"exec umu {greed}")

    def test_prefix_from_spts_launcher_and_the_proton_that_made_it(self):
        from spt_stash.system.hardware import find_wine_prefix, prefix_proton

        spt, prefix = self.root / "SPT", self.root / "game-prefix"
        (self.root / "SPT-Prefix/drive_c").mkdir(parents=True)
        self.assertEqual(find_wine_prefix(spt), (self.root / "SPT-Prefix").resolve())
        settings = spt / "SPT_Runtime/user/Launcher/LauncherSettings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"LinuxSettings": {"PrefixPath": str(prefix)}}))
        self.assertEqual(find_wine_prefix(spt), (self.root / "SPT-Prefix").resolve())  # it doesn't exist yet
        (prefix / "drive_c").mkdir(parents=True)
        self.assertEqual(find_wine_prefix(spt), prefix.resolve())
        self.assertEqual(find_wine_prefix(spt, "/mine"), Path("/mine"))

        proton = self.root / "GE-Proton11-14-x86_64"
        self.assertIsNone(prefix_proton(prefix))
        (prefix / "config_info").write_text(f"11.0-100\n{proton}/files/share/fonts/\n{proton}/files/lib/\n")
        self.assertIsNone(prefix_proton(prefix))  # that Proton was removed
        proton.mkdir()
        (proton / "proton").touch()
        self.assertEqual(prefix_proton(prefix), proton)


if __name__ == "__main__":
    unittest.main()
