#!/usr/bin/env python3
"""SPT Stash — background QThread workers for mod install, download, fika sync."""

import logging
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from .. import paths
from ..catalog.dependencies import fetch_mod_dependencies_sync
from ..catalog.http import urlopen_retry
from ..catalog.matching import find_best_catalog_match_global, find_exact_catalog_match
from ..paths import DOWNLOADS_CACHE_DIR
from ..system.procenv import external_env
from .links import create_relative_symlink
from .metadata import load_mod_meta, save_mod_meta
from .shipped import build_manifest, file_hash, is_bookkeeping, read_manifest, write_manifest
from .versions import detect_version

logger = logging.getLogger(__name__)


def normalize_windows_paths(root):
    """Turn entries literally named 'BepInEx\\plugins\\X.dll' (zips built on Windows) into real folders.

    Returns the number of files fixed. Empty directory markers ('A\\B\\') are dropped.
    """
    fixed = 0
    for p in [q for q in Path(root).rglob("*") if "\\" in q.name]:
        if p.name.endswith("\\"):  # directory marker the extractor wrote as a 0-byte file
            if p.is_file() and p.stat().st_size == 0:
                p.unlink()
            continue
        dest = p.parent / p.name.replace("\\", "/")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), str(dest))
        fixed += 1
    return fixed


# Archive folders (relative to the game root) whose files belong in the game folder, not in the mod stash.
GAME_ROOT_DIRS = ("EscapeFromTarkov_Data", "BepInEx/patchers")


def install_game_root_files(extract_dir, game_root):
    """Copy files an archive ships for the game folder (e.g. EscapeFromTarkov_Data/Managed/*.dll).

    Dynamic Maps needs Unity.VectorGraphics.dll there. Existing files are never overwritten, and nothing
    outside GAME_ROOT_DIRS is touched. shortcut: these files aren't tracked per mod, so deleting a mod leaves
    them behind, add a manifest in .meta.json if that ever matters.
    Returns the relative paths added.
    """
    extract_dir, game_root = Path(extract_dir).resolve(), Path(game_root).resolve()
    added = []
    for sub in GAME_ROOT_DIRS:
        src_root = extract_dir / sub
        if not src_root.is_dir():
            continue
        for src in sorted(p for p in src_root.rglob("*") if p.is_file()):
            rel = src.relative_to(extract_dir)
            dest = (game_root / rel).resolve()
            if game_root not in dest.parents or dest.exists():
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            added.append(rel.as_posix())
    return added


_CODE_SUFFIXES = (".dll", ".exe", ".so", ".pdb", ".deps.json", ".runtimeconfig.json")


def _is_code(path):
    return path.name.lower().endswith(_CODE_SUFFIXES)


def carry_over_user_files(old_dir, new_dir, old_manifest=None, new_files=None):
    """Decide what an update does with each file of the old folder, so it never deletes what belongs to the user.

    With a record of what the old release shipped (old_manifest):
      - a file the release did not ship (the user's, or made by the mod) is kept, whatever its type;
      - a shipped file the new release also ships: the new one wins, except a non-code file the user edited, which is kept;
      - a shipped file the new release dropped is deleted, unless it is a non-code file the user edited.
    Without a record (a mod installed before records existed): keep every non-code file the new release lacks, so nothing
    of the user's is lost; the cost is that a file a release dropped on purpose can linger until the next update.
    Old code is never carried over, so a plugin removed in the new release is not left running next to it.
    Returns the paths kept or restored.
    """
    new_files = new_files or {}
    kept = []
    for src in sorted(p for p in old_dir.rglob("*") if p.is_file() or p.is_symlink()):
        if is_bookkeeping(src.name):
            continue
        rel = src.relative_to(old_dir)
        key = rel.as_posix()
        dst = new_dir / rel
        in_new = dst.exists() or dst.is_symlink()
        code = _is_code(src)
        if old_manifest is None:
            keep = not in_new and not code
        elif key not in old_manifest:
            keep = not in_new  # made after install: ours to keep (if the release now ships the same name, the release wins)
        else:
            edited = not src.is_symlink() and file_hash(src) != old_manifest[key]
            keep = edited and not code
        if keep:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if in_new:
                dst.unlink()
            shutil.copy2(src, dst, follow_symlinks=False)
            kept.append(rel)
    return kept


