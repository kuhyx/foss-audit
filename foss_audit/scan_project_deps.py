"""Scan the dependencies of the ~/src repos (project-deps): installed in them, or only pinned.

One bounded walk (MAX_DEPTH levels under ~/src; .git, build output and caches
pruned; each `.claude/worktrees/<agent>` checkout is walked like a repo, for envs
only) finds every virtualenv (a dir with `pyvenv.cfg`), every node_modules dir and
every lockfile. Installed packages are read where they sit:
a venv's site-packages dist-infos like pre-commit's hook envs (memoised by
METADATA size+mtime, blanks from the ~/src checkout or PyPI), a node_modules
package like npm-cache (memoised by package.json size+mtime; pnpm's layout is
read from `.pnpm/<key>/node_modules/<name>` alone, so its symlinks never count
twice). Editable/local-dir installs (the repo's own code) are skipped.
A package pinned (scan_project_deps_locks) by a project with no env beside its
lockfile, and installed nowhere in its repo, gets the lockfile's license
(package-lock.json carries one), else the one its registry states for that version: PyPI
(scan_cache_pip_net, as for a blank cached wheel), the npm registry, crates.io
(scan_project_deps_registry); a failed lookup stays blank with the failure in its reason. `fold`
in scan.py drops every version a package cache already judges.

One Item per name, plain (curated verdicts match it), npm/cargo names that clash
with a PyPI one get an ` [npm]`/` [cargo]` suffix; the note starts with the
ecosystem (`fold` reads it). `requiredBy` lists the repos.
"""

from __future__ import annotations

from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path

from foss_audit import cache_common, memo, scan_cache_pip_net, scan_cache_pip_used, scan_project_deps_registry
from foss_audit.cache_common import CachedArtifact, CachedVersion, project_of, to_items
from foss_audit.model import Item, Source
from foss_audit.remove_cmd import removing, shell_path
from foss_audit.scan_cache_js import READ_WORKERS, Copy, dir_entries, dir_found, node_packages, read_copies
from foss_audit.scan_cache_npm import merge
from foss_audit.scan_cache_pip import artifacts, per_version
from foss_audit.scan_cache_pip_meta import Record
from foss_audit.scan_cache_precommit import dist_infos, read_dist
from foss_audit.scan_project_deps_locks import CARGO, NPM, PYPI, Declared, declared_in, eco_of, is_lockfile

SOURCE: Source = "project-deps"
HOME = Path.home()
SRC = cache_common.SRC
ORIGIN = "~/src venv"
WHERE = "~/src node_modules"
# ~/src/<repo> is level 1; ~/src/kartka/tools/errors/.venv is level 4.
MAX_DEPTH = 5
# npm nests a conflicting version under <pkg>/node_modules; this many levels are read.
NPM_NESTING = 3
PRUNE = frozenset(
    {
        ".git",
        ".claude",
        ".worktrees",
        "__pycache__",
        "target",
        ".dart_tool",
        ".gradle",
        "build",
        "dist",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        ".tox",
        ".nox",
        ".next",
        ".astro",
        ".svelte-kit",
        "coverage",
        ".pnpm-store",
        ".cache",
    }
)
SHOWN = 3
NOT_INSTALLED = "not installed in ~/src, so nothing to read; a package cache holding this version judges it"


@dataclass
class Tree:
    """What the walk found under ~/src."""

    venvs: list[Path] = field(default_factory=list)
    modules: list[Path] = field(default_factory=list)
    locks: list[Path] = field(default_factory=list)


@dataclass
class Eco:
    """One ecosystem's packages: artifacts by name, where each is installed, the repos and pins."""

    arts: dict[str, CachedArtifact] = field(default_factory=dict)
    where: dict[str, set[Path]] = field(default_factory=dict)
    repos: dict[str, set[str]] = field(default_factory=dict)
    pinned: dict[str, set[str]] = field(default_factory=dict)


def walk(root: Path) -> Tree:
    """Venvs, node_modules dirs and lockfiles at most MAX_DEPTH levels under `root`."""
    tree = Tree()
    pending = [(root, 0, False)]
    while pending:
        folder, level, scratch = pending.pop()
        entries = dir_entries(folder)
        if level and any(e.name == "pyvenv.cfg" for e in entries):
            tree.venvs.append(folder)
            continue
        for entry in entries if level < MAX_DEPTH else ():
            path = Path(entry.path)
            if not level:
                repo = entry.name[0] != "." and entry.name != "node_modules"
                pending += [(path, 1, False)] if repo and entry.is_dir(follow_symlinks=False) else []
            elif is_lockfile(entry.name) and entry.is_file():
                tree.locks += [] if scratch else [path]
            elif entry.name == ".claude" and level == 1:
                pending += [(Path(w.path), 1, True) for w in dir_entries(path / "worktrees") if w.is_dir()]
            elif entry.name in PRUNE or not entry.is_dir(follow_symlinks=False):
                continue
            elif entry.name == "node_modules":
                tree.modules.append(path)
            else:
                pending.append((path, level + 1, scratch))
    for found in (tree.venvs, tree.modules, tree.locks):
        found.sort()
    return tree


