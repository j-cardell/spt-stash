#!/usr/bin/env python3
"""SPT Stash — semver helpers."""

import re

__version__ = "1.7.2"  # keep in sync with pyproject.toml


def parse_version_tuple(ver_str):
    """Parse 'v1.8.0' / '2.2.3-beta' into an int tuple. Unparseable → (0, 0, 0)."""
    if not ver_str:
        return (0, 0, 0)
    clean = re.sub(r"^[vV]", "", str(ver_str).strip())
    parts = re.findall(r"\d+", clean)
    return tuple(int(p[:18]) for p in parts[:4]) if parts else (0, 0, 0)  # [:18]: int() refuses 4300+ digits


_SEMVER = re.compile(r"[vV]?([0-9]+(?:\.[0-9]+)*)(?:(-)([0-9A-Za-z.\-]*))?(?:\+[0-9A-Za-z.\-+]*)?$")


def version_key(ver_str):
    """Sort key for a release version: (numbers without trailing zeros, is final, pre-release identifiers).

    '1.8.0.0' equals '1.8.0'. A '-suffix' ('2.0.0-rc.1', '1.36.0-beta') makes a pre-release, older than the same
    version without it; '+build' metadata ('0.13.1+pre1') is ignored. Anything that is not 'numbers[-pre][+build]'
    is read as before (every number in it, see parse_version_tuple) and counts as final."""
    m = _SEMVER.match(str(ver_str or "").strip())
    if m:
        nums = tuple(int(n[:18]) for n in m.group(1).split("."))[:4]  # [:18]: int() refuses 4300+ digits
        pre = (
            tuple((0, int(i[:18]), "") if i.isdigit() else (1, 0, i) for i in re.split(r"[.\-]", m.group(3)) if i)
            if m.group(2)
            else None
        )
    else:
        nums, pre = parse_version_tuple(ver_str), None
    while len(nums) > 1 and nums[-1] == 0:  # 1.8.0.0 and 1.8.0 are the same version
        nums = nums[:-1]
    return nums, pre is None, pre or ()


def is_version_newer(latest_ver, current_ver):
    """True iff latest_ver > current_ver (see version_key)."""
    return version_key(latest_ver) > version_key(current_ver)


def _listed(text):
    """[(version, upper_only)] for every 'major.minor.patch' in a Forge badge or the server files ('SPT 4.1.6',
    '4.0.0 - 4.1.6'); `upper_only` marks a '<' or '<=' bound, which caps the range but is not its lower end.

    A missing part counts as 0 ('SPT 5' is (5, 0, 0)); 'x' or '*' parts stand for "any" and count as very high
    ('4.1.x' is (4, 1, 999999)), so a wildcard badge covers every patch. '<=' keeps the version; '<' is an exclusive
    upper bound, so it becomes the highest version just below it ('<5.0.0' is (4, 999999, 999999)). A number longer
    than 9 digits is not a version and is ignored.
    """
    found = []
    for m in re.finditer(r"(<=?)?\s*(?<![\d.])(\d+)(?:\.(\d+|[xX*]))?(?:\.(\d+|[xX*]))?(?![\d.]*\d)", str(text or "")):
        op, parts = m.group(1), m.groups()[1:]
        if any(p and len(p) > 9 for p in parts):
            continue
        v = tuple(int(p) if p and p.isdigit() else (999999 if p else 0) for p in parts)
        if op == "<":
            if v[2] > 0:
                v = (v[0], v[1], v[2] - 1)
            elif v[1] > 0:
                v = (v[0], v[1] - 1, 999999)
            elif v[0] > 0:
                v = (v[0] - 1, 999999, 999999)
        found.append((v, bool(op)))
    return found


def spt_versions_in(text):
    """Every 'major.minor.patch' version in a Forge badge or the server files, as int tuples (see `_listed`)."""
    return [v for v, _ in _listed(text)]