def swap_in_staged(item, target_staged):
    """Move a freshly extracted mod into the stash, replacing an older copy safely: the old one is kept aside until the new one
    is in place (and put back if that fails), and an update keeps the old copy's user files (see carry_over_user_files)."""
    bak_path = target_staged.parent / f".{target_staged.name}.bak"

    if bak_path.exists():
        if bak_path.is_dir():
            shutil.rmtree(bak_path)
        else:
            bak_path.unlink()

    if target_staged.exists():
        target_staged.rename(bak_path)

    try:
        shipped = build_manifest(item) if item.is_dir() else None  # what this release ships, before anything is added to it
        shutil.move(str(item), str(target_staged))
        if bak_path.is_dir() and target_staged.is_dir():
            carry_over_user_files(bak_path, target_staged, read_manifest(bak_path), shipped)
        if shipped is not None:
            write_manifest(target_staged, shipped)
        if bak_path.exists():
            if bak_path.is_dir():
                shutil.rmtree(bak_path)
            else:
                bak_path.unlink()
    except Exception:
        if bak_path.exists():
            if target_staged.exists():
                if target_staged.is_dir():
                    shutil.rmtree(target_staged)
                else:
                    target_staged.unlink()
            bak_path.rename(target_staged)
        raise


class ModInstallerThread(QThread):
    finished = Signal(bool, str)

    def __init__(self, archive_path, mod_info=None, excluded_files=None, track_updates=True):
        super().__init__()
        self.archive_path = Path(archive_path)
        self.mod_info = mod_info
        self.track_updates = track_updates  # False: keep this exact version, never look it up on the Forge
        self.excluded_files = set(excluded_files) if excluded_files else set()
        self._staged_parts = []

    def _share_version_between_parts(self):
        """A client+server archive is one mod: give parts with no detectable version the version a sibling has."""
        metas = [(p, load_mod_meta(p) or {}) for p in self._staged_parts]
        known = next((m["version"] for _, m in metas if m.get("version")), "")
        for p, m in metas:
            if known and not m.get("version"):
                m["version"] = known
                save_mod_meta(p, m)

    def _save_staged_metadata(self, target_staged):
        # Folders and single files (a bare .dll or .exe) both get a record; skipping files left an updated mod showing its
        # old version, and an update badge that never cleared.
        self._staged_parts.append(target_staged)
        # What the archive actually is: the plugin's own version, else the file name; never the catalog's latest.
        version = detect_version(target_staged, self.archive_path.stem)
        clean_disp = re.sub(r"([a-z])([A-Z])", r"\1 \2", re.sub(r"\.dll$", "", target_staged.name, flags=re.I))

        if not self.track_updates:
            meta = {
                "name": target_staged.name,
                "title": clean_disp,
                "link": "",
                "author": "Local Archive",
                "version": version,
                "category": "Custom Local Mod",
                "description": f"Installed from {self.archive_path.name}; not checked against the Forge.",
                "source": "local_archive_pinned",
                "check_updates": False,
            }
        elif self.mod_info:
            meta = self.mod_info
            # An archive can ship another Forge mod inside it (Epic's All in One ships Project Refresh). That part
            # gets its own identity and a note of what it came with, not the bundle's title and version.
            own = find_exact_catalog_match(target_staged.name)
            if own and own.get("link") and own["link"] != meta.get("link"):
                meta = {
                    **own,
                    "author": own.get("creator", "Community"),
                    "version": detect_version(target_staged, ""),
                    "bundled_in": {
                        "title": meta.get("title", ""),
                        "version": meta.get("version", ""),
                        "link": meta.get("link", ""),
                        "author": meta.get("creator") or meta.get("author", ""),
                    },
                }
        else:
            matched = find_best_catalog_match_global(target_staged.name) or find_best_catalog_match_global(
                self.archive_path.name
            )
            if matched:
                meta = {
                    "name": target_staged.name,
                    "title": matched.get("title", target_staged.name),
                    "link": matched.get("link", ""),
                    "author": matched.get("creator", "Community"),
                    "version": version,
                    "image_url": matched.get("image_url", ""),
                    "category": matched.get("category", "Other"),
                    "description": matched.get("description", ""),
                    "source": "local_archive_matched",
                }
            else:
                meta = {
                    "name": target_staged.name,
                    "title": clean_disp,
                    "link": "",
                    "author": "Local Archive",
                    "version": version,
                    "image_url": "",
                    "category": "Custom Local Mod",
                    "description": f"Locally installed archive package ({self.archive_path.name})",
                    "source": "local_archive_unlisted",
                }
        save_mod_meta(target_staged, meta)

    def run(self):
        try:
            temp_extract = DOWNLOADS_CACHE_DIR / f"temp_{self.archive_path.stem}"
            if temp_extract.exists():
                shutil.rmtree(temp_extract)
            temp_extract.mkdir(parents=True, exist_ok=True)

            if self.archive_path.suffix.lower() == ".zip":
                with zipfile.ZipFile(self.archive_path, "r") as z:
                    z.extractall(temp_extract)
            elif self.archive_path.suffix.lower() == ".7z":
                res = subprocess.run(
                    ["7z", "x", "-y", f"-o{temp_extract}", str(self.archive_path)],
                    capture_output=True,
                    text=True,
                    env=external_env(),
                )
                if res.returncode != 0:
                    self.finished.emit(False, f"7z Extraction error: {res.stderr}")
                    return
            else:
                self.finished.emit(False, "Unsupported archive format.")
                return

            normalize_windows_paths(temp_extract)

            # Purge user-excluded files
            if self.excluded_files:
                for p in list(temp_extract.rglob("*")):
                    if p.is_file():
                        rel_str = str(p.relative_to(temp_extract)).replace("\\", "/")
                        filename = p.name
                        if (
                            rel_str in self.excluded_files
                            or filename in self.excluded_files
                            or any(ex in rel_str for ex in self.excluded_files)
                        ):
                            try:
                                p.unlink()
                            except Exception:
                                pass

            bepin_src = None
            user_mods_src = None

            for p in temp_extract.rglob("*"):
                if p.is_dir():
                    if p.name.lower() == "plugins" and p.parent.name.lower() == "bepinex":
                        bepin_src = p
                    elif p.name.lower() == "mods" and p.parent.name.lower() == "user":
                        user_mods_src = p

            if bepin_src:
                self._stage_items(bepin_src, paths.STAGED_CLIENT, paths.CLIENT_MODS_DIR, from_bepin=True)
            if user_mods_src:
                self._stage_items(user_mods_src, paths.STAGED_SERVER, paths.SERVER_MODS_DIR, temp_extract=temp_extract)

            install_game_root_files(temp_extract, paths.CLIENT_MODS_DIR.parent.parent)

            if not bepin_src and not user_mods_src:
                top_items = [p for p in temp_extract.iterdir() if not p.name.startswith(".")]
                for item in top_items:
                    is_server = (item / "package.json").exists() if item.is_dir() else False
                    target_staged_dir = paths.STAGED_SERVER if is_server else paths.STAGED_CLIENT
                    target_live_dir = paths.SERVER_MODS_DIR if is_server else paths.CLIENT_MODS_DIR

                    target_staged = target_staged_dir / item.name
                    swap_in_staged(item, target_staged)

                    create_relative_symlink(target_staged, target_live_dir / item.name)
                    self._save_staged_metadata(target_staged)

            if not self.mod_info:
                self._share_version_between_parts()

            if temp_extract.exists():
                shutil.rmtree(temp_extract)

            if DOWNLOADS_CACHE_DIR in self.archive_path.parents and self.archive_path.exists():
                try:
                    self.archive_path.unlink()
                except Exception:
                    pass

            self.finished.emit(True, f"Successfully staged && symlinked {self.archive_path.name}")
        except Exception as e:
            self.finished.emit(False, str(e))

    def _stage_items(self, src_dir, staged_dir, live_dir, from_bepin=False, temp_extract=None):
        """Shared per-item stage+link loop used by both the client and server branches."""
        for item in src_dir.iterdir():
            # SVM: Greed.exe sits at the archive root and must be copied into the SVM mod dir
            if temp_extract is not None:
                greed_root = temp_extract / "Greed.exe"
                if greed_root.exists() and item.is_dir() and "server value modifier" in item.name.lower():
                    try:
                        shutil.copy2(greed_root, item / "Greed.exe")
                    except Exception as e:
                        logger.warning("Failed to copy Greed.exe into %s: %s", item.name, e)

            target_staged = staged_dir / item.name
            swap_in_staged(item, target_staged)

            create_relative_symlink(target_staged, live_dir / item.name)
            self._save_staged_metadata(target_staged)


