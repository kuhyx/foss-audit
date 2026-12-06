"""Shared by bun-cache and yarn-cache: npm packages kept as unpacked dirs or zips.

Each cached copy is read with npm-cache's license logic (scan_cache_npm_manifest:
package.json field, LICENSE file, README section, upstream), memoised by the
size and mtime of its package.json or zip, and in parallel (a cold read of
5000 yarn zips is I/O bound). Copies of one name@version merge into one
version (scan_cache_npm.merge); the remove command deletes every copy.
`requiredBy` lists the ~/src projects whose yarn.lock or bun.lock names the package.
"""

from __future__ import annotations

import json
import os
import re
import zipfile
import zlib
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from foss_audit import cache_common, memo, progress
from foss_audit.cache_common import project_files, project_of, to_items
from foss_audit.model import Item, Source
from foss_audit.remove_cmd import removing, shell_path
from foss_audit.scan_cache_npm import merge
from foss_audit.scan_cache_npm_manifest import Files, Found, found, unreadable
from foss_audit.scan_cache_npm_memo import memoised
from foss_audit.scan_cache_npm_pnpm import TEXT_LIMIT, file_reader

LOCKFILES = ("yarn.lock", "bun.lock")
# A yarn.lock entry key at column 0 (v1 and berry): `acorn@^8.0.0, "@babel/core@npm:^7.0.0":`.
YARN_SPEC = re.compile(r'^"?((?:@[^/@\s"]+/)?[^@\s",]+)@')
# A bun.lock `packages` entry: `    "key": ["name@version", ...` (the key may be a nested path).
BUN_ENTRY = re.compile(r'^ {4}"[^"]+": \["((?:@[^/@"]+/)?[^@"]+)@', re.MULTILINE)
# The package's own manifest in a yarn berry zip (not a nested node_modules one).
ZIP_MANIFEST = re.compile(r"^node_modules/((?:@[^/]+/)?[^/@][^/]*)/package\.json$")
READ_WORKERS = 16
SRC = cache_common.SRC
READ_ERRORS = (OSError, ValueError, EOFError, KeyError, zipfile.BadZipFile, zlib.error)


@dataclass(frozen=True)
class Copy:
    """One cached copy of a package: its memo key, the path `rm` deletes, and its reader."""

    key: str
    path: Path
    read: Callable[[], Found | None]


def dir_entries(path: Path) -> list[os.DirEntry[str]]:
    """The entries of `path` by name; none when it is missing or unreadable."""
    try:
        with os.scandir(path) as entries:
            return sorted(entries, key=lambda e: e.name)
    except OSError:
        return []


def node_packages(modules: Path) -> list[tuple[str, Path]]:
    """(name, dir) of each top-level and @scoped package in a node_modules dir."""
    found: list[tuple[str, Path]] = []
    for entry in dir_entries(modules):
        if entry.name.startswith("@"):
            found += [(f"{entry.name}/{e.name}", Path(e.path)) for e in dir_entries(Path(entry.path))]
        elif not entry.name.startswith("."):
            found.append((entry.name, Path(entry.path)))
    return found


def yarn_lock_names(text: str) -> set[str]:
    """Package names in a yarn.lock (v1 or berry)."""
    names: set[str] = set()
    for line in text.splitlines():
        key = line.rstrip()
        if not key or key[0] in " #" or not key.endswith(":"):
            continue
        names |= {m[1] for spec in key[:-1].split(",") if (m := YARN_SPEC.match(spec.strip()))}
    return names


def bun_lock_names(text: str) -> set[str]:
    """Package names in a text bun.lock."""
    return set(BUN_ENTRY.findall(text))


def lock_users(root: Path) -> dict[str, set[str]]:
    """Package name -> the projects under `root` whose yarn.lock or bun.lock names it."""
    users: dict[str, set[str]] = {}
    for path in project_files(LOCKFILES, root):
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        names = bun_lock_names(text) if path.name == "bun.lock" else yarn_lock_names(text)
        for name in names:
            users.setdefault(name, set()).add(project_of(path, root))
    return users


def dir_found(pkg: Path, name: str, version: str, where: str) -> Found:
    """The Found for an unpacked package dir; `name`/`version` fill gaps in its package.json."""
    try:
        data = json.loads((pkg / "package.json").read_bytes())
        with os.scandir(pkg) as entries:
            files: Files = {
                e.name: file_reader(Path(e.path)) for e in entries if e.is_file() and e.name != "package.json"
            }
    except READ_ERRORS as exc:
        return unreadable(name, version, where, f"{type(exc).__name__}: {exc}")
    return found(data if isinstance(data, dict) else {}, files, name, version, where)


def _member(archive: zipfile.ZipFile, member: str) -> str:
    with archive.open(member) as stream:
        return stream.read(TEXT_LIMIT).decode(errors="replace")


def zip_found(path: Path, name: str, version: str, where: str) -> Found:
    """The Found for a yarn berry zip: only its central directory, package.json and the
    top-level files the license logic asks for are read."""
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.namelist()
            manifest = next((m for m in members if ZIP_MANIFEST.match(m)), None)
            if manifest is None:
                return unreadable(name, version, where, "zip has no node_modules/<name>/package.json")
            data = json.loads(archive.read(manifest))
            prefix = manifest.removesuffix("package.json")
            top = [m for m in members if m.startswith(prefix) and "/" not in m[len(prefix) :]]
            files: Files = {
                m[len(prefix) :]: partial(_member, archive, m) for m in top if m not in {prefix, manifest}
            }
            return found(data if isinstance(data, dict) else {}, files, name, version, where)
    except READ_ERRORS as exc:
        return unreadable(name, version, where, f"{type(exc).__name__}: {exc}")


def read_copies(source: Source, copies: list[Copy], store: memo.Memo) -> list[tuple[Found, Path]]:
    """Every copy's Found (memoised), read in parallel, paired with its path."""
    counter = progress.counter(source)
    counter.add_total(len(copies))

    def one(copy: Copy) -> Found | None:
        result = memoised(store, copy.key, copy.read)
        counter.advance()
        return result

    with ThreadPoolExecutor(READ_WORKERS) as pool:
        results = list(pool.map(one, copies))
    return [(f, c.path) for f, c in zip(results, copies, strict=True) if f is not None]


def cache_items(
    source: Source, readings: Iterable[tuple[Found, Path]], home: Path, extra: dict[str, Path] | None = None
) -> list[Item]:
    """One Item per package name; its remove command deletes every cached copy (plus `extra[name]`)."""
    pairs = list(readings)
    paths: dict[str, set[Path]] = {}
    for reading, path in pairs:
        paths.setdefault(reading.name, set()).add(path)
    for name, path in (extra or {}).items():
        paths.setdefault(name, set()).add(path)
    items = to_items(source, merge(f for f, _ in pairs), lock_users(SRC))
    for item in items:
        targets = " ".join(shell_path(p, home) for p in sorted(paths[item.name]))
        via = f"cache only: {', '.join(item.requiredBy)} install it again" if item.requiredBy else ""
        removing(item, f"rm -rf {targets}", via)
    return items
