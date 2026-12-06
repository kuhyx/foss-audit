"""Scan ~/src repos for vendored proprietary binaries (Oodle, Widevine, CUDA, MKL, FMOD, Steamworks, Bink).

Every file of every ~/src/<repo>, tracked or not, is looked at by name: a
library (.so/.dll/.dylib/.a/.lib) whose name is a known closed SDK's is one
non-free item, used by its repo. A shared object over 1 MB that exports
Intel MKL's `mkl_serv_*` symbols counts too, whatever it is called; its `nm`
answer is memoized by path, size and mtime. Dependency and tool trees are
pruned (.git, node_modules, any virtualenv, caches, .claude/worktrees): their
packages are other sources' items.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Final

from foss_audit.memo import Memo, require_text, stat_key
from foss_audit.model import Item
from foss_audit.scan_userapp import rm_rf

SOURCE: Final = "repo-blob"
HOME = Path.home()
PRUNE: Final = frozenset(
    {".git", "node_modules", ".venv", "venv", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache"}
    | {".gradle", ".dart_tool", ".tox"}
)
LIBRARY = re.compile(r"\.(?:dll|dylib|a|lib|so(?:\.\d+)*)$", re.IGNORECASE)
SHARED = re.compile(r"\.so(?:\.\d+)*$")
MKL_MIN_SIZE: Final = 1 << 20
NM_WORKERS: Final = 8
# Lower-case name glob -> (license, what it is).
VENDORS: Final = {
    "liboodle*": ("LicenseRef-Oodle", "RAD/Epic Oodle compression SDK"),
    "liboo2core*": ("LicenseRef-Oodle", "RAD/Epic Oodle compression SDK"),
    "oo2core*": ("LicenseRef-Oodle", "RAD/Epic Oodle compression SDK"),
    "libwidevinecdm*": ("LicenseRef-Widevine", "Google's closed Widevine DRM module"),
    "libcuda*": ("LicenseRef-NVIDIA-CUDA", "NVIDIA CUDA runtime (CUDA Toolkit EULA)"),
    "libcublas*": ("LicenseRef-NVIDIA-CUDA", "NVIDIA cuBLAS (CUDA Toolkit EULA)"),
    "libnvrtc*": ("LicenseRef-NVIDIA-CUDA", "NVIDIA NVRTC (CUDA Toolkit EULA)"),
    "libcudnn*": ("LicenseRef-NVIDIA-cuDNN", "NVIDIA cuDNN (cuDNN license)"),
    "libmkl_*": ("LicenseRef-Intel-ISSL", "Intel MKL (Intel Simplified Software License, no source)"),
    "libfmod*": ("LicenseRef-FMOD", "Firelight FMOD audio engine (FMOD EULA)"),
    "libsteam_api*": ("LicenseRef-Steamworks", "Valve Steamworks API (Steamworks SDK Access Agreement)"),
    "steam_api*.dll": ("LicenseRef-Steamworks", "Valve Steamworks API (Steamworks SDK Access Agreement)"),
    "bink*": ("LicenseRef-Bink", "RAD/Epic Bink video codec"),
}
MKL_FOUND: Final = (
    "LicenseRef-Intel-ISSL",
    "exports Intel MKL mkl_serv_* symbols (Intel Simplified Software License)",
)


def vendor(name: str) -> tuple[str, str] | None:
    """(license, what) of a library file named like a closed SDK's, else None."""
    if not LIBRARY.search(name):
        return None
    low = name.lower()
    return next((hit for glob, hit in VENDORS.items() if fnmatchcase(low, glob)), None)


def walk(repo: Path) -> tuple[list[tuple[Path, str, str]], list[Path]]:
    """((path, license, what) per name hit, other shared objects over 1 MB) in `repo`; symlinks skipped."""
    hits: list[tuple[Path, str, str]] = []
    big: list[Path] = []
    stack = [repo]
    while stack:
        here = stack.pop()
        try:
            entries = list(os.scandir(here))
        except OSError:
            continue
        if any(e.name == "pyvenv.cfg" for e in entries):
            continue
        for entry in entries:
            if entry.is_symlink():
                continue
            if entry.is_dir():
                if entry.name not in PRUNE and not (here.name == ".claude" and entry.name == "worktrees"):
                    stack.append(here / entry.name)
                continue
            found = vendor(entry.name)
            if found:
                hits.append((here / entry.name, *found))
            elif SHARED.search(entry.name) and entry.stat().st_size > MKL_MIN_SIZE:
                big.append(here / entry.name)
    return hits, big


def decode_mkl(raw: object) -> bool:
    """A memo entry: "mkl" or ""."""
    require_text(raw)
    return raw == "mkl"


def has_mkl(path: Path, memo: Memo, nm: str) -> bool:
    """True when the shared object exports `mkl_serv_*`; memoized by path, size and mtime."""
    key = stat_key(path)
    known, value = memo.recall(key, decode_mkl)
    if known:
        return bool(value)
    proc = subprocess.run(
        [nm, "-D", "--defined-only", str(path)], capture_output=True, text=True, check=False
    )
    found = "mkl_serv_" in proc.stdout
    memo.put(key, "mkl" if found else "")
    return found


def item(path: Path, repo: Path, lic: str, what: str) -> Item:
    """The non-free item for one vendored library, used by its repo."""
    return Item(
        name=path.relative_to(repo.parent).as_posix(),
        source=SOURCE,
        verdict="nonfree",
        license=lic,
        reason=f"vendored in ~/src/{repo.name}: {what}",
        requiredBy=[f"~/src/{repo.name}"],
        removeCommand=rm_rf(path),
    )


def scan_repo_blob() -> list[Item]:
    """One non-free item per closed-SDK library file found in a ~/src repo."""
    root = HOME / "src"
    repos = sorted(p for p in root.glob("*") if p.is_dir() and not p.is_symlink())
    items: list[Item] = []
    big: list[tuple[Path, Path]] = []
    for repo in repos:
        hits, sos = walk(repo)
        items += [item(path, repo, lic, what) for path, lic, what in hits]
        big += [(path, repo) for path in sos]
    nm = shutil.which("nm")
    if nm is not None and big:
        memo = Memo.for_source(SOURCE)
        with ThreadPoolExecutor(NM_WORKERS) as pool:
            flags = list(pool.map(lambda pair: has_mkl(pair[0], memo, nm), big))
        memo.save()
        items += [item(path, repo, *MKL_FOUND) for (path, repo), mkl in zip(big, flags, strict=True) if mkl]
    return sorted(items, key=lambda i: i.name)