def is_local(dist: Path) -> bool:
    """An editable or local-directory install (a ~/src repo's own code, not a dependency)."""
    try:
        return '"dir_info"' in (dist / "direct_url.json").read_text(errors="replace")
    except OSError:
        return False


def _read_py(dist: Path, store: memo.Memo, origin: str) -> Record | None:
    return None if is_local(dist) else read_dist(dist, store, origin)


def python_installed(
    venvs: list[Path], store: memo.Memo, origin: str = ORIGIN
) -> tuple[list[Record], dict[str, set[Path]]]:
    """Every venv's non-local dist-info Records (read in parallel) and name -> venvs holding it."""
    jobs = [(venv, dist) for venv in venvs for dist in dist_infos(venv)]
    with ThreadPoolExecutor(READ_WORKERS) as pool:
        read = partial(_read_py, store=store, origin=origin)
        records = list(pool.map(read, [dist for _, dist in jobs]))
    where: dict[str, set[Path]] = {}
    for (venv, _), record in zip(jobs, records, strict=True):
        if record is not None:
            where.setdefault(record.name, set()).add(venv)
    return [r for r in records if r is not None], where


def node_dirs(modules: Path, nesting: int = 0) -> list[tuple[str, Path]]:
    """(name, dir) of the real packages under a node_modules dir; with pnpm only its `.pnpm` store."""
    store = modules / ".pnpm"
    if store.is_dir():
        keyed = [Path(e.path) / "node_modules" for e in dir_entries(store) if "@" in e.name[1:]]
        return [(name, pkg) for nm in keyed for name, pkg in node_packages(nm) if not pkg.is_symlink()]
    found: list[tuple[str, Path]] = []
    for name, pkg in node_packages(modules):
        if pkg.is_symlink():
            continue
        found.append((name, pkg))
        if nesting < NPM_NESTING:
            found += node_dirs(pkg / "node_modules", nesting + 1)
    return found


def node_installed(
    modules: list[Path], store: memo.Memo
) -> tuple[list[CachedArtifact], dict[str, set[Path]]]:
    """npm artifacts of every node_modules dir and name -> package dirs holding it."""
    copies = [
        Copy(f"node|{memo.stat_key(pkg / 'package.json')}", pkg, partial(dir_found, pkg, name, "", WHERE))
        for folder in modules
        for name, pkg in node_dirs(folder)
    ]
    readings = read_copies(SOURCE, copies, store)
    where: dict[str, set[Path]] = {}
    for reading, pkg in readings:
        where.setdefault(reading.name, set()).add(pkg)
    return merge(f for f, _ in readings), where


def installed_eco(arts: Iterable[CachedArtifact], where: dict[str, set[Path]]) -> Eco:
    eco = Eco(arts={a.name: a for a in arts}, where=where)
    for name, paths in where.items():
        eco.repos[name] = {project_of(p, SRC) for p in paths}
    return eco


def add_pins(ecos: dict[str, Eco], tree: Tree) -> None:
    """Pins of a project with no env of its own, of names its repo has not installed either.

    A project with a venv/node_modules beside its lockfile is read from that env alone:
    the pins it lacks are extras, groups or platforms it never syncs."""
    beside = {PYPI: {v.parent for v in tree.venvs}, NPM: {m.parent for m in tree.modules}}
    installed = {
        (kind, name): {project_of(p, SRC) for p in paths}
        for kind, eco in ecos.items()
        for name, paths in eco.where.items()
    }
    for lock in tree.locks:
        if lock.parent in beside.get(eco_of(lock.name), set()):
            continue
        repo = project_of(lock, SRC)
        shown = shell_path(lock, HOME)
        for pin in declared_in(lock):
            if repo not in installed.get((pin.eco, pin.name), set()):
                add_pin(ecos[pin.eco], pin, repo, shown)


