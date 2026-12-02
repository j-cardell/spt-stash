#!/usr/bin/env python3
"""SPT Stash — semver helpers."""

import re

__version__ = "1.3.0"  # keep in sync with pyproject.toml


def parse_version_tuple(ver_str):
    """Parse 'v1.8.0' / '2.2.3-beta' into an int tuple. Unparseable → (0, 0, 0)."""
    if not ver_str:
        return (0, 0, 0)
    clean = re.sub(r"^[vV]", "", str(ver_str).strip())
    parts = re.findall(r"\d+", clean)
    return tuple(int(p) for p in parts[:4]) if parts else (0, 0, 0)


def is_version_newer(latest_ver, current_ver):
    """True iff latest_ver > current_ver (semver tuple compare)."""
    def trim(t):  # 1.8.0.0 and 1.8.0 are the same version
        while len(t) > 1 and t[-1] == 0:
            t = t[:-1]
        return t

    return trim(parse_version_tuple(latest_ver)) > trim(parse_version_tuple(current_ver))
