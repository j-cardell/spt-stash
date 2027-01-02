#!/usr/bin/env python3
"""SPT Stash — symlink stage/purge helpers."""

import json
import os
import shutil
from pathlib import Path

from .. import paths
from .shipped import file_hash


def remove_path(p):
    """Remove a file, symlink, or directory tree at p, if it exists."""
    p = Path(p)
    if not (p.is_symlink() or p.exists()):
        return
    if p.is_symlink() or not p.is_dir():
        p.unlink()
    else:
        shutil.rmtree(p)


# Archive folders (relative to the game root) whose files belong in the game folder, not in the mod stash.
GAME_ROOT_DIRS = ("EscapeFromTarkov_Data", "BepInEx/patchers")


def install_game_root_files(extract_dir, game_root, replace=()):
    """Copy files an archive ships for the game folder (e.g. EscapeFromTarkov_Data/Managed/*.dll).

    Dynamic Maps needs Unity.VectorGraphics.dll there. Existing files are only overwritten when they are in `replace`,
    and nothing outside GAME_ROOT_DIRS is touched.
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
            if game_root not in dest.parents or (dest.exists() and rel.as_posix() not in replace):
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            added.append(rel.as_posix())
    return added


def held_game_files(staged_item):
    """The stash's own copy of what a mod ships for the game folder, next to the mod. It is also the record of them."""
    return staged_item.parent / f".{staged_item.name}.gameroot"


OTHER = ".other"  # in that copy: files the download has for anywhere else. Never installed, only there for an export


def kept_files(staged_item):
    """{path in the download: file} of everything kept next to a mod."""
    held = held_game_files(staged_item)
    other = held / OTHER
    return {
        **{rel: held / rel for rel in _files_in(held)},
        **{p.relative_to(other).as_posix(): p for p in sorted(other.rglob("*")) if p.is_file()},
    }


ADDED_NAME = ".added.json"  # in that copy: the files Stash itself put in the game, so never one the game or the user had


def mod_game_files(staged_item):
    """Relative paths of the files a mod ships for the game folder, [] when none are known."""
    return _files_in(held_game_files(Path(staged_item)))


def _files_in(folder):
    return [p.relative_to(folder).as_posix() for d in GAME_ROOT_DIRS for p in sorted((folder / d).rglob("*")) if p.is_file()]


def _added(held):
    try:
        return set(json.loads((held / ADDED_NAME).read_text(encoding="utf-8"))) & set(_files_in(held))
    except (OSError, ValueError, TypeError):
        return set()


def _set_added(held, files):
    (held / ADDED_NAME).write_text(json.dumps(sorted(files)), encoding="utf-8")


def _other_copies(held):
    return [h for d in (paths.STAGED_CLIENT, paths.STAGED_SERVER) for h in d.glob(".*.gameroot") if h != held]


def _take_out_of_game(held, files):
    """Remove `files` of this copy from the game, unless another mod ships them too or they were changed since."""
    for rel in files:
        others = [h for h in _other_copies(held) if (h / rel).is_file()]
        for h in others:
            _set_added(h, _added(h) | {rel})  # now theirs to clean up
        live = paths.CLIENT_MODS_DIR.parent.parent / rel
        if not others and live.is_file() and file_hash(live) == file_hash(held / rel):
            live.unlink()