def spt_compatible(installed, target):
    """Can a release listed for `target` ('SPT 4.1.6') be used on the installed SPT? True when we can't tell.

    The Forge badge is the HIGHEST SPT version the release is listed as compatible with (a range shows its top end;
    the lower versions are not on the badge). So a badge below the installed version is a sure "no" (nothing newer is
    supported), and so is a badge whose lowest major is above the installed one. A badge at or above the installed
    version is a "maybe" and is allowed; the exact check on the Forge narrows it later. Unknown or unreadable on
    either side is "compatible": only block what we are sure about.
    """
    have, want = spt_versions_in(installed), _listed(target)
    if not have or not want:
        return True
    lows = [v for v, upper_only in want if not upper_only]  # '<=5.0.0' only caps the range, it is not a lower end
    return (not lows or min(lows)[0] <= have[0][0]) and have[0] <= max(v for v, _ in want)


_ANY = 999999
_RANGE_PART = re.compile(r"(>=|<=|>|<|~|\^|=)?\s*[vV]?(\d{1,9}|[xX*])(?:\.(\d{1,9}|[xX*]))?(?:\.(\d{1,9}|[xX*]))?\.?(?:[-+][\w.+-]*)?")


def _bounds(op, parts):
    """[low, high) of one piece of a range, the way Composer reads it: '4.1' is 4.1.0, '~4.1' is >=4.1 <5, '~4.1.3' is
    >=4.1.3 <4.2, '4.1.x' is any 4.1."""
    wild = next((i for i, p in enumerate(parts) if p and not p.isdigit()), None)
    nums = [int(p) for p in parts[:wild] if p]
    low = tuple((nums + [0, 0, 0])[:3])

    def after(i):  # the first version past everything that shares the first i + 1 numbers
        return (_ANY,) * 3 if i < 0 else (*low[:i], low[i] + 1, *(0,) * (2 - i))

    if op == "~":
        return low, after(min(max(len(nums) - 2, 0), 1) if nums else -1)
    if op == "^":
        return low, after(0 if nums else -1)
    end = after(len(nums) - 1) if wild is not None else after(2)
    zero, top = (0, 0, 0), (_ANY,) * 3
    return {">=": (low, top), ">": (end, top), "<": (zero, low), "<=": (zero, end)}.get(op, (low, end))


def spt_versions_matching(constraint, known):
    """Which of the `known` SPT versions a Forge range covers ('~5.0.0 || ~4.1.6', '>=4.0 <4.1.0', '5.0.0 - 5.0.1')."""
    found = set()
    for part in str(constraint or "").split("||"):
        hyphen = re.fullmatch(r"\s*([\w.*]+)\s+-\s+([\w.*]+)\s*", part)
        if hyphen:
            end = hyphen.group(2)
            part = f">={hyphen.group(1)} <={end + '.x' if end.count('.') < 2 else end}"
        spans = [_bounds(m.group(1), m.groups()[1:]) for m in _RANGE_PART.finditer(part)]
        hits = [{v for v in known if low <= parse_version_tuple(v) < high} for low, high in spans]
        if hits:
            found |= set.intersection(*hits) or (set() if re.search(r"[<>]", part) else set.union(*hits))  # '4.1.5, 4.1.6' is a list
    return sorted(found, key=version_key)


def same_spt_line(versions, spt):
    """Those of `versions` in the same line as `spt` ('5.0.1' -> every 5.0.x), in the order given."""
    line = parse_version_tuple(spt)[:2]
    return [v for v in versions or () if parse_version_tuple(v)[:2] == line]


def newer_spt_patch(installed, known):
    """The newest of the `known` SPT versions that updates the installed one in place, or None.

    Only within the same line (4.1.6 -> 4.1.7): 4.1 -> 5.0 is another game build, so another install with other mods."""
    have = spt_versions_in(installed)
    fits = [v for v in known if have and parse_version_tuple(v)[:2] == have[0][:2] and parse_version_tuple(v) > have[0]]
    return max(fits, key=parse_version_tuple, default=None)


def spt_badge(versions):
    """What the lists show for a release: its highest SPT version of each major ('SPT 4.1.7', 'SPT 4.1.7 / 5.0.1')."""
    top = {v.split(".")[0]: v for v in versions}  # sorted, so the last one of a major wins
    return "SPT " + " / ".join(top.values()) if top else ""
