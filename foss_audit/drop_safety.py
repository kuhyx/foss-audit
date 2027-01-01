"""Drop safety: a 0-100 estimate of how safe an installed item is to remove.

It is a heuristic, not a measured probability. For pacman/AUR packages, hard blockers come
first and pin it near 0: another package needs it, it is part of `base` or the boot chain, it
runs now, a running program has its library mapped, or its systemd unit is enabled. Otherwise
an explicit leaf starts at 85 and is weighed by its last use (zsh history, recently-used files,
its state dirs; the longer ago or the longer unseen, the safer) and loses weight for each other
sign of need: a mention in a config or script, being an optional dependency, being part of the
base-devel toolchain or a build dependency of an installed AUR package, a desktop launcher
(menu runs leave no trace), being kuhy's own package, or a fresh install. Every other source is
scored in drop_other. `dropReason` lists the evidence."""

from __future__ import annotations

import time

from foss_audit import (
    drop_build,
    drop_cache_use,
    drop_common,
    drop_live,
    drop_other,
    drop_refs,
    drop_tools,
    drop_usage,
)
from foss_audit.drop_common import Facts, clamp, find_use, mentioned, usable, use_weight
from foss_audit.drop_pacman_db import Package, closure, optional_for, read_local_db
from foss_audit.model import Item

__all__ = ["Facts", "apply", "gather", "score"]

PACMAN_SOURCES = frozenset({"pacman", "aur"})
BOOT = (
    "base", "grub", "efibootmgr", "mkinitcpio", "mkinitcpio-git", "dracut", "booster", "limine", "refind",
    "amd-ucode", "intel-ucode",
)  # fmt: skip
SUFFIXES = ("-git", "-bin", "-appimage", "-nightly", "-beta", "-stable", "-desktop", "-svn", "-hg")
PRIOR_EXPLICIT = 0.85
PRIOR_DEPENDENCY = 0.9
UNSEEN_LIBRARY = 0.6
NO_HISTORY = 0.7
MENTIONED = 0.35
OPTIONAL = 0.8
TOOLCHAIN = 0.3
BUILD_DEP = 0.4
LAUNCHER = 0.9
OWN = 0.7
FRESH_DAYS = 14
FRESH = 0.5
DAY = 86400.0


def gather() -> Facts:
    """Read the local db, history, live system, configs and the other sources' facts."""
    packages = read_local_db()
    kernels = [n for n in packages if n.startswith("linux")]
    uses, start = drop_usage.zsh_history()
    for word, use in drop_usage.recently_used().items():
        if word not in uses or uses[word].when < use.when:
            uses[word] = use
    state = {k: [str(p) for p in v] for k, v in drop_usage.state_dirs().items()}
    return Facts(
        packages=packages,
        essential=closure([*BOOT, *kernels], packages),
        toolchain=closure(["base-devel"], packages),
        optional=optional_for(packages),
        build_for=drop_build.build_deps(packages),
        running=drop_live.running_programs(),
        mapped=drop_live.mapped_libraries(),
        enabled=drop_live.enabled_units(),
        uses=uses,
        history_start=start,
        state=state,
        mentions=drop_refs.mentions(drop_refs.sources()),
        words=drop_common.dictionary(),
        tool_programs=drop_tools.tool_programs(),
        projects=drop_tools.project_activity(),
        conda_needed=drop_tools.conda_dependents(),
        cache_used=drop_cache_use.used_folders(),
        now=time.time(),
    )


def _programs(pkg: Package) -> list[str]:
    return [b for b in pkg.bins if usable(b)]


def _state_names(pkg: Package) -> set[str]:
    names = {pkg.name, *(pkg.name.removesuffix(s) for s in SUFFIXES), *_programs(pkg)}
    for stem in pkg.desktops:
        names |= {stem, stem.rsplit(".", 1)[-1]}
    return {n.lower() for n in names if usable(n)}


def blocker(item: Item, pkg: Package, facts: Facts) -> tuple[int, str] | None:
    """A reason that pins the score near 0, or None."""
    if item.requiredBy:
        shown = ", ".join(item.requiredBy[:3]) + (" …" if len(item.requiredBy) > 3 else "")
        return 3, f"{len(item.requiredBy)} installed package(s) need it: {shown}"
    if pkg.name in facts.essential:
        return 0, "part of the base system or boot chain"
    running = sorted(set(pkg.bins) & facts.running)
    if running:
        return 2, f"running now: {', '.join(running[:3])}"
    if facts.mapped.intersection(pkg.libs):
        return 4, "a running program has its library loaded"
    enabled = sorted(set(pkg.units) & facts.enabled)
    if enabled:
        return 3, f"enabled unit: {', '.join(enabled[:2])}"
    return None


def _use_weight(pkg: Package, facts: Facts, why: list[str]) -> float:
    use = find_use(pkg.bins, _state_names(pkg), facts)
    if use is None and not pkg.bins and not pkg.desktops:
        why.append("library or data: its use is not visible")
        return UNSEEN_LIBRARY
    if use is None and facts.history_start is None:
        why.append("no run seen (no zsh history to check)")
        return NO_HISTORY
    since = max(facts.history_start or 0.0, float(pkg.installed))
    weight = use_weight(use, since, facts, why)
    return NO_HISTORY if weight is None else weight


def score(item: Item, pkg: Package, facts: Facts) -> tuple[int, str]:
    """(0-100, evidence) for one pacman/AUR package."""
    pinned = blocker(item, pkg, facts)
    if pinned is not None:
        return pinned
    why: list[str] = []
    use_found = len(why)
    weight = (PRIOR_EXPLICIT if item.explicit else PRIOR_DEPENDENCY) * _use_weight(pkg, facts, why)
    named = mentioned([*_programs(pkg), pkg.name], facts)
    if named is not None:
        weight *= MENTIONED
        why.append(f"{named[0]} is named in {named[1]}")
    if facts.optional.get(pkg.name):
        weight *= OPTIONAL
        why.append(f"optional for {', '.join(facts.optional[pkg.name][:3])}")
    if pkg.name in facts.toolchain:
        weight *= TOOLCHAIN
        why.append("AUR build toolchain (base-devel)")
    elif facts.build_for.get(pkg.name):
        built = facts.build_for[pkg.name]
        weight *= BUILD_DEP
        why.append(f"build tool: building {', '.join(built[:3])}{' …' if len(built) > 3 else ''} needs it")
    if pkg.desktops and why[use_found].startswith("no run seen"):
        weight *= LAUNCHER
        why.append("has a menu launcher: menu runs leave no trace")
    if item.own:
        weight *= OWN
        why.append("your own package")
    age = (facts.now - pkg.installed) / DAY if pkg.installed else None
    if age is not None and age < FRESH_DAYS:
        weight *= FRESH
        why.append(f"installed {round(age)} day(s) ago")
    return clamp(weight), "; ".join(why)


def apply(items: list[Item], facts: Facts | None = None) -> None:
    """Fill `dropSafety` and `dropReason` on every item (pacman/AUR ones the local db knows)."""
    if not items:
        return
    facts = facts or gather()
    for item in items:
        if item.source in PACMAN_SOURCES:
            pkg = facts.packages.get(item.name)
            if pkg is not None:
                item.dropSafety, item.dropReason = score(item, pkg, facts)
        else:
            item.dropSafety, item.dropReason = drop_other.score(item, facts)
