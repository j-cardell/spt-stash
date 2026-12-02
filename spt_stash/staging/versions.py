#!/usr/bin/env python3
"""SPT Stash — work out which version of a mod is installed when the Forge didn't tell us."""

import re
from pathlib import Path

_VER = re.compile(r"^\d+(?:\.\d+){1,3}(?:[-+][0-9A-Za-z.\-]+)?$")
_GUID = re.compile(r"^[A-Za-z][\w\-]*(\.[\w\-]+)+$")


def bepinplugin_version(dll):
    """Version from a plugin DLL's [BepInPlugin(guid, name, version)] attribute, or ''.

    The attribute blob is 01 00 followed by three length-prefixed UTF-8 strings. This is the exact version
    BepInEx prints in its log (checked 27/27 against a real install); the DLL's FileVersion is not reliable,
    many authors leave it at 1.0.0.0 or 0.0.0.0. shortcut: byte scan, not a .NET metadata parser, upgrade if a
    plugin ever stores the strings in a different blob layout.
    """
    try:
        data = Path(dll).read_bytes()
    except OSError:
        return ""
    for m in re.finditer(rb"\x01\x00", data):
        i, parts = m.end(), []
        for _ in range(3):
            if i >= len(data) or not 1 <= data[i] < 0x80 or i + 1 + data[i] > len(data):
                break
            try:
                parts.append(data[i + 1 : i + 1 + data[i]].decode("utf-8"))
            except UnicodeDecodeError:
                break
            i += 1 + data[i]
        if len(parts) == 3 and _GUID.match(parts[0]) and _VER.match(parts[2]):
            return parts[2]
    return ""


def guess_version(name):
    """Version from a name like 'AmandsSense-3.1.0' or 'Pappy-TacticalSelector-1.2.1.zip'; '' if none."""
    m = re.search(r"(?<![\w.])v?(\d+(?:\.\d+)+)", name)
    return m.group(1) if m else ""


def detect_version(mod_dir, name=""):
    """Best available installed version: plugin attribute, then the name. '' means genuinely unknown."""
    mod_dir = Path(mod_dir)
    dlls = sorted(mod_dir.glob("*.dll")) if mod_dir.is_dir() else [mod_dir] if mod_dir.suffix == ".dll" else []
    for dll in dlls:
        v = bepinplugin_version(dll)
        if v:
            return v
    return guess_version(name or mod_dir.name)
