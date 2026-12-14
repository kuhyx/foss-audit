"""Drop safety: a 0-100 estimate of how safe an installed pacman/AUR package is to remove.

It is a heuristic, not a measured probability. Hard blockers come first and pin it near 0:
another package needs it, it is part of `base` or the boot chain, it runs now, a running
program has its library mapped, or its systemd unit is enabled. Otherwise an explicit leaf
starts at 85 and loses weight for each sign of use: a recent run (zsh history, recently-used
files, its state dirs), a mention in a config or script, being an optional dependency, being
the AUR build toolchain, being kuhy's own package, or a fresh install. `dropReason` lists the
evidence. Other sources get no score (null)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from foss_audit import drop_live, drop_refs, drop_usage
from foss_audit.drop_pacman_db import Package, closure, optional_for, read_local_db
from foss_audit.drop_usage import Use
from foss_audit.model import Item

DAY = 86400.0
SCORED_SOURCES = frozenset({"pacman", "aur"})
BOOT = (
    "base", "grub", "efibootmgr", "mkinitcpio", "mkinitcpio-git", "dracut", "booster", "limine", "refind",
    "amd-ucode", "intel-ucode",
)  # fmt: skip
SUFFIXES = ("-git", "-bin", "-appimage", "-nightly", "-beta", "-stable", "-desktop", "-svn", "-hg")
# Program names that are ordinary words: a config that says "import" does not run ImageMagick.
COMMON_WORDS = frozenset(
    [
        "import",
        "display",
        "convert",
        "file",
        "time",
        "watch",
        "test",
        "find",
        "make",
        "less",
        "more",
        "top",
        "free",
        "kill",
        "sort",
        "join",
        "split",
        "cut",
        "head",
        "tail",
        "link",
        "size",
        "true",
        "false",
        "yes",
        "sleep",
        "wait",
        "read",
        "open",
        "info",
        "help",
        "view",
        "edit",
        "list",
        "show",
        "start",
        "stop",
        "run",
        "build",
        "check",
        "update",
        "install",
        "remove",
        "clean",
        "config",
        "setup",
        "version",
        "debug",
        "trace",
        "print",
        "echo",
        "cat",
        "ls",
        "mount",
        "send",
        "get",
        "set",
        "new",
        "add",
        "diff",
        "patch",
        "play",
        "record",
        "scan",
        "sync",
        "load",
        "save",
        "copy",
        "move",
        "rename",
        "server",
        "client",
        "daemon",
    ]
)
# (most days since the last use, weight)
USE_WEIGHTS = ((7, 0.1), (30, 0.2), (90, 0.4), (180, 0.65))
OLD_USE_WEIGHT = 0.85
PRIOR_EXPLICIT = 0.85
PRIOR_DEPENDENCY = 0.9
UNSEEN_LIBRARY = 0.6
NO_HISTORY = 0.7
MENTIONED = 0.35
OPTIONAL = 0.8
TOOLCHAIN = 0.3
OWN = 0.7
FRESH_DAYS = 14
FRESH = 0.5


@dataclass
class Facts:
    """Everything the score reads, gathered once per scan."""

    packages: dict[str, Package]
    essential: set[str] = field(default_factory=set)
    toolchain: set[str] = field(default_factory=set)
    optional: dict[str, list[str]] = field(default_factory=dict)
    running: set[str] = field(default_factory=set)
    mapped: set[str] = field(default_factory=set)
    enabled: set[str] = field(default_factory=set)
    uses: dict[str, Use] = field(default_factory=dict)
    history_start: float | None = None
    state: dict[str, list[str]] = field(default_factory=dict)
    mentions: dict[str, str] = field(default_factory=dict)
    now: float = 0.0


def gather() -> Facts:
    """Read the local db, history, live system and configs."""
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
        running=drop_live.running_programs(),
        mapped=drop_live.mapped_libraries(),
        enabled=drop_live.enabled_units(),
        uses=uses,
        history_start=start,
        state=state,
        mentions=drop_refs.mentions(drop_refs.sources()),
        now=time.time(),
    )


def _day(when: float) -> str:
    return datetime.fromtimestamp(when).strftime("%Y-%m-%d")


def _programs(pkg: Package) -> list[str]:
    return [b for b in pkg.bins if len(b) >= 3 and b not in COMMON_WORDS]


def _state_names(pkg: Package) -> set[str]:
    names = {pkg.name, *(pkg.name.removesuffix(s) for s in SUFFIXES), *_programs(pkg)}
    for stem in pkg.desktops:
        names |= {stem, stem.rsplit(".", 1)[-1]}
    return {n.lower() for n in names if len(n) >= 3 and n not in COMMON_WORDS}


def last_use(pkg: Package, facts: Facts) -> Use | None:
    """The latest sign the package's programs ran, from history or its state dirs."""
    best: Use | None = None
    for program in pkg.bins:
        use = facts.uses.get(program)
        if use and (best is None or use.when > best.when):
            best = Use(use.when, f"{program}, {use.how}")
    for name in _state_names(pkg):
        for path in facts.state.get(name, []):
            when = drop_usage.newest_mtime(Path(path))
            if when and (best is None or when > best.when):
                best = Use(when, path.replace(str(drop_usage.HOME), "~", 1))
    return best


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


