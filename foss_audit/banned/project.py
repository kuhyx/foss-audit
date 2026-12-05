"""What a project can install: the packages its pyproject declares and its lockfile pins.

A project sync (`uv sync`, `uv run`, `pip install -e .`) names no package on the command line, yet
it installs everything the project asks for, CUDA torch's nvidia-* wheels included. parse.py finds
the project dirs of a call; this module turns them into package names. walk.py reads manifests with
the same `toml_names`."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from foss_audit.banned.parse import Request, spec_name

LOCKS = ("uv.lock", "poetry.lock")


def toml_names(path: Path) -> list[str]:
    """Package names a lockfile lists or a pyproject declares (every extra and group)."""
    data = tomllib.loads(path.read_text())
    if path.name != "pyproject.toml":
        return [str(p["name"]) for p in data.get("package", []) if "name" in p]
    project = data.get("project", {})
    specs: list[Any] = list(project.get("dependencies", []))
    for group in (project.get("optional-dependencies", {}), data.get("dependency-groups", {})):
        specs += [s for items in group.values() for s in items]
    poetry = data.get("tool", {}).get("poetry", {})
    specs += list(poetry.get("dependencies", {})) + list(
        data.get("tool", {}).get("uv", {}).get("dev-dependencies", [])
    )
    for group in poetry.get("group", {}).values():
        specs += list(group.get("dependencies", {}))
    return [n for s in specs if isinstance(s, str) and (n := spec_name(s))]


def project_names(project: Path) -> list[str]:
    """Declared and locked packages of the project in `project`; unreadable files give nothing.

    Every extra and group counts: a later call can select any of them."""
    names: list[str] = []
    for name in ("pyproject.toml", *LOCKS):
        try:
            names += toml_names(project / name)
        except OSError, ValueError:
            continue
    return names


def expand(req: Request) -> Request:
    """The request plus everything its projects can install."""
    extra = [n for p in req.projects for n in project_names(Path(p))]
    return Request(names=[*req.names, *extra], indexes=req.indexes, projects=req.projects)
