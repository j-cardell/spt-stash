#!/usr/bin/env python3
"""SPT Stash — load/save JSON config and the canonical AppConfig bundle."""

import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from . import paths
from .paths import CONFIG_FILE, find_spt_root

# What differs per install lives in a profile; everything else in config.json stays global.
PROFILE_KEYS = ("spt_path", "staged_dir", "server_script", "launcher_script", "wine_prefix", "ignored_deps", "browse_spt", "ignored_spt")
_META_KEYS = ("profiles", "active_profile")
DEFAULT_PROFILE = "Default"
MAX_NAME_LEN = 40
BACKUP_SUFFIX = ".pre-profiles"


class ProfileError(ValueError):
    """A profile operation that was refused; the message is meant for the user."""


# ── reading ──────────────────────────────────────────────────────────────────
def _read_raw():
    """Parsed config.json as a dict, or None if it is missing, unreadable or not an object. Never raises."""
    try:
        with open(CONFIG_FILE) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _is_structured(raw):
    p = raw.get("profiles")
    return isinstance(p, dict) and bool(p) and all(isinstance(v, dict) for v in p.values())


def _state(raw="read"):
    """{"profiles": {name: dict}, "active": name, "globals": dict} from config.json (flat or profiled), in memory only.

    A flat config (before profiles) reads as one profile, "Default", that keeps using the old presets folder."""
    raw = (_read_raw() if raw == "read" else raw) or {}
    globals_ = {k: v for k, v in raw.items() if k not in PROFILE_KEYS and k not in _META_KEYS}
    if _is_structured(raw):
        profiles = {str(k): dict(v) for k, v in raw["profiles"].items()}
        active = raw.get("active_profile")
        if active not in profiles:
            active = next(iter(profiles))
    else:
        profiles = {DEFAULT_PROFILE: {**{k: raw[k] for k in PROFILE_KEYS if k in raw}, "presets_slug": ""}}
        active = DEFAULT_PROFILE
    return {"profiles": profiles, "active": active, "globals": globals_}


def _default_paths(root):
    root = Path(root)
    return {
        "spt_path": str(root),
        "staged_dir": str(root / ".staged"),
        "server_script": str(root / "server.sh"),
        "launcher_script": str(root / "launcher.sh"),
    }


def _flatten(state, name=None):
    name = name or state["active"]
    prof = state["profiles"][name]
    root = Path(prof["spt_path"]).expanduser().resolve() if prof.get("spt_path") else find_spt_root()
    flat = _default_paths(root)
    flat.update(state["globals"])
    flat.update({k: prof[k] for k in PROFILE_KEYS if k in prof})
    flat["active_profile"] = name
    return flat


def load_config():
    """The settings of the active profile over the global ones, over sane defaults, as one flat dict. Never raises."""
    try:
        return _flatten(_state())
    except Exception:
        return {**_default_paths(find_spt_root()), "active_profile": DEFAULT_PROFILE}


# ── writing ──────────────────────────────────────────────────────────────────
def _write(state):
    """Persist the whole state. The first time a pre-profiles file is rewritten it is copied to config.json.pre-profiles
    (never overwriting an earlier copy). Errors are printed, never raised; returns whether it was written."""
    try:
        raw = _read_raw()
        if CONFIG_FILE.exists() and not (raw is not None and _is_structured(raw)):
            backup = CONFIG_FILE.with_name(CONFIG_FILE.name + BACKUP_SUFFIX)
            if not backup.exists():
                shutil.copy2(CONFIG_FILE, backup)  # if this fails nothing is rewritten
        out = {**state["globals"], "active_profile": state["active"], "profiles": state["profiles"]}
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_FILE.with_name(f"{CONFIG_FILE.name}.{os.getpid()}.tmp")
        with open(tmp, "w") as f:
            json.dump(out, f, indent=2)
        os.replace(tmp, CONFIG_FILE)
        return True
    except Exception as e:
        print(f"Error saving config: {e}")
        return False


def save_config(cfg_dict):
    """Persist a flat dict from load_config(): its profile keys go to its profile, the rest to the global settings."""
    state = _state()
    name = cfg_dict.get("active_profile")
    if name not in state["profiles"]:
        name = state["active"]
    prof = state["profiles"][name]
    for k in PROFILE_KEYS:
        if k in cfg_dict:
            prof[k] = cfg_dict[k]
        else:
            prof.pop(k, None)
    state["globals"] = {k: v for k, v in cfg_dict.items() if k not in PROFILE_KEYS and k not in _META_KEYS}
    return _write(state)


# ── profiles ─────────────────────────────────────────────────────────────────
def profile_names():
    return list(_state()["profiles"])


def active_profile_name():
    return _state()["active"]


def profile_settings(name):
    """The flat settings of one profile (globals included), or None if there is no such profile."""
    state = _state()
    return _flatten(state, name) if name in state["profiles"] else None


def _checked_name(name, state, ignore=None):
    name = (name or "").strip()
    if not name:
        raise ProfileError("A profile needs a name.")
    if len(name) > MAX_NAME_LEN:
        raise ProfileError(f"A profile name can be at most {MAX_NAME_LEN} characters.")
    if any(ord(c) < 32 for c in name):
        raise ProfileError("A profile name cannot contain control characters.")
    if any(n.casefold() == name.casefold() for n in state["profiles"] if n != ignore):
        raise ProfileError(f"There is already a profile named '{name}' (names are not case sensitive).")
    return name


def _same_folder(a, b):
    return Path(str(a)).expanduser().resolve() == Path(str(b)).expanduser().resolve()


