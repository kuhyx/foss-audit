"""Scan yarn's global caches: v1 (~/.cache/yarn/v*) and berry (~/.yarn/berry/cache).

yarn v1 keeps each tarball unpacked as `npm-<name>-<version>-<sha1>-integrity/node_modules/<name>/`;
berry keeps one zip per package, `<ident>-npm-<version>-<hash>-<cacheKey>.zip` (a patched or
git package says `patch`/`https`/... instead of `npm-<version>`), with the package under
`node_modules/<name>/` inside. Both are read like npm-cache (scan_cache_js); a zip is opened
for its central directory, package.json and, when asked, a LICENSE member only, and every
reading is memoized by the package.json's or zip's size and mtime. One Item per package name;
the remove command deletes each copy's v1 dir or zip.
"""

from __future__ import annotations

import os
import re
from functools import partial
from pathlib import Path

from foss_audit import memo
from foss_audit.model import Item, Source
from foss_audit.scan_cache_js import Copy, cache_items, dir_found, read_copies, zip_found

SOURCE: Source = "yarn-cache"
HOME = Path.home()
YARN_V1 = HOME / ".cache/yarn"
BERRY = HOME / ".yarn/berry/cache"
WHERE_V1 = "yarn v1 cache"
WHERE_BERRY = "yarn berry cache zip"
# `npm-<name with / as ->-<version>-<sha1>[-integrity]`
V1_DIR = re.compile(r"^npm-(?P<rest>.+)-[0-9a-f]{40}(?:-integrity)?$")
# `<ident>-npm-<version>-<hash>-<cacheKey>.zip`; any other protocol leaves the version to package.json.
BERRY_FILE = re.compile(r"^(?P<ident>.+?)-(?:npm-(?P<version>.+)|[a-z]+)-[0-9a-f]{10}-\w+\.zip$")


def _entries(path: Path) -> list[os.DirEntry[str]]:
    try:
        with os.scandir(path) as entries:
            return sorted(entries, key=lambda e: e.name)
    except OSError:
        return []


def _packages(modules: Path) -> list[tuple[str, Path]]:
    """(name, dir) of each top-level and @scoped package in a node_modules dir."""
    found: list[tuple[str, Path]] = []
    for entry in _entries(modules):
        if entry.name.startswith("@"):
            found += [(f"{entry.name}/{e.name}", Path(e.path)) for e in _entries(Path(entry.path))]
        elif not entry.name.startswith("."):
            found.append((entry.name, Path(entry.path)))
    return found


def v1_copies(root: Path) -> list[Copy]:
    """Each package in each `v*/npm-*` dir; its version comes from the dir name."""
    copies: list[Copy] = []
    for cache in (e for e in _entries(root) if e.name.startswith("v")):
        for entry in _entries(Path(cache.path)):
            hit = V1_DIR.match(entry.name)
            if hit is None:
                continue
            for name, pkg in _packages(Path(entry.path) / "node_modules"):
                version = hit["rest"].removeprefix(name.replace("/", "-") + "-")
                key = f"yarn1|{memo.stat_key(pkg / 'package.json')}"
                copies.append(Copy(key, Path(entry.path), partial(dir_found, pkg, name, version, WHERE_V1)))
    return copies


def berry_copies(root: Path) -> list[Copy]:
    """Each berry cache zip; the file name only fills gaps in the zip's package.json."""
    copies: list[Copy] = []
    for entry in _entries(root):
        hit = BERRY_FILE.match(entry.name)
        if hit is None:
            continue
        path = Path(entry.path)
        key = f"berry|{memo.stat_key(path)}"
        read = partial(zip_found, path, hit["ident"], hit["version"] or "", WHERE_BERRY)
        copies.append(Copy(key, path, read))
    return copies


def scan_yarn_cache() -> list[Item]:
    """Every package in yarn v1's and berry's global caches, each with an `rm -rf` of its copies."""
    store = memo.Memo.for_source(SOURCE)
    readings = read_copies(SOURCE, [*v1_copies(YARN_V1), *berry_copies(BERRY)], store)
    store.save()
    return cache_items(SOURCE, readings, HOME)
