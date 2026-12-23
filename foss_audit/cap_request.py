"""What one shimmed package-manager call would fetch: its ecosystem and the package names.

None means the call fetches nothing (a read, a `--dry-run`, `cargo clean`). pip/uv/pipx/poetry go
through the ban checker's own parser (typed requirements kept whole, with the call's `--python` and
indexes for the resolver), project syncs (`uv sync`, `uv run`, `poetry install`) expanded to
everything the project declares and locks (lockfile names need no resolving); pacman/yay/paru
targets are widened by `pacman -Sp --needed` to the repo packages the transaction would add,
dependencies included (an AUR name pacman does not know keeps just the names typed: the pacman hook
sees its dependencies when they install); npm-likes and cargo are read by cap_npm_cargo."""

from __future__ import annotations

import contextlib
import os
import subprocess
from pathlib import Path

from foss_audit import cap_known, cap_npm_cargo
from foss_audit.banned import parse, project
from foss_audit.cap_known import PYPI, Want
from foss_audit.scan_project_deps_locks import never_counted

__all__ = ["Want", "pacman_closure", "wanted"]

PIP_LIKE = parse.PIP_LIKE | {"uvx"}
DRY = ("--dry-run", "--print")
PACMAN = "/usr/bin/pacman"
PYTHON_OPTS = {"uv": ("-p", "--python"), "uvx": ("-p", "--python"), "pipx": ("--python",), "poetry": ()}


def pacman_closure(names: list[str]) -> list[str]:
    """Repo packages `-S names` would install (deps included, installed ones left out); the names
    themselves when pacman cannot resolve them (AUR targets, a missing pacman)."""
    try:
        done = subprocess.run(
            [PACMAN, "-Sp", "--print-format", "%n", "--needed", *names],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except OSError, subprocess.SubprocessError:
        return names
    return done.stdout.split() if done.returncode == 0 else names


def pypi_flags(manager: str, argv: list[str], indexes: list[str]) -> tuple[str, ...]:
    """uv pip compile options that make it resolve like this call: its Python and its indexes."""
    flags: list[str] = []
    for i, arg in enumerate(argv):
        name, eq, val = arg.partition("=")
        if name in PYTHON_OPTS.get(manager, ()):
            flags += ["--python", val if eq else (argv[i + 1] if i + 1 < len(argv) else "")]
    for index in indexes:
        flags += ["--torch-backend", "cpu"] if index == "torch-backend:cpu" else ["--extra-index-url", index]
    if manager == "pip":
        env = os.environ
        flags += ["--index-url", env["PIP_INDEX_URL"]] if env.get("PIP_INDEX_URL") else []
        flags += [f for url in env.get("PIP_EXTRA_INDEX_URL", "").split() for f in ("--extra-index-url", url)]
    return tuple(flags)


def lock_pins(root: Path) -> tuple[list[str], set[str]]:
    """Every name `root`'s lockfiles pin, and the keys among them the scan never counts: the project
    itself, local packages, pins for another OS. Asked for, those looked new to every `uv run`."""
    pins: list[str] = []
    skip: set[str] = set()
    for name in project.LOCKS:
        with contextlib.suppress(OSError, ValueError):
            pins += project.toml_names(root / name)
            skip |= {cap_known.key(PYPI, n) for n in never_counted((root / name).read_text(), name)}
    return pins, skip


def pypi_want(manager: str, argv: list[str], cwd: str) -> Want | None:
    """Typed requirements (resolved from their specs) plus what the call's projects declare and lock."""
    req = parse.request_for(parse.Invocation(manager, argv), cwd)
    declared: list[str] = []
    locked: list[str] = []
    for root in map(Path, req.projects):
        pins, skip = lock_pins(root)
        locked += pins
        with contextlib.suppress(OSError, ValueError):
            declared += [
                n for n in project.toml_names(root / "pyproject.toml") if cap_known.key(PYPI, n) not in skip
            ]
        declared += [n for n in pins if cap_known.key(PYPI, n) not in skip]
    names = (*req.names, *declared)
    if not names:
        return None
    specs = {cap_known.key(PYPI, n): spec for n, spec in zip(req.names, req.specs, strict=True)}
    lock_keys = frozenset(cap_known.key(PYPI, n) for n in locked)
    return Want(PYPI, names, specs, pypi_flags(manager, argv, req.indexes), lock_keys)


def wanted(manager: str, argv: list[str], cwd: str) -> Want | None:
    """The packages this call fetches, None when it fetches none."""
    if any(a in DRY or a.startswith("--dry-run=") for a in argv):
        return None
    if manager in parse.PACMAN_LIKE:
        names = parse.parse_pacman(argv).names
        return Want(cap_known.PACMAN, tuple(pacman_closure(names))) if names else None
    if manager in PIP_LIKE:
        return pypi_want(manager, argv, cwd)
    if manager in cap_npm_cargo.NPM_LIKE:
        return cap_npm_cargo.npm_wants(manager, argv, cwd)
    if manager == "cargo":
        return cap_npm_cargo.cargo_wants(argv, cwd)
    return None
