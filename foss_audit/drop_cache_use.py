"""Cache folders the ~/src projects build from right now, for the drop-safety score.

A scan names only what a project declares. Two build records also hold what came along with it,
by path: Dart's .dart_tool/package_config.json (a git checkout in ~/.pub-cache is shared by every
package in it) and NuGet's obj/project.assets.json. Deleting such a folder breaks the project's
build until its next `pub get` / `dotnet restore`.
"""

from __future__ import annotations

import json
import os
import shlex
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote

HOME = Path.home()
SKIP = frozenset({"node_modules", ".git", ".venv", "venv", "target", ".claude", "__pycache__"})
RECORDS = frozenset({"package_config.json", "project.assets.json"})


def _records(project: Path) -> Iterator[Path]:
    for folder, dirs, files in os.walk(project):
        dirs[:] = [d for d in dirs if d not in SKIP]
        yield from (Path(folder, name) for name in files if name in RECORDS)


def _folders(record: Path) -> Iterator[Path]:
    """The cache folders one build record points at."""
    try:
        data = json.loads(record.read_text())
    except OSError, ValueError:
        return
    if record.name == "package_config.json":
        for package in data.get("packages", []):
            uri = package.get("rootUri", "")
            if uri.startswith("file:///"):
                yield Path(unquote(uri.removeprefix("file://")).rstrip("/"))
        return
    for root in data.get("packageFolders", {}):
        for library in data.get("libraries", {}).values():
            if library.get("type") == "package" and library.get("path"):
                yield Path(root) / library["path"]


def used_folders(src: Path | None = None, home: Path | None = None) -> dict[str, set[str]]:
    """Folder (and each of its parents below `home`) -> the '~/src/x' projects built from it."""
    home = home or HOME
    src = src or home / "src"
    used: dict[str, set[str]] = {}
    for project in sorted(src.iterdir()) if src.is_dir() else []:
        if not project.is_dir() or project.is_symlink():
            continue
        found = {folder for record in _records(project) for folder in _folders(record)}
        for folder in found:
            if folder.is_relative_to(project) or not folder.is_relative_to(home):
                continue
            for path in (folder, *folder.parents):
                if path == home:
                    break
                used.setdefault(str(path), set()).add(f"~/src/{project.name}")
    return used


def users(command: str | None, used: dict[str, set[str]], home: Path | None = None) -> list[str]:
    """The projects that build from a folder `command` deletes."""
    if not command or not used:
        return []
    try:
        tokens = shlex.split(command)
    except ValueError:
        return []
    found: set[str] = set()
    for token in tokens:
        path = token.rstrip(";/")
        if path.startswith("~/"):
            path = str((home or HOME) / path[2:])
        found |= used.get(path, set())
    return sorted(found)
