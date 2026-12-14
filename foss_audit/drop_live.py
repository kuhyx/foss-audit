"""What runs right now, for the drop-safety score: processes, the libraries they map, enabled units.

A program that runs now, a library a running program has mapped, or a package whose systemd unit
is enabled (system-wide or for kuhy) is in use, whatever the history says."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

PROC = Path("/proc")
SYSTEM_UNITS = Path("/etc/systemd/system")
USER_UNITS = Path.home() / ".config/systemd/user"
INTERPRETERS = frozenset({"python", "perl", "ruby", "node", "bash", "sh", "zsh", "lua", "java", "gjs"})


def running_programs(proc: Path = PROC) -> set[str]:
    """Base names of every running process's program (argv[0] and, where readable, /proc/<pid>/exe)."""
    out: set[str] = set()
    for pid in _pids(proc):
        try:
            argv = (pid / "cmdline").read_bytes().decode(errors="replace").split("\0")
        except OSError:
            continue
        out.update(program_names(argv))
        with contextlib.suppress(OSError):
            out.add(os.readlink(pid / "exe").removesuffix(" (deleted)").rsplit("/", 1)[-1])
    return out


def program_names(argv: list[str]) -> set[str]:
    """argv[0]'s base name, plus the script an interpreter runs (`python /usr/bin/terminator`)."""
    words = [w for w in argv if w]
    if not words:
        return set()
    first = words[0].split()[0].rsplit("/", 1)[-1]
    names = {first}
    if first.rstrip("0123456789.") in INTERPRETERS:
        script = next((w for w in words[1:] if not w.startswith("-")), "")
        if script:
            names.add(script.rsplit("/", 1)[-1])
    return names


def mapped_libraries(proc: Path = PROC) -> set[str]:
    """Absolute paths of the shared libraries kuhy's running processes have mapped."""
    out: set[str] = set()
    for pid in _pids(proc):
        try:
            text = (pid / "maps").read_text(errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            path = line.rsplit(" ", 1)[-1]
            if path.startswith("/usr/lib") and ".so" in path:
                out.add(path)
    return out


def enabled_units(roots: tuple[Path, ...] = (SYSTEM_UNITS, USER_UNITS)) -> set[str]:
    """Unit file names enabled through a *.wants / *.requires link; templates as `name@.service`."""
    out: set[str] = set()
    for root in roots:
        for link in _wants_links(root):
            name = link.name
            if "@" in name:
                head, _, tail = name.partition("@")
                name = f"{head}@.{tail.rsplit('.', 1)[-1]}"
            out.add(name)
            with contextlib.suppress(OSError):
                out.add(os.readlink(link).rsplit("/", 1)[-1])
    return out


def _wants_links(root: Path) -> list[Path]:
    try:
        folders = [d for d in root.iterdir() if d.is_dir() and d.name.endswith((".wants", ".requires"))]
    except OSError:
        return []
    links: list[Path] = []
    for folder in folders:
        try:
            links.extend(folder.iterdir())
        except OSError:
            continue
    return links


def _pids(proc: Path) -> list[Path]:
    try:
        return [p for p in proc.iterdir() if p.name.isdigit()]
    except OSError:
        return []