class FikaSyncThread(QThread):
    updated = Signal(str, str)

    def __init__(self, mods_to_check, parent=None):
        super().__init__(parent)
        self.mods_to_check = mods_to_check

    def run(self):
        for mod in self.mods_to_check:
            if self.isInterruptionRequested():  # the window is closing
                return
            name = mod.get("name")
            if not name:
                continue
            staged_p = mod.get("staged_path")
            matched = find_best_catalog_match_global(name)
            if matched and matched.get("link"):
                try:
                    # Best effort and quick (short timeout, no backoff) so closing the window never waits long on it.
                    fetch_mod_dependencies_sync(matched, timeout=3)
                    self.msleep(500)  # one page per mod: pace it so this and the dependency audit don't trip the rate limit
                    f_stat = matched.get("fika_status")
                    if f_stat and f_stat != "Unknown":
                        meta = load_mod_meta(staged_p) or {}
                        meta["fika_status"] = f_stat
                        if mod.get("client_staged"):
                            save_mod_meta(mod["client_staged"], meta)
                        if mod.get("server_staged"):
                            save_mod_meta(mod["server_staged"], meta)
                        self.updated.emit(name, f_stat)
                except Exception as e:
                    logger.warning("Failed to persist fika status for %s: %s", name, e)


class ModDownloaderThread(QThread):
    progress = Signal(int, str)
    finished = Signal(bool, str, Path)

    def __init__(self, download_url, mod_title, parent=None):
        super().__init__(parent)
        self.download_url = download_url
        self.mod_title = mod_title

    def run(self):
        try:
            self.progress.emit(10, "Connecting to download server...")
            res = urlopen_retry(
                self.download_url,
                timeout=15,
                on_wait=lambda w: self.progress.emit(10, f"Rate limited by sp-mod.com, retrying in {w}s..."),
            )

            disposition = res.headers.get("Content-Disposition", "")
            filename = None
            if "filename=" in disposition:
                filename = disposition.split("filename=")[-1].strip('"; ')

            if not filename:
                final_url = res.url
                filename = Path(final_url.split("?")[0]).name
                if not filename or filename == "download":
                    filename = f"{self.mod_title.replace(' ', '_')}.zip"

            filename = Path(filename).name or f"{self.mod_title.replace(' ', '_')}.zip"  # strip any path components
            target_file = DOWNLOADS_CACHE_DIR / filename

            content_length = res.headers.get("Content-Length")
            total_bytes = int(content_length) if content_length and content_length.isdigit() else 0

            downloaded = 0
            block_size = 65536
            with open(target_file, "wb") as f:
                while True:
                    buffer = res.read(block_size)
                    if not buffer:
                        break
                    f.write(buffer)
                    downloaded += len(buffer)
                    if total_bytes > 0:
                        percent = int((downloaded / total_bytes) * 100)
                        self.progress.emit(
                            percent,
                            f"Downloading... {downloaded // 1024} KB / {total_bytes // 1024} KB ({percent}%)",
                        )
                    else:
                        self.progress.emit(50, f"Downloading... {downloaded // 1024} KB downloaded")

            self.progress.emit(100, f"Download Complete ({filename})")
            self.finished.emit(True, f"Successfully downloaded {filename}", target_file)
        except Exception as e:
            self.finished.emit(False, str(e), Path(""))