def keep_game_files(extract_dir, staged_item, others=()):
    """`others`: paths of files in extract_dir that go nowhere, to keep for an export. Record what a fresh download ships for the game folder. What the release before it added and this one dropped goes."""
    held, extract_dir = held_game_files(staged_item), Path(extract_dir)
    files, added = _files_in(extract_dir), _added(held)
    _take_out_of_game(held, added - set(files))
    remove_path(held)
    for rel in files:
        (held / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(extract_dir / rel, held / rel)
    for rel in others:
        (held / OTHER / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(extract_dir / rel, held / OTHER / rel)
    if files:
        _set_added(held, added & set(files))


def put_game_files(staged_item):
    """Copy a mod's game-folder files into the game and remember which ones weren't there before."""
    held = held_game_files(staged_item)
    if not held.is_dir():
        return
    mine = _added(held)
    shared = {rel for h in _other_copies(held) for rel in _added(h)} & set(_files_in(held))
    _set_added(held, mine | shared | set(install_game_root_files(held, paths.CLIENT_MODS_DIR.parent.parent, replace=mine)))


def create_relative_symlink(src_staged, dst_live):
    """Create dst_live → src_staged as a relative in-tree symlink (abs fallback)."""
    src = Path(src_staged).resolve()
    dst = Path(dst_live)
    dst.parent.mkdir(parents=True, exist_ok=True)
    remove_path(dst)

    try:
        rel_target = os.path.relpath(src, dst.parent)
        os.symlink(rel_target, dst)
    except Exception:
        os.symlink(str(src), str(dst))
    put_game_files(src)


def _purge_single(staged_item, live_link):
    """Remove live link + staged dir + sidecar, shared by both branches."""
    remove_path(live_link)
    if staged_item.exists():
        if staged_item.is_dir():
            shutil.rmtree(staged_item)
        else:
            staged_item.unlink()
    meta_p = staged_item.parent / f".{staged_item.name}.meta.json"
    if meta_p.exists():
        meta_p.unlink()
    held = held_game_files(staged_item)
    _take_out_of_game(held, _added(held))
    remove_path(held)


def purge_mod_files_and_symlinks(mod_data):
    if not mod_data:
        return

    if isinstance(mod_data, dict):
        for item, live_link, _ in mod_data.get("client_items", []):
            _purge_single(item, live_link)
        for item, live_link, _ in mod_data.get("server_items", []):
            _purge_single(item, live_link)
    else:
        mod_name = str(mod_data)
        for base_staged, base_live in [
            (paths.STAGED_CLIENT, paths.CLIENT_MODS_DIR),
            (paths.STAGED_SERVER, paths.SERVER_MODS_DIR),
        ]:
            _purge_single(base_staged / mod_name, base_live / mod_name)


# SPT's own client plugins (4.x, 5.x) in BepInEx/plugins: never adopt or list them (disabling them breaks the game).
SPT_CORE_PLUGINS = {"spt", "sptushonka"}


def _give_back_core_plugins(staged_dir, live_dir):
    """Undo what 1.6.4 and older did on SPT 5: they took 'sptushonka' for a mod and moved it into staged_dir."""
    for name in SPT_CORE_PLUGINS:
        staged, live = staged_dir / name, live_dir / name
        if not staged.is_dir() or (live.exists() and not live.is_symlink()):
            continue
        try:
            live.unlink(missing_ok=True)
            shutil.move(str(staged), str(live))
        except OSError as e:
            print(f"Could not move {staged} back: {e}")
            if staged.is_dir() and not live.exists():
                create_relative_symlink(staged, live)


def adopt_unmanaged_mods(staged_dir, live_dir):
    """Move manually installed mods (real files/dirs in live_dir) into staged_dir and symlink them back.

    Makes hand-installed mods show up in the Installed tab. Returns the number adopted.
    """
    staged_dir, live_dir = Path(staged_dir), Path(live_dir)
    if not live_dir.is_dir():
        return 0
    staged_dir.mkdir(parents=True, exist_ok=True)
    _give_back_core_plugins(staged_dir, live_dir)
    adopted = 0
    for item in live_dir.iterdir():
        if item.is_symlink() or item.name.startswith(".") or item.name.lower() in SPT_CORE_PLUGINS:
            continue
        target = staged_dir / item.name
        if target.exists():
            continue  # name clash: leave the live copy alone rather than overwrite either side
        try:
            shutil.move(str(item), str(target))
            create_relative_symlink(target, item)
            adopted += 1
        except OSError as e:
            print(f"Could not adopt {item}: {e}")
    return adopted