def profile_using_spt(spt_path, exclude=None):
    """Name of the profile (other than `exclude`) that already points at this SPT folder, else None."""
    state = _state()
    for n, p in state["profiles"].items():
        if n != exclude and p.get("spt_path") and spt_path and _same_folder(p["spt_path"], spt_path):
            return n
    return None


def profile_using_staged_dir(staged_dir, exclude=None):
    """Name of the profile (other than `exclude`) that already keeps its staged mods in this folder, else None."""
    for n, p in _state()["profiles"].items():
        if n != exclude and p.get("staged_dir") and staged_dir and _same_folder(p["staged_dir"], staged_dir):
            return n
    return None


def _slug_for(name, state):
    """A folder name for this profile's presets: letters/digits/_/- only (no path separators or dots), unique among
    profiles and not already present on disk (so a deleted profile's kept presets are never inherited by a new one)."""
    base = re.sub(r"[^\w\-]+", "_", name.strip().casefold()).strip("_-")[:40] or "profile"
    taken = {p.get("presets_slug") for p in state["profiles"].values()}
    slug, i = base, 2
    while slug in taken or (paths.PRESETS_DIR / "profiles" / slug).exists():
        slug, i = f"{base}-{i}", i + 1
    return slug


def add_profile(name, spt_path):
    """Create a profile for an SPT folder, with its staging folder and scripts filled in the way first run does."""
    state = _state()
    name = _checked_name(name, state)
    if not spt_path or not Path(str(spt_path)).expanduser().is_dir():
        raise ProfileError("Choose the folder SPT is installed in.")
    root = Path(str(spt_path)).expanduser().resolve()
    other = profile_using_spt(root)
    if other:
        raise ProfileError(f"That SPT folder is already used by the profile '{other}'. Two profiles cannot share one install.")
    state["profiles"][name] = {**_default_paths(root), "presets_slug": _slug_for(name, state)}
    if not _write(state):
        raise ProfileError("The profile could not be saved (see the console for why).")
    return name


def rename_profile(old, new):
    state = _state()
    if old not in state["profiles"]:
        raise ProfileError(f"There is no profile named '{old}'.")
    new = _checked_name(new, state, ignore=old)
    state["profiles"] = {(new if n == old else n): p for n, p in state["profiles"].items()}  # keeps the order and presets_slug
    if state["active"] == old:
        state["active"] = new
    if not _write(state):
        raise ProfileError("The profile could not be saved (see the console for why).")
    return new


def delete_profile(name, delete_presets=False):
    """Remove the profile's entry. Mods, staging folders and the SPT install are never touched; its preset files only if asked."""
    state = _state()
    if name not in state["profiles"]:
        raise ProfileError(f"There is no profile named '{name}'.")
    if name == state["active"]:
        raise ProfileError("The profile in use cannot be deleted. Switch to another one first.")
    if len(state["profiles"]) <= 1:
        raise ProfileError("The last profile cannot be deleted.")
    folder = _presets_dir_of(state, name)
    legacy = folder == paths.PRESETS_DIR
    del state["profiles"][name]
    if not _write(state):
        raise ProfileError("The profile could not be saved (see the console for why).")
    if delete_presets:
        for f in folder.glob("*.json"):
            try:
                f.unlink()
            except OSError:
                pass
        if not legacy:
            try:
                folder.rmdir()  # only if empty
            except OSError:
                pass


def set_active_profile(name):
    state = _state()
    if name not in state["profiles"]:
        raise ProfileError(f"There is no profile named '{name}'.")
    state["active"] = name
    if not _write(state):
        raise ProfileError("The profile could not be saved (see the console for why).")


def _presets_dir_of(state, name):
    prof = state["profiles"][name]
    slug = prof["presets_slug"] if "presets_slug" in prof else _slug_for(name, {"profiles": {}})
    if not isinstance(slug, str) or not re.fullmatch(r"[\w\-]*", slug):  # a hand-edited '../x' must stay under presets/profiles/
        slug = _slug_for(name, {"profiles": {}})
    return paths.PRESETS_DIR if slug == "" else paths.PRESETS_DIR / "profiles" / slug


def presets_dir(name=None):
    """Where a profile's presets live: the old presets folder for the profile that came from a flat config, else
    presets/profiles/<slug>/. Read at call time, so it always follows the active profile."""
    state = _state()
    return _presets_dir_of(state, name if name in state["profiles"] else state["active"])


@dataclass
class AppConfig:
    """Resolved, canonical app paths — computed once in main(), never re-read."""

    spt_root: Path
    staged_dir: Path
    staged_client: Path
    staged_server: Path
    server_script: Path
    launcher_script: Path

    @property
    def client_mods_dir(self) -> Path:
        return self.spt_root / "BepInEx" / "plugins"

    @property
    def server_mods_dir(self) -> Path:
        return self.spt_root / "SPT_Runtime" / "user" / "mods"

    @classmethod
    def from_disk(cls) -> "AppConfig":
        cfg = load_config()
        spt_root = Path(cfg["spt_path"]).resolve()
        staged_dir = Path(cfg.get("staged_dir", spt_root / ".staged")).resolve()
        return cls(
            spt_root=spt_root,
            staged_dir=staged_dir,
            staged_client=staged_dir / "client",
            staged_server=staged_dir / "server",
            server_script=Path(cfg.get("server_script", spt_root / "server.sh")),
            launcher_script=Path(cfg.get("launcher_script", spt_root / "launcher.sh")),
        )