def _use_weight(item: Item, pkg: Package, facts: Facts, why: list[str]) -> float:
    use = last_use(pkg, facts)
    if use is not None:
        days = (facts.now - use.when) / DAY
        why.append(f"last used {_day(use.when)} ({use.how})")
        return next((w for limit, w in USE_WEIGHTS if days <= limit), OLD_USE_WEIGHT)
    if not pkg.bins and not pkg.desktops:
        why.append("library or data: its use is not visible")
        return UNSEEN_LIBRARY
    if facts.history_start is None:
        why.append("no run seen (no zsh history to check)")
        return NO_HISTORY
    since = max(facts.history_start, float(pkg.installed))
    why.append(f"no run seen since {_day(since)}")
    return 1.0


def score(item: Item, pkg: Package, facts: Facts) -> tuple[int, str]:
    """(0-100, evidence) for one pacman/AUR package."""
    pinned = blocker(item, pkg, facts)
    if pinned is not None:
        return pinned
    why: list[str] = []
    weight = (PRIOR_EXPLICIT if item.explicit else PRIOR_DEPENDENCY) * _use_weight(item, pkg, facts, why)
    named = next((n for n in (*_programs(pkg), pkg.name) if n in facts.mentions and len(n) >= 3), None)
    if named is not None and named not in COMMON_WORDS:
        weight *= MENTIONED
        why.append(f"{named} is named in {facts.mentions[named]}")
    if facts.optional.get(pkg.name):
        weight *= OPTIONAL
        why.append(f"optional for {', '.join(facts.optional[pkg.name][:3])}")
    if pkg.name in facts.toolchain:
        weight *= TOOLCHAIN
        why.append("AUR build toolchain (base-devel)")
    if item.own:
        weight *= OWN
        why.append("your own package")
    age = (facts.now - pkg.installed) / DAY if pkg.installed else None
    if age is not None and age < FRESH_DAYS:
        weight *= FRESH
        why.append(f"installed {round(age)} day(s) ago")
    return max(1, min(97, round(weight * 100))), "; ".join(why)


def apply(items: list[Item], facts: Facts | None = None) -> None:
    """Fill `dropSafety` and `dropReason` on every pacman/AUR item the local db knows."""
    targets = [i for i in items if i.source in SCORED_SOURCES]
    if not targets:
        return
    facts = facts or gather()
    for item in targets:
        pkg = facts.packages.get(item.name)
        if pkg is not None:
            item.dropSafety, item.dropReason = score(item, pkg, facts)
