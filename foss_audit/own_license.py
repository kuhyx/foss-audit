"""Find the license of code that lives in a local checkout.

kuhy's scripts, editable pip installs and `npm link`s carry no package
metadata, so the license comes from the checkout itself: a LICENSE/COPYING
file, else the pyproject.toml / package.json license field. Loose copies in
~/.local/bin are traced back to the kuhyx repo that tracks a file of the same
name. A local-only repo (no remote) directly under ~/src is kuhy's too.
Local only: no network, so a fresh LICENSE shows up on the next scan.
"""

from __future__ import annotations

import hashlib
import json
import re
import stat
import subprocess
import tomllib
from functools import cache
from pathlib import Path

HOME = Path.home()
# Where kuhy's checkouts live; ~/.claude is itself a kuhyx repo.
REPO_ROOTS = (HOME / "src",)
EXTRA_REPOS = (HOME / ".claude",)
# Old repos kept for their history: a live repo's copy of a script beats the one in here.
ARCHIVES = ("archive", "archive-private")
OWN_MARKER = "github.com/kuhyx/"
REPO_SLUG = re.compile(r"github\.com[/:]kuhyx/([\w.-]+?)(?:\.git)?(?=[/#?\s]|$)", re.MULTILINE)
# Content-hash tracing only hashes tracked files in this size window: tiny
# stubs match anything, big files are never installed scripts.
MIN_HASHED_BYTES = 64
MAX_HASHED_BYTES = 1 << 20
SOURCE_EXT = re.compile(r"\.(sh|bash|py|dart|go|rs|c|cc|cpp|js|ts)$")
PUBSPEC_NAME = re.compile(r"^name:\s*([\w-]+)", re.MULTILINE)
COMPILED_EXT = re.compile(r"\.(dart|go|rs|c|cc|cpp)$")
SCRIPT_EXT = re.compile(r"\.(sh|bash|py|js|ts)$")
LICENSE_FILE = re.compile(r"(?i)^(licen[cs]e|copying)([.-].*)?$")
# Distinctive phrase of each common license text. The phrase that appears
# EARLIEST wins: a file's own license comes first, the licenses of bundled parts
# it mentions later (Proton's BSD header, then "Wine ... under the LGPL"). An
# AGPL/LGPL header precedes the plain GPL wording its own text contains.
TEXT_IDS = (
    ("SIL Open Font License", "OFL-1.1"),
    ("GNU AFFERO GENERAL PUBLIC LICENSE", "AGPL-3.0"),
    ("GNU LESSER GENERAL PUBLIC LICENSE", "LGPL"),
    # EPL-2.0's secondary-licenses clause names the GNU GPL further down.
    ("Eclipse Public License", "EPL-2.0"),
    ("GNU GENERAL PUBLIC LICENSE", "GPL"),
    ("Apache License", "Apache-2.0"),
    ("Mozilla Public License", "MPL-2.0"),
    ("Permission is hereby granted, free of charge", "MIT"),
    ("Redistribution and use in source and binary forms", "BSD"),
    ("Permission to use, copy, modify, and/or distribute", "ISC"),
    ("Permission is granted to anyone to use this software for any purpose", "Zlib"),
    ("This is free and unencumbered software", "Unlicense"),
)


def identify(text: str) -> str:
    """SPDX-ish id of a license text, or its first line when unrecognised."""
    lower = text.lower()
    hits = [(lower.find(phrase.lower()), i) for i, (phrase, _) in enumerate(TEXT_IDS)]
    found = [h for h in hits if h[0] >= 0]
    if found:
        return TEXT_IDS[min(found)[1]][1]
    first = text.strip().splitlines()
    return first[0][:80] if first else ""


def repo_root(path: Path) -> Path | None:
    """The nearest enclosing git checkout (a `.git` dir or worktree file)."""
    return next((p for p in [path, *path.parents] if (p / ".git").exists()), None)


def _git_config(root: Path) -> Path:
    dot_git = root / ".git"
    if dot_git.is_dir():
        return dot_git / "config"
    # Worktree/submodule: ".git" is a "gitdir: <path>" pointer file.
    gitdir = (root / dot_git.read_text().split(":", 1)[1].strip()).resolve()
    own = gitdir / "config"
    return own if own.is_file() else gitdir.parent.parent / "config"


def is_kuhy_repo(root: Path) -> bool:
    """True when the checkout is kuhy's: a remote under github.com/kuhyx/, or a
    local-only repo (no `[remote ` section at all) sitting directly under one of
    the REPO_ROOTS. A repo with anyone else's remote stays not-own."""
    config = _git_config(root)
    if not config.is_file():
        return False
    text = config.read_text(errors="replace")
    return "kuhyx/" in text or ("[remote " not in text and root.parent in REPO_ROOTS)


