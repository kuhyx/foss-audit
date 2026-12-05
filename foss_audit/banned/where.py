"""Where the Python project of an install-type call lives (parse.py records it, project.py reads it)."""

from __future__ import annotations

import os
import re
from pathlib import Path

# Subcommands that install the whole project they run in.
SYNC_HEADS = {"uv": (["sync"], ["run"], ["add"]), "poetry": (["install"], ["add"], ["sync"], ["update"])}


def local_dir(cwd: str, path: str) -> Path:
    """`path` (~ expanded) against `cwd`, with `..` folded away."""
    return Path(os.path.normpath(Path(cwd, os.path.expanduser(path))))


def nearest_project(start: Path) -> Path | None:
    """The dir of the nearest pyproject.toml at or above `start` (how uv finds its project)."""
    return next((d for d in (start, *start.parents) if (d / "pyproject.toml").is_file()), None)


def synced(manager: str, words: list[str], argv: list[str], cwd: str, project_opt: str) -> list[str]:
    """The project uv sync/run/add or poetry install/add/sync/update installs, [] for other calls."""
    if words[:1] not in SYNC_HEADS.get(manager, ()) or "--no-project" in argv:
        return []
    found = nearest_project(local_dir(cwd, project_opt))
    return [str(found)] if found else []


def installed_from(cwd: str, paths: list[str]) -> list[str]:
    """Project dirs among local path specs (`.[ml]`, `-e ../x`); URLs and VCS specs are not dirs."""
    dirs = [local_dir(cwd, p.split("[")[0]) for p in paths if not re.search(r"://|\+", p)]
    return [str(d) for d in dirs if (d / "pyproject.toml").is_file()]
