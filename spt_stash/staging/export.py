"""Write a mod from the stash as a .zip that installs again without the Forge: its files where SPT expects them, plus INFO_NAME."""

import json
import re
import shutil
import time
import zipfile
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from .. import paths
from ..catalog.dependencies import saved_dependencies
from ..catalog.matching import catalog_entry
from ..version import version_key
from .filecheck import stash_by_release
from .links import kept_files
from .metadata import load_mod_meta
from .needs import fetch_needs, save_needs, unknown_needs
from .shipped import is_bookkeeping

INFO_NAME = "spt-stash.json"  # at the top of the zip
FORGE_MOD = "https://sp-mod.com/mod/"


class Canceled(Exception):
    pass


def _side(part):
    return "server" if Path(part).parent == paths.STAGED_SERVER else "client"


def _zip_name(title, version=""):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", f"{title} {version}".strip())
    return re.sub(r"\s+", " ", name).strip(" .")[:150] or "mod"


def _ours(path):
    try:
        with zipfile.ZipFile(path) as z:
            return INFO_NAME in z.namelist()
    except (OSError, zipfile.BadZipFile):
        return False


def _place(part):
    """Where a part goes in the zip. Old versions of this app unpacked some archives into files named 'BepInEx\\plugins\\Mod\\Mod.dll';
    those get the folders they were meant to have."""
    part = Path(part)
    if "\\" in part.name:
        rel = part.name.replace("\\", "/").strip("/")
        if re.search(r"(^|/)(BepInEx/plugins|user/mods)/.", rel, re.I):
            return rel
        return f"BepInEx/plugins/{rel}"
    if _side(part) == "client":
        return f"BepInEx/plugins/{part.name}"
    try:
        return f"{paths.SERVER_MODS_DIR.relative_to(paths.CLIENT_MODS_DIR.parent.parent).as_posix()}/{part.name}"
    except ValueError:
        return f"user/mods/{part.name}"


def _key(part):
    """How a part is called once its zip is installed: 'client/<name>' or 'server/<name>'."""
    m = re.search(r"(BepInEx/plugins|user/mods)/([^/]+)", _place(part), re.I)
    return f"{'server' if m.group(1).lower() == 'user/mods' else 'client'}/{m.group(2)}"


def is_leftover(part):
    """An empty file named like a folder ('BepInEx\\plugins\\'), from the same old bug. There is nothing to export."""
    return Path(part).name.endswith("\\") and Path(part).is_file() and not Path(part).stat().st_size


def _files(parts):
    """{path in the zip: file} of everything the stash has for these parts."""
    out = {}
    for part in map(Path, parts):
        if is_leftover(part):
            continue
        base = _place(part)
        if part.is_file():
            out[base] = part
        for p in sorted(part.rglob("*")) if part.is_dir() else ():
            if p.is_file() and not is_bookkeeping(p.name) and not is_leftover(p):
                rel = p.relative_to(part).as_posix().replace("\\", "/")
                out[f"{base}/{rel}"] = p
        for rel, p in kept_files(part).items():
            out.setdefault(rel, p)
    return out


def mod_info(parts, spt="", dependencies=None):
    """What goes into INFO_NAME. dependencies=None: the Forge couldn't say, so what an earlier export knew is kept."""
    metas = {_key(p): load_mod_meta(Path(p)) or {} for p in parts if not is_leftover(p)}
    first = next((m for m in metas.values() if m.get("link")), {})
    forge = {**(first.get("forge") or {}), **(catalog_entry(first.get("link")) or {})}
    if dependencies is not None:
        forge["dependencies"] = [{"title": d["title"], "link": d["link"]} for d in dependencies]
    for m in metas.values():
        m.pop("forge", None)
    live = {"client": paths.CLIENT_MODS_DIR, "server": paths.SERVER_MODS_DIR}
    enabled = any((live[_side(p)] / Path(p).name).exists() for p in parts)
    return {"format": 1, "spt": spt, "exported": time.strftime("%Y-%m-%d"), "enabled": enabled, "parts": metas, "forge": forge}


def profile_folder(folder, profile):
    """Where the .zip files of a profile go: a folder with its name."""
    return Path(folder) / _zip_name(profile)


def newest_only(archives):
    """Leave out older exports of a mod when a newer one is there too, so dropping a whole folder ends on the newest."""
    best, out = {}, []
    for path in archives:
        try:
            with zipfile.ZipFile(path) as z:
                info = json.loads(z.read(INFO_NAME))
            meta = next(iter(info["parts"].values()))
            key, ver = meta.get("link") or meta["title"], version_key(str(meta.get("version") or ""))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration, zipfile.BadZipFile):
            out.append(path)  # not one of ours, or damaged: installing it will tell
            continue
        if key not in best or ver > best[key][0]:
            if key in best:
                out.remove(best[key][1])
            best[key] = (ver, path)
            out.append(path)
    return out


