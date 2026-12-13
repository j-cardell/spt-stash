#!/usr/bin/env python3
"""
SPT Stash — Native Unit Tests Suite
Tests catalog matching, semver parsing, metadata sidecars, preset exports, and staging helpers.
"""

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

        from spt_stash.ui.main_window import SPTModManagerWindow
        self._app = QApplication.instance() or QApplication([])  # keep a reference so Qt does not tear it down
        win = SPTModManagerWindow()
        self.assertEqual(win.tabs.count(), 5)
        self.assertEqual(len(win.nav_buttons), 5)
        self.assertTrue(hasattr(win, "toast"))
        self.assertTrue(win.server_dot.text().strip())  # the status dot must actually have a glyph to colour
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

    def test_catalog_parse_merge_and_sync(self):
        from spt_stash.catalog import workers as W

        def block(i, slug, title, ver):
            return (
                f'<a href="https://sp-mod.com/mod/{i}/{slug}"><span class="group-hover:underline">{title}</span>'
                f'<span class="text-nowrap font-light text-gray-400">{ver}</span>Created by tester</a>'
            )

        page = "".join(block(i, f"m{i}", f"Mod {i}", "1.0.0") for i in (30, 29, 28))
        entries = W.parse_listing(page)
        self.assertEqual([e["title"] for e in entries], ["Mod 30", "Mod 29", "Mod 28"])
        self.assertEqual(entries[0]["download_url"], "https://sp-mod.com/mod/download/30/m30/1.0.0")

        cache = W.parse_listing(block(29, "m29", "Mod 29", "1.0.0") + block(28, "m28", "Mod 28", "1.0.0"))
        merged, n_new, n_changed = W.merge_catalog(cache, W.parse_listing(page.replace("Mod 28</span><span class=\"text-nowrap font-light text-gray-400\">1.0.0", "Mod 28</span><span class=\"text-nowrap font-light text-gray-400\">1.1.0")))
        self.assertEqual((n_new, n_changed), (1, 1))
        self.assertEqual([m["title"] for m in merged][0], "Mod 30")

        t = W.RSSFetcherThread()
        calls = []

        def fake(url):
            calls.append(url)
            return page if "order=updated" not in url else block(28, "m28", "Mod 28", "1.0.0")

        t._page = fake
        with mock.patch.object(W.time, "sleep", lambda s: None):
            merged, changed = t._sync(W.parse_listing(page))
            self.assertFalse(changed)
            self.assertEqual(len(calls), 3)  # newest page + two clean updated pages when nothing changed
            calls.clear()
            t._page = lambda url: block(1, "a", "A", "1") + block(2, "b", "B", "1")  # ids ascending: site changed
            self.assertIsNone(t._sync(W.parse_listing(page)))  # falls back to a full fetch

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
        self.assertEqual(sum(waits), 2)  # honours Retry-After; slept in 0.25s slices so a stop request can cut in

    def test_sync_walks_until_it_meets_a_cached_mod(self):
        from spt_stash.catalog import workers as W

        def block(i):
            return (
                f'<a href="https://sp-mod.com/mod/{i}/m{i}"><span class="group-hover:underline">Mod {i}</span>'
                f'<span class="text-nowrap font-light text-gray-400">1.0.0</span></a>'
            )

        def page(n):  # 10 mods per page, ids 100 downwards
            return "".join(block(100 - (n - 1) * 10 - k) for k in range(10))

        cache = W.parse_listing("".join(block(i) for i in range(60, 0, -1)))  # has ids 60..1; ids 61..100 are new
        calls = []
        t = W.RSSFetcherThread()

        def fake(url):
            calls.append(url)
            m = re.search(r"page=(\d+)", url)
            return page(int(m.group(1))) if "order=updated" not in url else page(1)

        t._page = fake
        with mock.patch.object(W.time, "sleep", lambda s: None):
            merged, changed = t._sync(cache)
        new_pages = [u for u in calls if "order=updated" not in u]
        self.assertEqual(len(merged), 100)  # all 40 new mods, however many pages that took
        self.assertTrue(changed)
        self.assertEqual(len(new_pages), 5)  # pages 1-4 are all new, page 5 reaches cached mods and stops

    def test_full_refresh_due(self):
        from spt_stash import paths as P
        from spt_stash.catalog import workers as W

        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(P, "CATALOG_CACHE_FILE", Path(d) / "catalog.json"):
                t = W.RSSFetcherThread()
                self.assertTrue(t._full_refresh_due())  # never fully refreshed
                stamp = Path(d) / "catalog.full"
                stamp.touch()
                self.assertFalse(t._full_refresh_due())
                old = time.time() - (W.FULL_REFRESH_DAYS + 1) * 86400
                os.utime(stamp, (old, old))
                self.assertTrue(t._full_refresh_due())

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

        card = (
            '<a href="https://sp-mod.com/mod/2310/wtt-commonlib"><p class="truncate">WTT - CommonLib</span>\n'
            '<span class="shrink-0"><!--[if BLOCK]><![endif]--></span></p></a>'
        )
        page = '<a href="https://sp-mod.com/mod/1/self">x</a>' + card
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
                with mock.patch.object(D, "urlopen_retry", lambda *a, **k: mock.Mock(read=lambda: page.encode())), \
                        mock.patch.object(D, "find_spt_root", lambda: root):
                    deps = D.fetch_mod_dependencies_sync({"link": "https://sp-mod.com/mod/1/self"})
                self.assertEqual([x["title"] for x in deps], ["WTT - CommonLib"])  # no leftover markup in the title
                self.assertEqual(deps[0]["status"], "ENABLED")  # found by Forge id, not by guessing the folder name
                self.assertEqual(D.check_dep_status("Something Else", "https://sp-mod.com/mod/9999/nope")[0], "MISSING")
                (paths.CLIENT_MODS_DIR / "WTT-ClientCommonLib").unlink()
                (paths.SERVER_MODS_DIR / "WTT-ServerCommonLib").unlink()
                D._index_cache = (0.0, {})
                self.assertEqual(D.check_dep_status("WTT - CommonLib", "https://sp-mod.com/mod/2310/x")[0], "STAGED_DISABLED")
            finally:
                paths.STAGED_DIR, paths.STAGED_CLIENT, paths.STAGED_SERVER, paths.CLIENT_MODS_DIR, paths.SERVER_MODS_DIR = old
                D._index_cache = (0.0, {})

    def test_failed_dependency_fetch_is_reported(self):
        import io
        import urllib.error

        from spt_stash.catalog import dependencies as D

        err = urllib.error.HTTPError("u", 429, "Too Many", {"Retry-After": "0"}, io.BytesIO(b""))
        errors = []
        with mock.patch.object(D, "urlopen_retry", side_effect=err):
            self.assertEqual(D.fetch_mod_dependencies_sync({"link": "https://sp-mod.com/mod/5/x"}, errors=errors), [])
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

        from spt_stash.catalog import workers as W

        self._qapp = QApplication.instance() or QApplication([])  # the window test shares this one: it must be a QApplication
        with tempfile.TemporaryDirectory() as d:
            cache = Path(d) / "catalog.json"
            cache.write_text(json.dumps([{"title": "A", "link": "https://sp-mod.com/mod/5/a", "version": "1", "spt_version": ""}]))
            with mock.patch.object(paths, "CATALOG_CACHE_FILE", cache):
                t = W.RSSFetcherThread()

                def slow_page(url):  # a listing request that is still in flight when the window closes
                    while not t.isInterruptionRequested():
                        time.sleep(0.01)
                    raise InterruptedError

                t._page = slow_page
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
        from spt_stash import paths
        from spt_stash.catalog import workers as W

        def e(i, slug, title, ver="1.0.0"):
            return {"title": title, "link": f"https://sp-mod.com/mod/{i}/{slug}", "version": ver, "spt_version": "SPT 4.1.6", "download_url": "u"}

        old, new = e(3310, "world-mail-16", "World Mail -> 16 Translations"), e(3310, "world-mail-add-16", "World Mail -> Add 16 Translations")
        merged, n_new, n_changed = W.merge_catalog([old, e(1, "a", "A")], [new])  # the Forge renamed the page: same mod id
        self.assertEqual((n_new, n_changed), (0, 1))
        self.assertEqual([m["title"] for m in merged], ["World Mail -> Add 16 Translations", "A"])  # replaced in place
        self.assertEqual(W.merge_catalog(merged, [new])[1:], (0, 0))  # nothing left to do the second time
        # a catalog saved before renames were told apart already holds both: the newest version stays, the earlier entry on a tie
        a, b = e(7, "x-old", "X", "2.0.1"), e(7, "x-new", "X (new page)", "1.12.1")
        self.assertEqual(W.dedupe_catalog([b, e(8, "y", "Y"), a]), [e(8, "y", "Y"), a])
        self.assertEqual(W.dedupe_catalog([e(9, "p", "P"), e(9, "q", "Q")]), [e(9, "p", "P")])
        self.assertEqual(W.dedupe_catalog([e(1, "a", "A"), e(2, "b", "B")]), [e(1, "a", "A"), e(2, "b", "B")])
        # loading such a catalog cleans it, in what is shown and in the file
        with tempfile.TemporaryDirectory() as d, mock.patch.object(paths, "CATALOG_CACHE_FILE", Path(d) / "catalog.json"):
            paths.CATALOG_CACHE_FILE.write_text(json.dumps([old, new, e(1, "a", "A")]))
            t, shown = W.RSSFetcherThread(), []
            t.fetched.connect(shown.append)
            with mock.patch.object(W.RSSFetcherThread, "_sync", lambda self, cache: (cache, False)), mock.patch.object(W.RSSFetcherThread, "_full_refresh_due", lambda self: False):
                t.run()
            self.assertEqual([m["link"].split("/")[-2] for m in shown[0]], ["3310", "1"])
            self.assertEqual(len(json.loads(paths.CATALOG_CACHE_FILE.read_text())), 2)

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
        self.assertEqual({k: prof[k] for k in config.PROFILE_KEYS}, {k: flat[k] for k in config.PROFILE_KEYS})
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


if __name__ == "__main__":
    unittest.main()
