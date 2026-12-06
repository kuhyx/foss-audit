"""Scan bun's global install cache (~/.bun/install/cache): one Item per npm package name.

Each version is an unpacked `<name>@<version>@@@<n>` dir (`@scope/<name>@...` for
scoped ones) holding the package's own package.json and LICENSE; a `<name>/` dir
beside it only holds symlinks to those. Licenses are read as for npm-cache
(scan_cache_js); the remove command deletes the version dirs and the symlink dir.
"""

from __future__ import annotations

import os
import re
from functools import partial
from pathlib import Path

from foss_audit import memo
from foss_audit.model import Item, Source
from foss_audit.scan_cache_js import Copy, cache_items, dir_found, read_copies
from foss_audit.scan_cache_npm_manifest import Found

SOURCE: Source = "bun-cache"
HOME = Path.home()
BUN = HOME / ".bun/install/cache"
WHERE = "bun install cache"
# `<name>@<version>@@@<n>`: the name holds no "@" (a scope is the parent dir).
ENTRY = re.compile(r"^(?P<name>[^@]+)@(?P<version>.+)@@@\d+$")


def _scan_dir(path: Path) -> list[os.DirEntry[str]]:
    try:
        with os.scandir(path) as entries:
            return sorted(entries, key=lambda e: e.name)
    except OSError:
        return []


def copies(root: Path) -> list[Copy]:
    """Every `<name>@<version>@@@<n>` dir under `root` and its `@scope` dirs."""
    found: list[Copy] = []
    top = _scan_dir(root)
    scopes = [Path(e.path) for e in top if e.name.startswith("@") and e.is_dir(follow_symlinks=False)]
    for parent, entries in [(root, top), *((s, _scan_dir(s)) for s in scopes)]:
        scope = f"{parent.name}/" if parent != root else ""
        for entry in entries:
            hit = ENTRY.match(entry.name)
            if hit is None or not entry.is_dir(follow_symlinks=False):
                continue
            pkg = Path(entry.path)
            name = scope + hit["name"]
            key = f"bun|{memo.stat_key(pkg / 'package.json')}"
            found.append(Copy(key, pkg, partial(dir_found, pkg, name, hit["version"], WHERE)))
    return found


def scan_bun_cache() -> list[Item]:
    """Every package version bun keeps in its install cache, each with an `rm -rf` of its dirs."""
    store = memo.Memo.for_source(SOURCE)
    readings = read_copies(SOURCE, copies(BUN), store)
    store.save()
    return cache_items(SOURCE, readings, HOME, link_dirs(readings))


def link_dirs(readings: list[tuple[Found, Path]]) -> dict[str, Path]:
    """Package name -> its `<name>/` symlink dir, named after the listed version dir
    (never after the untrusted package.json name)."""
    links: dict[str, Path] = {}
    for reading, path in readings:
        hit = ENTRY.match(path.name)
        link = path.parent / hit["name"] if hit else None
        if link is not None and link.is_dir() and not link.is_symlink():
            links[reading.name] = link
    return links
