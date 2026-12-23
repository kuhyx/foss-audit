"""A fingerprint of what the item count is made of, so a saved count is trusted only while it holds.

The saved count (cap.COUNT_FILE) went stale for real: an agent cloned a 47-project monorepo into
~/src (1250 new lockfile pins), it was trimmed again, and the gate kept refusing with the old 6312
for up to two hours. Each scan now saves this fingerprint with its count, and `cap.current` rescans
whenever the fingerprint differs.

Two parts, both stat-only (~0.1 s):
- the package roots the scanners read (pacman's local db, the package caches, the tool and app
  dirs), each down to a fixed depth: installing or deleting a package adds or drops an entry there,
  which changes that directory's mtime;
- in ~/src, what project-deps counts: the walk scan_project_deps itself does, then every lockfile
  (mtime and size), node_modules dir (it, `.pnpm`, npm's `.package-lock.json`) and venv
  (site-packages). Not ~/src's plain directories: an editor's save renames a file in them, and
  every edit would force a rescan.
A gated install changes the fingerprint too, so the call after it rescans once: the sources whose own
stamps moved, and those with none (cap_parts).
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterable
from pathlib import Path

HOME = Path.home()
# (directory, depth): the directory and its subdirectories this many levels down.
ROOTS: tuple[tuple[Path, int], ...] = (
    (Path("/var/lib/pacman/local"), 0),
    (Path("/opt"), 0),
    (Path("/usr/lib/node_modules"), 0),
    (Path("/var/lib/flatpak/app"), 0),
    (HOME / ".local/share/flatpak/app", 0),
    (HOME / ".local/bin", 0),
    (HOME / ".local/opt", 0),
    (HOME / ".local/share/applications", 0),
    (HOME / ".local/share/pipx/venvs", 0),
    (HOME / ".local/share/uv/tools", 0),
    (HOME / ".cargo/bin", 0),
    (HOME / ".cargo/registry/cache", 1),
    (HOME / ".cargo/registry/src", 1),
    (HOME / ".cargo/git/checkouts", 0),
    (HOME / ".cache/pip", 2),
    (HOME / ".cache/huggingface/hub", 0),
    (HOME / ".cache/torch/hub/checkpoints", 0),
    (HOME / ".npm/_cacache/index-v5", 1),
    (HOME / ".local/share/pnpm/store", 2),
    (HOME / ".bun/install/cache", 0),
    (HOME / ".yarn/berry/cache", 0),
    (HOME / ".gradle/caches/modules-2/files-2.1", 1),
    (HOME / ".m2/repository", 2),
    (HOME / ".pub-cache/hosted", 1),
    (HOME / ".nuget/packages", 0),
)

# (directory, glob): only the names matching it. Steam rewrites appmanifest_730.acf by a rename every
# time CS2 starts or updates, which moved steamapps' mtime and made every uv call rescan for 35-60 s
# (2026-12-19); scan_steam counts the manifests, so their names are what an install or uninstall changes.
# uv makes a .tmpXXXX directory in its cache root for every unpack and renames it into a bucket, so the
# root's mtime moved with nearly every `uv run` of 9 agents and each shim call after it rescanned for 40 s
# (2026-12-20, sampled: only ~/.cache/uv's own stamp changed). Only `archive-v*` is named and stamped
# (CHILD_ROOTS): scan_cache_pip reads nothing else there, and every `uv run --with X` makes and deletes an
# environment in builds-v0, so the uv call after it rescanned: 5-9 s, over 60 s on a busy PC (2026-12-23).
# pre-commit's cache root holds its db.db and patch files next to the `repo*` hook environments, so any
# commit in any repo moved the root's mtime and the next uv call rescanned for 35-98 s with every other
# one waiting (2026-12-22, sampled); scan_cache_precommit reads the `repo*` dirs only.
UV_CACHE = HOME / ".cache/uv"
PRE_COMMIT = HOME / ".cache/pre-commit"
NAME_ROOTS: tuple[tuple[Path, str], ...] = (
    (HOME / ".local/share/Steam/steamapps", "appmanifest_*.acf"),
    (UV_CACHE, "archive-v*"),
    (PRE_COMMIT, "repo*"),
)
# (directory, glob): every matching subdirectory, stamped like a depth-0 root (the directory itself not).
CHILD_ROOTS: tuple[tuple[Path, str], ...] = ((UV_CACHE, "archive-v*"), (PRE_COMMIT, "repo*"))


def _stamp(path: Path) -> str:
    """`path` with its mtime and size, or `-` when it is missing."""
    try:
        st = os.stat(path)
    except OSError:
        return f"{path}\t-"
    return f"{path}\t{st.st_mtime_ns}\t{st.st_size}"


def _subdirs(path: Path) -> list[Path]:
    try:
        with os.scandir(path) as entries:
            return [Path(e.path) for e in entries if e.is_dir(follow_symlinks=False)]
    except OSError:
        return []


def root_stamps(roots: Iterable[tuple[Path, int]]) -> list[str]:
    """A stamp for every directory of each root, down to its depth."""
    found: list[str] = []
    for root, depth in roots:
        pending = [(root, 0)]
        while pending:
            folder, level = pending.pop()
            found.append(_stamp(folder))
            if level < depth:
                pending += [(sub, level + 1) for sub in _subdirs(folder)]
    return found


def name_stamps(roots: Iterable[tuple[Path, str]]) -> list[str]:
    """A stamp per root: the sorted names in it that match its glob (none: an empty list)."""
    return [f"{root}\t" + ",".join(sorted(p.name for p in root.glob(pattern))) for root, pattern in roots]


def child_stamps(roots: Iterable[tuple[Path, str]]) -> list[str]:
    """A stamp for each subdirectory of each root that matches its glob."""
    return [_stamp(p) for root, pattern in roots for p in sorted(root.glob(pattern)) if p.is_dir()]


def src_stamps() -> list[str]:
    """Stamps of the lockfiles, node_modules dirs and venvs project-deps reads under ~/src."""
    from foss_audit import scan_project_deps  # noqa: PLC0415 - every shim call imports cap; only a check needs this

    tree = scan_project_deps.walk(scan_project_deps.SRC)
    paths = [*tree.locks]
    for modules in tree.modules:
        paths += [modules, modules / ".pnpm", modules / ".package-lock.json"]
    for venv in tree.venvs:
        paths += [venv, *sorted(venv.glob("lib/python*/site-packages"))]
    return [_stamp(p) for p in paths]


def stamps() -> list[str]:
    """Every stamp, sorted: `path<TAB>...` each."""
    return sorted({*root_stamps(ROOTS), *name_stamps(NAME_ROOTS), *child_stamps(CHILD_ROOTS), *src_stamps()})


def digest(lines: Iterable[str]) -> str:
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def fingerprint() -> str:
    """A hash of every stamp: equal while nothing the count is made of has changed."""
    return digest(stamps())
