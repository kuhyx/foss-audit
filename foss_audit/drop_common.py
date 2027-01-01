"""What both drop-safety scorers share: the gathered facts, the weight curves, the last-use lookup.

The curves are piecewise linear, not steps, so two packages last used 200 and 600 days ago,
or unseen for 3 months and for 2 years, get different scores instead of one tie."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from foss_audit import drop_usage
from foss_audit.drop_pacman_db import Package
from foss_audit.drop_usage import Use

DAY = 86400.0
# (days since the last run, weight): a run this week keeps almost all of the risk.
USE_CURVE = ((0, 0.05), (7, 0.1), (30, 0.2), (90, 0.4), (180, 0.65), (365, 0.8), (730, 0.9))
# (days with no run seen, weight): the longer the silence, the safer.
UNSEEN_CURVE = ((0, 0.8), (90, 0.9), (180, 0.95), (365, 1.0), (730, 1.1))
# Program names that are ordinary words: a config that says "import" does not run ImageMagick.
COMMON_WORDS = frozenset({
    "import", "display", "convert", "file", "time", "watch", "test", "find", "make", "less", "more", "top",
    "free", "kill", "sort", "join", "split", "cut", "head", "tail", "link", "size", "true", "false", "yes",
    "sleep", "wait", "read", "open", "info", "help", "view", "edit", "list", "show", "start", "stop", "run",
    "build", "check", "update", "install", "remove", "clean", "config", "setup", "version", "debug",
    "trace", "print", "echo", "cat", "ls", "mount", "send", "get", "set", "new", "add", "diff", "patch",
    "play", "record", "scan", "sync", "load", "save", "copy", "move", "rename", "server", "client", "daemon"
})  # fmt: skip


@dataclass
class Facts:
    """Everything the score reads, gathered once per scan."""

    packages: dict[str, Package]
    essential: set[str] = field(default_factory=set)
    toolchain: set[str] = field(default_factory=set)
    optional: dict[str, list[str]] = field(default_factory=dict)
    build_for: dict[str, list[str]] = field(default_factory=dict)
    running: set[str] = field(default_factory=set)
    mapped: set[str] = field(default_factory=set)
    enabled: set[str] = field(default_factory=set)
    uses: dict[str, Use] = field(default_factory=dict)
    history_start: float | None = None
    state: dict[str, list[str]] = field(default_factory=dict)
    mentions: dict[str, list[str]] = field(default_factory=dict)
    words: frozenset[str] = frozenset()
    tool_programs: dict[str, list[str]] = field(default_factory=dict)
    projects: dict[str, float] = field(default_factory=dict)
    conda_needed: dict[str, list[str]] = field(default_factory=dict)
    cache_used: dict[str, set[str]] = field(default_factory=dict)
    now: float = 0.0


def curve(points: tuple[tuple[int, float], ...], days: float) -> float:
    """Linear interpolation over (day, weight) points, flat past both ends."""
    if days <= points[0][0]:
        return points[0][1]
    for (d0, w0), (d1, w1) in zip(points, points[1:], strict=False):
        if days <= d1:
            return w0 + (w1 - w0) * (days - d0) / (d1 - d0)
    return points[-1][1]


def day(when: float) -> str:
    return datetime.fromtimestamp(when).strftime("%Y-%m-%d")


def usable(name: str) -> bool:
    """A program or state name long and specific enough to match on."""
    return len(name) >= 3 and name not in COMMON_WORDS


def find_use(programs: list[str], state_names: set[str], facts: Facts) -> Use | None:
    """The latest sign of use: a program in zsh history / recently-used, or a write to a state dir."""
    best: Use | None = None
    for program in programs:
        use = facts.uses.get(program)
        if use and (best is None or use.when > best.when):
            best = Use(use.when, f"{program}, {use.how}")
    for name in state_names:
        for path in facts.state.get(name, []):
            when = drop_usage.newest_mtime(Path(path))
            if when and (best is None or when > best.when):
                best = Use(when, path.replace(str(drop_usage.HOME), "~", 1))
    return best


def mentioned(names: list[str], facts: Facts) -> tuple[str, str] | None:
    """(name, file) of the first usable name a config or script mentions.

    A file under a path that holds the name is the program's own state, not a reference. A
    dictionary word ("counts", "mold") in ~/.config is prose more often than a command."""
    for name in names:
        if not usable(name):
            continue
        for path in facts.mentions.get(name, []):
            if name.lower() in path.lower():
                continue
            if name.lower() in facts.words and path.startswith("~/.config/"):
                continue
            return name, path
    return None


def dictionary(path: Path = Path("/usr/share/dict/words")) -> frozenset[str]:
    """Lower-case English words, empty when no word list is installed."""
    try:
        return frozenset(w.strip().lower() for w in path.read_text(errors="replace").splitlines())
    except OSError:
        return frozenset()


def use_weight(use: Use | None, unseen_since: float | None, facts: Facts, why: list[str]) -> float | None:
    """Weight from the last use, or from how long no run was seen; None when neither is known."""
    if use is not None:
        why.append(f"last used {day(use.when)} ({use.how})")
        return curve(USE_CURVE, (facts.now - use.when) / DAY)
    if unseen_since is None:
        return None
    why.append(f"no run seen since {day(unseen_since)}")
    return curve(UNSEEN_CURVE, (facts.now - unseen_since) / DAY)


def clamp(weight: float) -> int:
    return max(1, min(97, round(weight * 100)))
