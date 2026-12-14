"""Which program names kuhy's configs and scripts mention, for the drop-safety score.

A program named in ~/.config, a shell rc file, a ~/.local/bin script or a ~/src script,
unit, launcher, Makefile or PKGBUILD, or in Claude Code's config (MCP servers, hooks), may run
from there, so it is less safe to drop.
Chromium/Electron profile dirs (huge, no commands) and big or binary files are skipped."""

from __future__ import annotations

import os
import re
from pathlib import Path

HOME = Path.home()
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*")
RC_FILES = (".zshrc", ".zprofile", ".zshenv", ".bashrc", ".bash_profile", ".profile", ".xinitrc", ".xprofile")
# Claude Code's MCP servers and hooks run tools (uv / pipx MCP servers) that zsh never sees.
CLAUDE_FILES = (".claude.json", ".claude/settings.json")
SRC_SUFFIXES = (".sh", ".bash", ".zsh", ".service", ".timer", ".desktop", ".conf")
SRC_NAMES = frozenset({"Makefile", "PKGBUILD", "justfile", "Justfile"})
SKIP_DIRS = frozenset({
    "node_modules", ".git", ".venv", "venv", "__pycache__", "build", "dist", ".dart_tool", ".gradle",
    "target", "worktrees", ".mypy_cache", ".pytest_cache", ".ruff_cache", "site-packages",
})  # fmt: skip
# Any of these in a dir marks a Chromium/Electron profile: no commands, thousands of files.
PROFILE_MARKERS = ("Local State", "Cookies", "GPUCache", "Code Cache", "blob_storage")
MAX_FILE = 128 * 1024
# Backups and editor leftovers repeat an old config; the live file is the evidence.
BACKUP_ENDINGS = ("~", ".orig", ".old", ".swp", ".rej")
CONFIG_DEPTH = 3
SRC_DEPTH = 6
BYTE_BUDGET = 40 * 1024 * 1024
# Paths kept per token: the first may be the program's own state (~/.config/<app>/...).
MENTION_PATHS = 4


def _is_profile(folder: str, names: list[str]) -> bool:
    return any(m in names for m in PROFILE_MARKERS) or os.path.exists(
        os.path.join(folder, "Default", "Preferences")
    )


def _files(root: Path, depth: int, wanted: tuple[tuple[str, ...], frozenset[str]] | None) -> list[str]:
    out: list[str] = []
    base = str(root)
    for folder, dirs, files in os.walk(base):
        level = folder[len(base) :].count(os.sep)
        if _is_profile(folder, dirs + files):
            dirs[:] = []
            continue
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS] if level < depth else []
        for name in files:
            if name.endswith(BACKUP_ENDINGS) or ".bak" in name:
                continue
            if wanted is None or name.endswith(wanted[0]) or name in wanted[1]:
                out.append(os.path.join(folder, name))
    return out


def sources(home: Path = HOME) -> list[str]:
    """Every file the reference scan reads, configs first."""
    paths = [str(home / rc) for rc in (*RC_FILES, *CLAUDE_FILES) if (home / rc).is_file()]
    paths += _files(home / ".config", CONFIG_DEPTH, None)
    paths += _files(home / ".local/bin", 0, None)
    paths += _files(home / "src", SRC_DEPTH, (SRC_SUFFIXES, SRC_NAMES))
    return paths


def mentions(paths: list[str], budget: int = BYTE_BUDGET) -> dict[str, list[str]]:
    """Token -> the first MENTION_PATHS files (with ~ for home) that contain it."""
    out: dict[str, list[str]] = {}
    home = str(HOME)
    for path in paths:
        try:
            size = os.path.getsize(path)
            if size > MAX_FILE or size > budget:
                continue
            with open(path, "rb") as handle:
                data = handle.read()
        except OSError:
            continue
        if b"\0" in data[:1024]:
            continue
        budget -= size
        shown = "~" + path[len(home) :] if path.startswith(home) else path
        for token in set(TOKEN.findall(data.decode("utf-8", errors="replace"))):
            found = out.setdefault(token, [])
            if len(found) < MENTION_PATHS:
                found.append(shown)
    return out
