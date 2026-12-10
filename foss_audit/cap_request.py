"""What one shimmed package-manager call would fetch: its ecosystem and the package names.

None means the call fetches nothing (a read, a `--dry-run`, `cargo clean`). pip/uv/pipx/poetry go
through the ban checker's own parser, project syncs (`uv sync`, `uv run`, `poetry install`) expanded
to everything the project declares and locks; pacman/yay/paru targets are widened by
`pacman -Sp --needed` to the repo packages the transaction would add, dependencies included (an AUR
name pacman does not know keeps just the names typed); npm-likes and cargo are read by
cap_npm_cargo."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass

from foss_audit import cap_known, cap_npm_cargo
from foss_audit.banned import parse, project

PIP_LIKE = parse.PIP_LIKE | {"uvx"}
DRY = ("--dry-run", "--print")
PACMAN = "/usr/bin/pacman"


@dataclass(frozen=True)
class Want:
    eco: str
    names: tuple[str, ...]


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


def wanted(manager: str, argv: list[str], cwd: str) -> Want | None:
    """The packages this call fetches, None when it fetches none."""
    if any(a in DRY or a.startswith("--dry-run=") for a in argv):
        return None
    if manager in parse.PACMAN_LIKE:
        names = parse.parse_pacman(argv).names
        return Want(cap_known.PACMAN, tuple(pacman_closure(names))) if names else None
    if manager in PIP_LIKE:
        req = project.expand(parse.request_for(parse.Invocation(manager, argv), cwd))
        return Want(cap_known.PYPI, tuple(req.names)) if req.names else None
    if manager in cap_npm_cargo.NPM_LIKE:
        found = cap_npm_cargo.npm_wants(manager, argv, cwd)
        return Want(cap_known.NPM, tuple(found)) if found else None
    if manager == "cargo":
        crates = cap_npm_cargo.cargo_wants(argv, cwd)
        return Want(cap_known.CARGO, tuple(crates)) if crates else None
    return None