def _manifest_license(directory: Path) -> str:
    pyproject = directory / "pyproject.toml"
    if pyproject.is_file():
        lic = tomllib.loads(pyproject.read_text()).get("project", {}).get("license", "")
        if isinstance(lic, dict):
            lic = lic.get("text", "")
        if lic:
            return str(lic)
    package = directory / "package.json"
    if package.is_file():
        return str(json.loads(package.read_text()).get("license") or "")
    return ""


def declared_license(start: Path, stop: Path) -> str:
    """Walk from `start` up to `stop`; the nearest LICENSE file or manifest wins."""
    for directory in [start, *start.parents]:
        files = sorted(p for p in directory.glob("*") if LICENSE_FILE.match(p.name) and p.is_file())
        if files:
            return identify(files[0].read_text(errors="replace"))
        lic = _manifest_license(directory)
        if lic or directory in (stop, HOME):
            return lic
    return ""


def committed_license(path: Path, root: Path) -> str:
    """The nearest LICENSE file above a tracked `path` that a sparse checkout left off the disk.

    ~/src/archive holds only a few folders on disk; the LICENSE of the others is in git alone.
    """
    tracked = {Path(rel) for rel in _ls_files(root)}
    for directory in path.relative_to(root).parents:
        files = sorted(p for p in tracked if p.parent == directory and LICENSE_FILE.match(p.name))
        if files:
            command = ["git", "-C", str(root), "show", f":{files[0].as_posix()}"]
            return identify(subprocess.run(command, capture_output=True, text=True, check=True).stdout)
    return ""


def license_for_path(path: Path) -> tuple[str, bool]:
    """(license, own) for a file inside a checkout or package directory.

    Outside a checkout only a package dir (one with a manifest) counts: a stray
    ~/.local/share/COPYING must not license every app installed below it.
    """
    root = repo_root(path.parent)
    if root is not None:
        found = declared_license(path.parent, root) if path.parent.is_dir() else committed_license(path, root)
        return found, is_kuhy_repo(root)
    package = next((p for p in [path.parent, *path.parents] if is_package(p)), None)
    return (declared_license(package, package) if package else ""), False


def is_package(directory: Path) -> bool:
    """A named package root; a bare dependency list (~/.local/package.json) is not one."""
    package = directory / "package.json"
    if package.is_file() and "name" in json.loads(package.read_text()):
        return True
    pyproject = directory / "pyproject.toml"
    return pyproject.is_file() and "name" in tomllib.loads(pyproject.read_text()).get("project", {})


@cache
def kuhy_repos() -> tuple[Path, ...]:
    """Every kuhyx checkout directly under the repo roots, plus ~/.claude."""
    found = [p for r in REPO_ROOTS if r.is_dir() for p in sorted(r.iterdir()) if (p / ".git").exists()]
    found += [p for p in EXTRA_REPOS if (p / ".git").exists()]
    return tuple(p for p in found if is_kuhy_repo(p))


def checkout_for_url(url: str) -> Path | None:
    """The local checkout of a github.com/kuhyx/<repo> URL, matched by its remote.

    AUR packages and VCS pip installs only record the GitHub URL, and the
    checkout dir name can differ from the repo (kuhyx/todo-app is ~/src/todo).
    """
    want = REPO_SLUG.search(url)
    if want is None:
        return None
    for repo in kuhy_repos():
        remotes = REPO_SLUG.findall(_git_config(repo).read_text(errors="replace"))
        if want.group(1).lower() in {r.lower() for r in remotes}:
            return repo
    return None


def license_for_url(url: str) -> str:
    """The license of a github.com/kuhyx/<repo> tarball, from its local checkout; "" for any other URL.

    pnpm pins a package in a subdirectory as `...tar.gz/<sha>#path:kuhy_credit/web`.
    """
    repo = checkout_for_url(url)
    if repo is None:
        return ""
    sub = (repo / url.partition("#path:")[2].strip("/")).resolve()
    inside = sub.is_dir() and sub.is_relative_to(repo.resolve())
    return declared_license(sub if inside else repo, repo)


def script_key(name: str) -> str:
    """Install names drop the extension and swap _ for - (keepass_consolidate.sh
    is installed as keepass-consolidate; book_guard_desktop is compiled from
    book_guard_desktop.dart), so match on that normal form."""
    key = name.lower().replace("_", "-")
    return SOURCE_EXT.sub("", key)


def _ls_files(repo: Path) -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(repo), "ls-files", "-z"], capture_output=True, text=True, check=False
    ).stdout
    return [rel for rel in out.split("\0") if rel]


