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


def issues_by_mod(issues, ignored):
    """{mod name: {"missing": [...], "disabled": [...]}} without ignored dependencies; mods left with none are dropped."""
    out = {}
    for item in issues:
        missing = [d for d in item["missing"] if dep_key(d) not in ignored]
        disabled = [d for d in item["disabled"] if dep_key(d) not in ignored]
        if missing or disabled:
            out[item["mod_name"]] = {"missing": missing, "disabled": disabled}
    return out