def add_pin(eco: Eco, pin: Declared, repo: str, lock: str) -> None:
    eco.repos.setdefault(pin.name, set()).add(repo)
    eco.pinned.setdefault(pin.name, set()).add(lock)
    art = eco.arts.setdefault(pin.name, CachedArtifact(pin.name))
    if any(v.version == pin.version for v in art.versions):
        return
    whence = f"license field of {lock}" if pin.license else f"pinned in {lock}; {NOT_INSTALLED}"
    art.versions.append(CachedVersion(pin.version, pin.license, whence))


def fill_pins(eco: Eco, local: dict[str, list[Path]]) -> None:
    """Pinned-only PyPI versions with no licence: looked up like a blank cached wheel (scan_cache_pip_net).

    Without this a pin nothing on the machine holds read as "no license" (ty 1.1.0, an MIT
    package, came out non-free); names a ~/src checkout builds stay local, never PyPI.
    """
    blank = blank_pins(eco)
    pins = [art.versions[i] for art, i in blank]
    records = [
        Record(art.name, art.versions[i].version, "", art.versions[i].license_from, (), None)
        for art, i in blank
    ]
    for (art, i), pin, found in zip(blank, pins, scan_cache_pip_net.resolve(records, local), strict=True):
        where = f"{pin.license_from.removesuffix(NOT_INSTALLED)}{found.license_from}"
        art.versions[i] = replace(
            pin, license=found.license, license_from=where if found.license else found.license_from
        )


def blank_pins(eco: Eco) -> list[tuple[CachedArtifact, int]]:
    """(artifact, index) of each pinned-only version no lockfile gave a license."""
    return [
        (art, i)
        for art in eco.arts.values()
        for i, v in enumerate(art.versions)
        if not v.license and v.license_from.endswith(NOT_INSTALLED)
    ]


def label(eco: str, name: str, taken: set[str]) -> str:
    """The item name: plain unless another ecosystem already uses it."""
    return f"{name} [{eco}]" if name in taken else name


def items_of(ecos: dict[str, Eco]) -> list[Item]:
    """One Item per (ecosystem, name), with the ecosystem first in its note and its remove command."""
    items: list[Item] = []
    taken: set[str] = set()
    for kind in (PYPI, NPM, CARGO):
        eco = ecos[kind]
        pairs = list(eco.arts.items())
        for plain, art in pairs:
            art.name = label(kind, plain, taken)
        taken |= set(eco.arts)
        repos = {eco.arts[n].name: r for n, r in eco.repos.items()}
        for item, (plain, _) in zip(to_items(SOURCE, [a for _, a in pairs], repos), pairs, strict=True):
            finish(item, kind, plain, eco)
            items.append(item)
    return items


def finish(item: Item, kind: str, name: str, eco: Eco) -> None:
    """Ecosystem and locations in the note; uninstall/rm for what is installed."""
    paths = sorted(eco.where.get(name, set()))
    notes = [f"{kind} package", item.note]
    if paths:
        shown = ", ".join(shell_path(p, HOME) for p in paths[:SHOWN])
        more = f" +{len(paths) - SHOWN} more" if len(paths) > SHOWN else ""
        notes.append(f"installed in {shown}{more}")
    pins = sorted(eco.pinned.get(name, set()))
    if pins:
        notes.append(f"pinned but not installed: remove it from {', '.join(pins)}")
    item.note = "; ".join(n for n in notes if n)
    if not paths:
        return
    if kind == PYPI:
        cmds = [f"uv pip uninstall --python {shell_path(p, HOME)} {name}" for p in paths]
        removing(item, " && ".join(cmds), "uv sync / pip install puts it back while a manifest names it")
    else:
        targets = " ".join(shell_path(p, HOME) for p in paths)
        removing(item, f"rm -rf {targets}", "pnpm/npm install puts it back while package.json names it")


def scan_project_deps() -> list[Item]:
    """Every package installed in or pinned by a ~/src repo."""
    store = memo.Memo.for_source(SOURCE)
    tree = walk(SRC)
    records, py_where = python_installed(tree.venvs, store)
    node_arts, node_where = node_installed(tree.modules, store)
    store.save()
    local = scan_cache_pip_used.checkouts()
    resolved = scan_cache_pip_net.resolve(per_version(records), local)
    ecos = {
        PYPI: installed_eco(artifacts(resolved), py_where),
        NPM: installed_eco(node_arts, node_where),
        CARGO: Eco(),
    }
    add_pins(ecos, tree)
    fill_pins(ecos[PYPI], local)
    for kind in (NPM, CARGO):
        scan_project_deps_registry.fill(blank_pins(ecos[kind]), kind, NOT_INSTALLED)
    return items_of(ecos)