def export_mod(title, parts, folder, spt="", dependencies=None, stop=lambda: False):
    """Write one mod to folder and return the .zip. An earlier export of the same version is replaced, any other file isn't."""
    info, files = mod_info(parts, spt, dependencies), _files(parts)
    if not files:
        raise OSError("its files are gone from the stash")
    version = next((m["version"] for m in info["parts"].values() if m.get("version")), "")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    name, n = _zip_name(title, version), 1
    dest = folder / f"{name}.zip"
    while dest.exists() and not _ours(dest):
        n += 1
        dest = folder / f"{name} ({n}).zip"
    tmp = folder / f".{dest.name}.part"
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=1, strict_timestamps=False) as z:
            z.writestr(INFO_NAME, json.dumps(info, indent=2, ensure_ascii=False))
            for rel, src in files.items():
                entry = zipfile.ZipInfo.from_file(src, rel, strict_timestamps=False)
                entry.compress_type = zipfile.ZIP_DEFLATED
                with open(src, "rb") as f, z.open(entry, "w") as out:
                    while chunk := f.read(1 << 20):
                        if stop():
                            raise Canceled
                        out.write(chunk)
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dest


def take_info(extract_dir):
    """Read and remove INFO_NAME from an unpacked archive: ({"client/<name>" or "server/<name>": meta}, whether it was on).

    Anyone can write such a file, so only known fields of the expected kind are used, and links only when they are the Forge's."""
    f = Path(extract_dir) / INFO_NAME
    if not f.is_file():
        return {}, True
    try:
        info = json.loads(f.read_text(encoding="utf-8"))
        parts, forge = info["parts"], info.get("forge")
        forge = forge if isinstance(forge, dict) and str(forge.get("link", "")).startswith(FORGE_MOD) else {}
        return {k: {**_clean(m), **({"forge": forge} if forge else {})} for k, m in parts.items() if isinstance(m, dict)}, info.get("enabled") is not False
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}, True
    finally:
        f.unlink(missing_ok=True)


def _clean(meta):
    out = {k: meta[k] for k in ("name", "title", "author", "version", "category", "description", "fika_status", "source") if isinstance(meta.get(k), str)}
    link = meta.get("link")
    out["link"] = link if isinstance(link, str) and link.startswith(FORGE_MOD) else ""
    if meta.get("check_updates") is False:
        out["check_updates"] = False
    if isinstance(meta.get("bundled_in"), dict):
        out["bundled_in"] = {k: v for k, v in _clean(meta["bundled_in"]).items() if k in ("title", "version", "link", "author")}
    return out


class ExportThread(QThread):
    progress = Signal(int, str)  # how many are done, and the one being written
    done = Signal(int, list, int)  # how many were written, [(title, why it failed)], how many without knowing what they need

    def __init__(self, mods, folder, spt, parent=None):
        super().__init__(parent)
        self.mods, self.folder, self.spt = mods, folder, spt  # mods: [(title, [staged part, ...])]

    def _save_needs(self):
        """Ask the Forge, in one go, what these mods need where the stash doesn't know it yet."""
        mine = {Path(p) for _, parts in self.mods for p in parts}
        releases = unknown_needs({k: parts for k, parts in stash_by_release().items() if mine & set(parts)})
        if releases and self.spt:
            try:
                save_needs(releases, fetch_needs(releases, self.spt, self.isInterruptionRequested))
            except Exception:
                pass  # a backup without them beats none

    def run(self):
        written, failed, unsure = 0, [], 0
        self._save_needs()
        for i, (title, parts) in enumerate(self.mods):
            if self.isInterruptionRequested():
                break
            self.progress.emit(i, title)
            try:
                export_mod(title, parts, self.folder, self.spt, stop=self.isInterruptionRequested)
                written += 1
                metas = [load_mod_meta(Path(p)) or {} for p in parts]
                unsure += any(m.get("link") for m in metas) and all(saved_dependencies(m) is None for m in metas)
            except Canceled:
                break
            except Exception as e:
                failed.append((title, str(e)))
                if isinstance(e, OSError) and shutil.disk_usage(Path(self.folder).parent).free < 1 << 20:
                    break  # full: the rest would fail too
        self.done.emit(written, failed, unsure)
