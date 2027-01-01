"""Drop safety of every non-pacman item: caches, project dependencies, tools, apps, data.

What "remove" means differs by source, so does the score:
- a cache entry whose remove command only deletes files breaks nothing; a project that names
  it fetches it again on its next install (high, a bit lower when a project names it);
- a remove command that edits a ~/src manifest drops a real dependency: the score follows how
  long that project has been dormant (low for a project touched this month);
- conda packages another package of the same env depends on are pinned near 0;
- tools and apps (pipx, uv, cargo, pip --user, npm -g, ~/.local/bin, /opt, AppImage, flatpak,
  user apps, unowned files) are weighed like pacman leaves: last run in zsh history or a write
  to their state dir, mentions in configs and scripts, running now, own code, a ~/src project
  that needs them;
- data (Hugging Face models, docker images, toolchain versions) has no visible use: a flat,
  lower-confidence prior unless a config names it.
"""

from __future__ import annotations

import re

from foss_audit.drop_cache_use import users
from foss_audit.drop_common import DAY, Facts, clamp, curve, day, find_use, mentioned, usable, use_weight
from foss_audit.drop_tools import normalise
from foss_audit.model import Item

CACHES = frozenset({
    "maven-cache", "pub-cache", "npm-cache", "cargo-cache", "pip-cache", "nuget-cache", "browser-cache",
    "bun-cache", "yarn-cache", "pre-commit-cache", "aur-build", "repo-blob",
})  # fmt: skip
DATA = frozenset({"hf-models", "docker", "toolchain", "steam", "wine", "app-home", "conda"})
CONDA_CORE = frozenset({"conda", "python", "mamba", "libmamba", "libmambapy", "pip", "conda-libmamba-solver"})
CACHE_FREE = 95
CACHE_REFETCHED = 80
CACHE_IN_USE = 50
# (days since the project last changed, score): dropping a live project's dependency breaks it.
PROJECT_CURVE = ((0, 5), (30, 12), (90, 22), (180, 35), (365, 50), (730, 60))
PRIOR = 0.85
DATA_PRIOR = 0.75
UNSEEN_DATA = 0.85
MENTIONED = 0.35
OWN = 0.7
DANGLING = 97
DEPENDENCY_LIMIT = 3
# "~/src/app via a → b"; not "stale: no ~/src project reaches it".
VIA_PROJECT = re.compile(r"~/src/[\w.-]+")


def _projects(item: Item) -> list[str]:
    """The ~/src projects that need `item`: by name, or (maven) through another dependency."""
    named = [p for p in item.requiredBy if p.startswith("~/")]
    return named or sorted(set(VIA_PROJECT.findall(item.removeVia or "")))


def _edits_project(item: Item) -> bool:
    command = item.removeCommand or ""
    return "cd ~/src" in command or command.startswith(("sed -i", "uv pip uninstall", "(cd ", "${EDITOR"))


def _project_score(item: Item, facts: Facts) -> tuple[int, str]:
    """Dropping a dependency a project declares: as safe as the project is dormant."""
    projects = _projects(item)
    if not projects:
        return CACHE_REFETCHED, "removal edits a project manifest no scan names"
    latest = max((facts.projects.get(p, 0.0) for p in projects), default=0.0)
    names = ", ".join(projects[:3]) + (" …" if len(projects) > 3 else "")
    if not latest:
        return round(curve(PROJECT_CURVE, 0)), f"{names} needs it"
    idle = (facts.now - latest) / DAY
    return round(curve(PROJECT_CURVE, idle)), f"{names} needs it; last change {day(latest)}"


def _cache_score(item: Item, facts: Facts) -> tuple[int, str]:
    if item.removeCommand is None and item.removeVia:
        # maven artifacts the Android Gradle Plugin brings: the scan withholds the command.
        return DEPENDENCY_LIMIT, f"no remove command: {item.removeVia.split(': ', 1)[0]}"
    if item.source in ("pre-commit-cache", "aur-build") or not _edits_project(item):
        building = users(item.removeCommand, facts.cache_used)
        if building:
            return CACHE_IN_USE, f"{', '.join(building[:3])} builds from it: broken until its next fetch"
        projects = _projects(item)
        if not projects:
            return CACHE_FREE, "cache only: nothing names it, a build fetches it again if ever needed"
        return CACHE_REFETCHED, f"cache only: {', '.join(projects[:3])} fetches it again on its next install"
    return _project_score(item, facts)


def _programs(item: Item, facts: Facts) -> list[str]:
    key = f"{item.source}:{normalise(item.name) if item.source == 'pip-user' else item.name}"
    found = facts.tool_programs.get(key)
    if found is not None:
        return found
    if item.source in ("pip-user", "conda"):
        return []
    # "LineageOS (Waydroid)", "rust (rustup)": the word in brackets is the program too.
    head, _, rest = item.name.partition(" (")
    return [head.rsplit("/", 1)[-1], *([rest.rstrip(")")] if rest else [])]


def _conda(item: Item, facts: Facts) -> tuple[int, str] | None:
    if item.name.split(" [", 1)[0] in CONDA_CORE:
        return DEPENDENCY_LIMIT, "the conda env's own core: the env stops working without it"
    needed = facts.conda_needed.get(item.name)
    if not needed:
        return None
    return DEPENDENCY_LIMIT, f"{len(needed)} conda package(s) of its env need it: {', '.join(needed[:3])}"


def score(item: Item, facts: Facts) -> tuple[int, str]:
    """(0-100, evidence) for one non-pacman item."""
    if item.dangling:
        return DANGLING, "its launcher's target is gone: it can not run"
    return _by_source(item, facts)


def _by_source(item: Item, facts: Facts) -> tuple[int, str]:
    if item.source in CACHES:
        return _cache_score(item, facts)
    if item.source == "project-deps":
        return _project_score(item, facts)
    pinned = _conda(item, facts) if item.source == "conda" else None
    if pinned is not None:
        return pinned
    if item.requiredBy and len(_projects(item)) == len(item.requiredBy):
        return _project_score(item, facts)
    if item.requiredBy:
        shown = ", ".join(item.requiredBy[:3]) + (" …" if len(item.requiredBy) > 3 else "")
        return DEPENDENCY_LIMIT, f"needed by {shown}"
    return _tool_score(item, facts)


def _tool_score(item: Item, facts: Facts) -> tuple[int, str]:
    """Tools, apps and data: weighed by use, like a pacman leaf."""
    programs = [p for p in _programs(item, facts) if usable(p)]
    # A toolchain item removes old pinned versions: the system python/node running says nothing.
    running = sorted(set(programs) & facts.running) if item.source != "toolchain" else []
    if running:
        return 2, f"running now: {', '.join(running[:3])}"
    why: list[str] = []
    state = {p.lower() for p in programs} | ({item.name.lower()} if usable(item.name) else set())
    use = find_use([*programs, *(p.lower() for p in programs)], state, facts)
    is_data = item.source in DATA or not programs
    weight = use_weight(use, None if is_data else facts.history_start, facts, why)
    if weight is None:
        why.append("its use is not visible")
        weight = UNSEEN_DATA
    weight *= DATA_PRIOR if is_data else PRIOR
    named = mentioned([*programs, item.name], facts)
    if named is not None:
        weight *= MENTIONED
        why.append(f"{named[0]} is named in {named[1]}")
    if item.own:
        weight *= OWN
        why.append("your own code")
    return clamp(weight), "; ".join(why)
