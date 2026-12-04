"""Find banned packages that got in anyway: venvs, lockfiles, manifests, wheel caches, scanned items.

Used by the scan (`banned_present`); read-only. A manifest is only reported here, never blocked:
the Claude hook runs on Bash alone."""

from __future__ import annotations

import json
import os
import re
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from foss_audit.banned.parse import requirement_names, spec_name
from foss_audit.banned.rules import Banned, norm
from foss_audit.model import Item

PACKAGE_SOURCES = frozenset({"pacman", "aur", "pip-user", "pipx", "uv-tool", "conda", "pip-cache"})
PRUNE = frozenset(
    {
        "node_modules",
        ".git",
        "target",
        "__pycache__",
        "dist",
        "build",
        ".next",
        ".astro",
        ".tox",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        "site-packages",
        ".gradle",
        ".cargo",
        "coverage",
        ".pnpm-store",
    }
)
LOCKS = frozenset({"uv.lock", "poetry.lock", "pdm.lock", "Pipfile.lock"})
MAX_DEPTH = 8
SCRATCH = "/.claude/worktrees/"
DIST_INFO = re.compile(r"^(?P<name>.+?)-(?P<version>\d[^-]*)\.dist-info$")


def hit(banned: Banned, name: str, version: str = "") -> str | None:
    """The rule that bans this name (or its CUDA torch build), else None."""
    found = banned.match(name)
    if found:
        return found[0]
    if norm(name) in banned.torch.names and re.search(r"\+cu\d", version):
        return f"torch CUDA build ({version})"
    return None


def entry(banned: Banned, name: str, kind: str, where: str, version: str = "") -> dict[str, str] | None:
    rule = hit(banned, name, version)
    return {"name": name, "rule": rule, "kind": kind, "where": where} if rule else None


def venv_dists(venv: Path) -> Iterator[tuple[str, str]]:
    """(name, version) of every dist-info in a venv's site-packages."""
    for site in venv.glob("lib*/python*/site-packages"):
        try:
            names = os.listdir(site)
        except OSError:
            continue
        for entry_name in names:
            found = DIST_INFO.match(entry_name)
            if found:
                yield found["name"], found["version"]


def toml_names(path: Path) -> list[str]:
    """Package names a lockfile lists or a pyproject declares."""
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


def manifest_names(path: Path) -> list[str]:
    """Names in one manifest or lockfile; unreadable files give nothing."""
    try:
        if path.name == "Pipfile.lock":
            data = json.loads(path.read_text())
            return list(data.get("default", {})) + list(data.get("develop", {}))
        if path.suffix in {".toml", ".lock"}:
            return toml_names(path)
        return requirement_names(path.name, str(path.parent))
    except OSError, ValueError:
        return []


def is_manifest(name: str, parent: str) -> bool:
    if name in LOCKS or name == "pyproject.toml":
        return True
    return name.endswith(".txt") and (
        name.startswith(("requirements", "constraints")) or parent == "requirements"
    )


def walk_tree(banned: Banned, root: Path) -> list[dict[str, str]]:
    """Venvs and manifests below `root` (pruned: node_modules, .git, build output...)."""
    found: list[dict[str, str] | None] = []
    base_depth = len(root.parts)
    for here, dirs, files in os.walk(root):
        here_path = Path(here)
        if "pyvenv.cfg" in files:
            dirs[:] = []
            found += [entry(banned, n, "venv", here, v) for n, v in venv_dists(here_path)]
            continue
        dirs[:] = [d for d in dirs if d not in PRUNE] if len(here_path.parts) - base_depth < MAX_DEPTH else []
        if SCRATCH in here:  # agent scratch checkouts: the same manifests are reported in the real repo
            continue
        for name in files:
            if is_manifest(name, here_path.name):
                kind = "lockfile" if name in LOCKS else "manifest"
                found += [
                    entry(banned, n, kind, str(here_path / name)) for n in manifest_names(here_path / name)
                ]
    return [e for e in found if e]


def cache_dists(banned: Banned, home: Path) -> list[dict[str, str]]:
    """uv's unpacked wheels and wheel dirs, and pip's built-wheel cache (the pip http cache is a scanner)."""
    found: list[dict[str, str] | None] = []
    uv = home / ".cache" / "uv"
    for wheels in uv.glob("wheels-v*/*/*"):
        found.append(entry(banned, wheels.name, "uv-cache", str(wheels)))
    for archive in (uv / "archive-v0").glob("*"):
        try:
            names = os.listdir(archive)
        except OSError:
            continue
        for item in names:
            if m := DIST_INFO.match(item):
                found.append(entry(banned, m["name"], "uv-cache", str(archive / item), m["version"]))
    for here, _dirs, files in os.walk(home / ".cache" / "pip" / "wheels"):
        found += [
            entry(banned, f.split("-")[0], "pip-cache", str(Path(here, f)))
            for f in files
            if f.endswith(".whl")
        ]
    return [e for e in found if e]


def item_hits(banned: Banned, items: list[Item]) -> list[dict[str, str]]:
    """Scanned packages (pacman, pip caches, tools) whose name the list bans; exempt names never match."""
    out = []
    for item in items:
        if item.source in PACKAGE_SOURCES and (rule := hit(banned, item.name)):
            out.append(
                {
                    "name": item.name,
                    "rule": rule,
                    "kind": f"item:{item.source}",
                    "where": item.id,
                    "itemId": item.id,
                }
            )
    return out


def find_present(banned: Banned, home: Path, items: list[Item]) -> list[dict[str, str]]:
    """Every banned package found on the machine, sorted and without repeats."""
    roots = [
        home / "src",
        home / ".local/share/pipx/venvs",
        home / ".local/share/uv/tools",
        home / ".virtualenvs",
    ]
    found = item_hits(banned, items)
    for root in roots:
        if root.is_dir():
            found += walk_tree(banned, root)
    found += cache_dists(banned, home)
    unique = {(e["name"], e["kind"], e["where"]): e for e in found}
    return [unique[k] for k in sorted(unique)]
