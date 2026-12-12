"""Preset files: safe names, and reading a shared preset without trusting it."""

import json
import re
from pathlib import Path

MAX_PRESET_BYTES = 2 * 1024 * 1024
MAX_MODS = 5000
_TEXT_KEYS = ("name", "title", "author", "version", "type", "link")


def is_plain_name(name):
    """A single folder or file name: not empty, not '.' or '..', no path separators. A shared preset names mod folders, and
    applying one joins that name onto the mods folder, so '../..' must never get that far."""
    return isinstance(name, str) and name.strip() not in ("", ".", "..") and not re.search(r"[\\/\x00]", name)


class PresetError(ValueError):
    """The file is not a usable preset; the message is meant for the user."""


def preset_filename(name, fallback="Untitled_Preset"):
    """A file name (without .json) for a preset: no path separators, control characters or leading dots."""
    safe = re.sub(r'[\\/*?:"<>|\x00-\x1f]', "", str(name or "")).strip().lstrip(".").strip()
    return safe[:100] or fallback


def clean_preset(data):
    """Validate a parsed preset and return a copy holding only the keys SPT Stash uses. Raises PresetError."""
    if not isinstance(data, dict):
        raise PresetError("The file does not contain an SPT Stash preset.")
    name, mods = data.get("name"), data.get("mods")
    if not isinstance(name, str) or not name.strip():
        raise PresetError("The preset has no name.")
    if not isinstance(mods, list):
        raise PresetError("The preset has no list of mods.")
    if len(mods) > MAX_MODS:
        raise PresetError(f"The preset lists more than {MAX_MODS} mods.")
    out_mods = []
    for m in mods:
        if not isinstance(m, dict) or not isinstance(m.get("name"), str) or not m["name"].strip():
            raise PresetError("A mod in the preset has no name.")
        if not is_plain_name(m["name"]):
            raise PresetError(f"A mod in the preset has a name that is not a plain folder name: {m['name'][:60]!r}.")
        out_mods.append({k: m[k] for k in _TEXT_KEYS if isinstance(m.get(k), str)})
    out = {"name": name.strip()[:200], "mods": out_mods}
    for k in ("description", "spt_version", "created_at"):
        out[k] = data[k][:2000] if isinstance(data.get(k), str) else ""
    return out


def parse_preset_text(text):
    """Preset from JSON text, cleaned. Raises PresetError for anything else (garbage, wrong shape, too big)."""
    if len(text) > MAX_PRESET_BYTES:
        raise PresetError("The file is too large to be a preset.")
    try:
        data = json.loads(text)
    except ValueError:
        raise PresetError("The file is not valid JSON.") from None
    return clean_preset(data)


def read_preset_file(path):
    """Preset from a .json file, or the manifest data block of an exported .html. Raises PresetError."""
    path = Path(path)
    try:
        if path.stat().st_size > MAX_PRESET_BYTES:
            raise PresetError("The file is too large to be a preset.")
        text = path.read_text(encoding="utf-8-sig")  # an editor may have put a BOM in front
    except PresetError:
        raise
    except (OSError, UnicodeDecodeError):
        raise PresetError("The file could not be read as text.") from None
    if path.suffix.lower() == ".html":
        m = re.search(r'<script id="(?:stash-)?manifest-data" type="application/json">\s*(\{.*?\})\s*</script>', text, re.DOTALL)
        if not m:
            raise PresetError("Could not find valid manifest data inside the selected HTML file.")
        text = m.group(1)
    return parse_preset_text(text)


def spt_major(version):
    """4 for 'SPT 4.1.6' / '4.1.6', None when there is no version."""
    m = re.search(r"(\d+)\.\d+", str(version or ""))
    return int(m.group(1)) if m else None
