"""Which files of a mod's download the stash doesn't have, from the Forge's list of them."""

import re
from pathlib import Path

from .. import paths
from ..catalog.forgecompat import mod_id_from_link
from .links import kept_files
from .metadata import load_mod_meta
from .shipped import is_bookkeeping


def stash_by_release():
    """{(mod id, version): [staged part, ...]} of what came from the Forge. A part of a bundle counts for the bundle."""
    out = {}
    for folder in (paths.STAGED_CLIENT, paths.STAGED_SERVER):
        for part in sorted(folder.iterdir()) if folder.is_dir() else ():
            meta = {} if part.name.startswith(".") else load_mod_meta(part) or {}
            came_as = meta.get("bundled_in") or meta
            mod_id, ver = mod_id_from_link(came_as.get("link")), str(came_as.get("version") or "")
            if mod_id is not None and ver:
                out.setdefault((mod_id, ver), []).append(part)
    return out


def missing_files(listed, parts):
    """Those of the `listed` paths of a download that `parts` don't have. Read-me files next to the mod folders don't count."""
    have, kept = set(), set()
    for part in map(Path, parts):
        have.add(part.name.lower())
        have |= {f"{part.name}/{p.relative_to(part).as_posix()}".lower() for p in part.rglob("*") if p.is_file() and not is_bookkeeping(p.name)}
        kept |= {rel.lower() for rel in kept_files(part)}
    out = []
    for path in listed:
        rel = str(path).replace("\\", "/").removeprefix("./").strip("/")
        in_mod = re.search(r"(?:^|/)(?:bepinex/plugins|user/mods)/(.+)$", rel, re.I)
        name = (in_mod.group(1) if in_mod else rel).lower()
        if str(path).endswith("/") or name in have or rel.lower() in kept:
            continue
        if "/" not in rel and (re.search(r"\.(md|txt|pdf|url|html|png|jpe?g)$", rel, re.I) or "." not in rel):
            continue
        if rel.lower() == "greed.exe" and any((Path(p) / "Greed.exe").exists() for p in parts):
            continue
        out.append(rel)
    return out