@cache
def tracked_by_name() -> dict[str, tuple[Path, ...]]:
    """script_key -> tracked paths across kuhy's repos (one `git ls-files` each).

    A file's own name wins; its directory's name is the fallback, because a C
    program is often built from `<name>/main.c` (imageviewer <- C/imageViewer/main.c).
    Only a directory holding source code counts: an Unreal asset in `.../UV/`
    once claimed Astral's ~/.local/bin/uv as kuhy's own unlicensed code.
    A Flutter app's program carries the `name:` of its pubspec.yaml.
    """
    index: dict[str, list[Path]] = {}
    by_dir: dict[str, list[Path]] = {}
    for repo in kuhy_repos():
        for rel in _ls_files(repo):
            path = Path(rel)
            index.setdefault(script_key(path.name), []).append(repo / rel)
            if path.name == "pubspec.yaml" and (repo / rel).is_file():
                named = PUBSPEC_NAME.search((repo / rel).read_text(errors="replace"))
                if named:
                    by_dir.setdefault(script_key(named.group(1)), []).append(repo / rel)
            if SOURCE_EXT.search(path.name):
                # A top-level file's directory is the checkout: diskmap <- ~/src/diskmap/main.go.
                folder = path.parent.name or repo.name
                by_dir.setdefault(script_key(folder), []).append(repo / rel)
    # Within a directory, name the entry point first: main.c over .clang-format.
    for paths in by_dir.values():
        paths.sort(key=lambda p: (p.stem.lower() != "main", not SOURCE_EXT.search(p.name)))
    return {k: tuple(v) for k, v in (by_dir | index).items()}


@cache
def tracked_by_size() -> dict[int, tuple[Path, ...]]:
    """size -> tracked regular files of that size (stat only, nothing is read).

    Bounded: only files inside the MIN/MAX_HASHED_BYTES window; symlinks and
    files deleted from the work tree are skipped.
    """
    index: dict[int, list[Path]] = {}
    for repo in kuhy_repos():
        for rel in _ls_files(repo):
            try:
                info = (repo / rel).lstat()
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode) and MIN_HASHED_BYTES <= info.st_size <= MAX_HASHED_BYTES:
                index.setdefault(info.st_size, []).append(repo / rel)
    return {k: tuple(v) for k, v in index.items()}


def _digest(path: Path) -> str:
    """sha256 of the file, read in chunks (a binary here can be 300 MB); "" once it is gone."""
    try:
        with path.open("rb") as fh:
            return hashlib.file_digest(fh, "sha256").hexdigest()
    except OSError:
        return ""


def _size(path: Path) -> int:
    """Size of a regular file, -1 for anything else (gone, a directory)."""
    try:
        info = path.stat()
    except OSError:
        return -1
    return info.st_size if stat.S_ISREG(info.st_mode) else -1


def _copy_of(script: Path, size: int, want: str) -> Path | None:
    """A tracked file with exactly the script's bytes, whatever its name."""
    return next((c for c in tracked_by_size().get(size, ()) if _digest(c) == want), None)


def _archived(path: Path) -> bool:
    return any(path.is_relative_to(root / name) for root in REPO_ROOTS for name in ARCHIVES)


def _is_elf(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            return fh.read(4) == b"\x7fELF"
    except OSError:
        return False


def _unlikely_source(built: Path, source: Path) -> int:
    """How badly a source file fits a compiled binary: 0 for the exact match, 2 for a script.

    `dart build cli` turns bin/<name>.dart into <out>/bundle/bin/<name>, so that layout
    names the source: personal-finance's pf-server links to a program called just "server",
    built from bin/server.dart and not from another repo's server.go or server.py.
    """
    if built.parts[-3:-1] == ("bundle", "bin") and source.parts[-2:] == ("bin", f"{built.name}.dart"):
        return 0
    return 1 if COMPILED_EXT.search(source.name) else 2


def origin_of(script: Path) -> Path | None:
    """The tracked repo file a loose script was copied (or a binary built) from.

    Identical content wins (same name first, then any name: nmap_shim.sh is
    deployed as /usr/local/bin/nmap), else the first same-named tracked file.
    Only a file that some tracked file matches in size gets hashed at all.
    """
    # A copy in the work tree first: ~/src/archive is a sparse checkout whose
    # tracked diskmap/main.go is not on disk, so its LICENSE cannot be read either,
    # while the live ~/src/diskmap/main.go sits next to its LICENSE.
    # A live repo before the archive: system-maintenance/bin/hosts-file-monitor.sh (MIT) is
    # what gets installed, archive/scripts/... is the unlicensed copy it was moved from.
    # A script that only shares its name is no source of a compiled program: speech.cpp's
    # `speech` was once called kuhy's own because an archived repo has a speech.ts.
    elf = _is_elf(script)
    named = tracked_by_name().get(script_key(script.name), ())
    candidates = tuple(
        sorted(
            (c for c in named if not (elf and SCRIPT_EXT.search(c.name))),
            key=lambda c: (not c.exists(), _unlikely_source(script, c) if elf else 0, _archived(c)),
        )
    )
    size = _size(script)
    sized = [c for c in candidates if _size(c) == size]
    if size < 0 or not (sized or tracked_by_size().get(size)):
        return candidates[0] if candidates else None
    want = _digest(script)
    same = next((c for c in sized if _digest(c) == want), None)
    return same or _copy_of(script, size, want) or (candidates[0] if candidates else None)
