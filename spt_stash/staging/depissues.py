"""Dependency problems found by the audit, and the dependencies the user chose to ignore for good."""

from ..config import load_config, save_config


def dep_key(dep):
    return dep.get("link") or dep["title"]


def ignored_deps():
    return set(load_config().get("ignored_deps", []))


def ignore_dep(dep):
    cfg = load_config()
    keys = list(cfg.get("ignored_deps", []))
    if dep_key(dep) not in keys:
        keys.append(dep_key(dep))
    cfg["ignored_deps"] = keys
    save_config(cfg)


def unignore_dep(dep):
    cfg = load_config()
    cfg["ignored_deps"] = [k for k in cfg.get("ignored_deps", []) if k != dep_key(dep)]
    save_config(cfg)


def active_count(entry):
    return len(entry["missing"]) + len(entry["disabled"])


def issues_by_mod(issues, ignored):
    """{mod name: {"missing", "disabled", "ignored"}}. Ignored dependencies move to "ignored" as {"kind", "dep"} so they
    can be turned back on; a mod keeps an entry while it has anything in any list."""
    out = {}
    for item in issues:
        entry = {"missing": [], "disabled": [], "ignored": []}
        for kind in ("missing", "disabled"):
            for d in item[kind]:
                if dep_key(d) in ignored:
                    entry["ignored"].append({"kind": kind, "dep": d})
                else:
                    entry[kind].append(d)
        if entry["missing"] or entry["disabled"] or entry["ignored"]:
            out[item["mod_name"]] = entry
    return out
