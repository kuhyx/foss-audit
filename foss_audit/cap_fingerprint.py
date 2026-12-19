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
A gated install changes the fingerprint too, so the call after it rescans once.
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
    (HOME / ".cache/uv", 1),
    (HOME / ".cache/pre-commit", 0),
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
NAME_ROOTS: tuple[tuple[Path, str], ...] = ((HOME / ".local/share/Steam/steamapps", "appmanifest_*.acf"),)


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
    stamps: list[str] = []
    for root, depth in roots:
        pending = [(root, 0)]
        while pending:
            folder, level = pending.pop()
            stamps.append(_stamp(folder))
            if level < depth:
                pending += [(sub, level + 1) for sub in _subdirs(folder)]
    return stamps


def name_stamps(roots: Iterable[tuple[Path, str]]) -> list[str]:
    """A stamp per root: the sorted names in it that match its glob (none: an empty list)."""
    return [f"{root}\t" + ",".join(sorted(p.name for p in root.glob(pattern))) for root, pattern in roots]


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


def fingerprint() -> str:
    """A hash of every stamp: equal while nothing the count is made of has changed."""
    stamps = sorted({*root_stamps(ROOTS), *name_stamps(NAME_ROOTS), *src_stamps()})
    return hashlib.sha256("\n".join(stamps).encode()).hexdigest()
