"""A record of the files a mod release shipped, kept inside the mod's staged folder as .manifest.json.

An update uses it to tell a file the release shipped (replace it, or delete it if the new release dropped it) from a
file the user or the mod made afterwards (keep it). It lives inside the folder, so deleting the mod removes it, and it
travels with the one symlink that enables the mod.
"""

import hashlib
import json
from pathlib import Path

MANIFEST_NAME = ".manifest.json"


def is_bookkeeping(name):
    return name == MANIFEST_NAME or name == ".meta.json" or (name.startswith(".") and name.endswith(".meta.json"))


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_manifest(folder):
    """{relative path: sha256} of every file in the folder except this app's own bookkeeping files."""
    folder = Path(folder)
    out = {}
    for p in sorted(folder.rglob("*")):
        if p.is_file() and not p.is_symlink() and not is_bookkeeping(p.name):
            out[p.relative_to(folder).as_posix()] = file_hash(p)
    return out


def write_manifest(folder, files):
    try:
        with open(Path(folder) / MANIFEST_NAME, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "files": files}, f, indent=1, sort_keys=True)
    except OSError:
        pass  # a missing manifest only means the next update falls back to the cautious rule


def read_manifest(folder):
    """The recorded {path: hash}, or None when there is no usable record (a mod installed before manifests existed)."""
    try:
        with open(Path(folder) / MANIFEST_NAME, encoding="utf-8") as f:
            data = json.load(f)
        files = data.get("files")
        return files if isinstance(files, dict) else None
    except (OSError, ValueError):
        return None
