#!/usr/bin/env python3
"""SPT Stash — what Server Value Modifier (SVM) and its configurator, Greed.exe, need in order to run."""

import filecmp
import json
import re
import shlex
import shutil
from pathlib import Path

from ..paths import server_mods_dir

DOTNET_FAILED = 3  # exit code of launch_command's script when the .NET install failed


def find_svm(spt_root):
    """The SVM folder in user/mods, or None if it isn't installed or is switched off."""
    try:
        return next((d for d in server_mods_dir(spt_root).iterdir() if (d / "ServerValueModifier.dll").exists()), None)
    except OSError:
        return None


def needs_preset(svm_dir):
    """True if no preset is applied, or the applied one is gone. On SPT 5 the server doesn't start then."""
    try:
        name = json.loads((svm_dir / "Loader" / "loader.json").read_text(encoding="utf-8-sig")).get("CurrentlySelectedPreset")
    except (OSError, ValueError, AttributeError):
        name = None
    return not name or name == "null" or not (svm_dir / "Presets" / f"{name}.json").is_file()


def refresh_greed(spt_root, svm_dir):
    """Greed.exe only works from the SPT folder: copy it there, again after an SVM update. Returns its path, or None."""
    target = Path(spt_root) / "Greed.exe"
    source = svm_dir / "Greed.exe" if svm_dir else None
    if source and source.exists() and not (target.exists() and filecmp.cmp(source, target, shallow=False)):
        shutil.copy2(source, target)
    return target if target.exists() else None


def missing_dotnet(greed, prefix):
    """The .NET Desktop Runtime version (such as 10) Greed.exe needs and the prefix lacks, or None."""
    m = re.search(rb'"Microsoft\.WindowsDesktop\.App",\s*"version":\s*"(\d+)\.', Path(greed).read_bytes())
    if not m:
        return None
    major = m.group(1).decode()
    installed = Path(prefix) / "drive_c" / "Program Files" / "dotnet" / "shared" / "Microsoft.WindowsDesktop.App"
    return None if any(installed.glob(f"{major}.*")) else int(major)


def launch_command(greed, prefix, runner, winetricks, dotnet=None):
    """One command that prepares the prefix and becomes Greed.exe. runner and winetricks are lists of arguments."""
    steps = []
    if dotnet:
        steps.append(f"{shlex.join([*winetricks, '-q', f'dotnetdesktop{dotnet}'])} || exit {DOTNET_FAILED}")
    try:
        prepared = "AppDefaults\\\\Greed.exe]" in (Path(prefix) / "user.reg").read_text(encoding="utf-8", errors="replace")
    except OSError:
        prepared = False
    if not prepared:
        # Greed crashes on Proton 10 when Windows reports itself as 10 or newer. This changes it for Greed.exe only.
        key = r"HKCU\Software\Wine\AppDefaults\Greed.exe"
        steps.append(shlex.join([*runner, "reg", "add", key, "/v", "Version", "/d", "win81", "/f"]))
    steps.append("exec " + shlex.join([*runner, str(greed)]))
    return ["sh", "-c", "\n".join(steps)]
