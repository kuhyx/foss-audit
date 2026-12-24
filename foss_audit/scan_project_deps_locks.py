"""Pinned versions a ~/src project declares (project-deps): lockfiles and requirements pins.

uv.lock, poetry.lock and Cargo.lock are TOML `[[package]]` tables; the project's
own (editable, virtual, path) packages are skipped. package-lock.json entries carry
npm's `license` field; pnpm-lock.yaml is read line by line from its last YAML
document (pnpm's own packageManagerDependencies come first). What this host would
never install is skipped: npm entries for another platform (`os`/`cpu`/`libc`) or
optional ones, uv.lock packages every dependent reaches only under a non-Linux
marker (`sys_platform == 'win32'`), requirements lines with such a marker.
requirements*.txt counts `==` pins only; a range names no version.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from foss_audit.own_license import license_for_url
from foss_audit.scan_cache_pip_meta import norm

PYPI, NPM, CARGO = "pypi", "npm", "cargo"
LOCKFILES = ("uv.lock", "poetry.lock", "Cargo.lock", "package-lock.json", "pnpm-lock.yaml")
REQUIREMENTS = re.compile(r"^requirements.*\.txt$")
PIN = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*===?\s*([^\s;#,]+)")
# `  'name@1.0.0(peer@2)':`, `  /name@1.0.0:` or `  "@scope/name@1.0.0":` under `packages:`.
PNPM_KEY = re.compile(r"""^  ['"]?/?((?:@[^/@\s'"]+/)?[^@\s'"/(]+)@([^\s'"(:]+)""")
PNPM_VERSION = re.compile(r"""^    version: ['"]?([^\s'"]+)""")
# The same key for a tarball: `  '@kuhyx/ts-config@https://codeload.github.com/...#path:/ts_config(peer@2)':`.
PNPM_URL_KEY = re.compile(r"""^  ['"]?/?((?:@[^/@\s'"]+/)?[^@\s'"/(]+)@(https?://[^\s'"()]+)""")
PLATFORM = ("os", "cpu", "libc")
# A PEP 508 marker that only holds on another OS.
OTHER_OS = re.compile(r"""(sys_platform|platform_system|os_name)\s*==\s*['"](?!linux|Linux|posix)""")
DEP_TABLES = ("dependencies", "optional-dependencies", "dev-dependencies")
LOCAL_UV = ("editable", "virtual", "directory", "path")
LOCAL_POETRY = ("directory", "file")


@dataclass(frozen=True)
class Declared:
    """One pinned package: ecosystem, name, version and the license the lockfile states."""

    eco: str
    name: str
    version: str
    license: str = ""


def is_lockfile(name: str) -> bool:
    return name in LOCKFILES or bool(REQUIREMENTS.match(name))


def eco_of(name: str) -> str:
    """The ecosystem a lockfile or requirements file pins."""
    if name == "Cargo.lock":
        return CARGO
    return NPM if name in ("package-lock.json", "pnpm-lock.yaml") else PYPI


def _edges(entry: dict[str, Any]) -> list[Any]:
    """Every dependency edge of a uv.lock package (main, extras, groups)."""
    edges: list[Any] = []
    for table in DEP_TABLES:
        value = entry.get(table)
        groups = value.values() if isinstance(value, dict) else [value]
        edges += [edge for group in groups if isinstance(group, list) for edge in group]
    return edges


def other_os_only(packages: list[Any]) -> set[str]:
    """uv.lock names every edge to which carries a non-Linux marker."""
    markers: dict[str, list[str]] = {}
    for entry in packages:
        for edge in _edges(entry) if isinstance(entry, dict) else []:
            if isinstance(edge, dict) and isinstance(edge.get("name"), str):
                markers.setdefault(edge["name"], []).append(str(edge.get("marker", "")))
    return {name for name, found in markers.items() if all(OTHER_OS.search(m) for m in found)}


def _local(entry: dict[str, Any], kind: str) -> bool:
    source = entry.get("source")
    if kind == "Cargo.lock":
        return not source
    if not isinstance(source, dict):
        return False
    if kind == "poetry.lock":
        return source.get("type") in LOCAL_POETRY
    return any(key in source for key in LOCAL_UV)


def toml_lock(text: str, kind: str) -> list[Declared]:
    """Registry packages of a uv.lock, poetry.lock or Cargo.lock."""
    eco = CARGO if kind == "Cargo.lock" else PYPI
    packages = tomllib.loads(text).get("package", [])
    elsewhere = other_os_only(packages) if kind == "uv.lock" else set()
    found = []
    for entry in packages:
        if not isinstance(entry, dict) or _local(entry, kind):
            continue
        name, version = entry.get("name"), entry.get("version")
        if isinstance(name, str) and isinstance(version, str) and name not in elsewhere:
            found.append(Declared(eco, norm(name) if eco == PYPI else name, version))
    return found


def never_counted(text: str, kind: str) -> set[str]:
    """Names in a uv.lock or poetry.lock that `toml_lock` leaves out: local packages, other-OS pins."""
    packages = [p for p in tomllib.loads(text).get("package", []) if isinstance(p, dict) and "name" in p]
    elsewhere = other_os_only(packages) if kind == "uv.lock" else set()
    return elsewhere | {str(p["name"]) for p in packages if _local(p, kind)}


def requirements_pins(text: str) -> list[Declared]:
    lines = (line.split("#", 1)[0] for line in text.splitlines())
    return [
        Declared(PYPI, norm(m[1]), m[2])
        for line in lines
        if (m := PIN.match(line)) and not OTHER_OS.search(line)
    ]


def _license(entry: dict[str, Any]) -> str:
    value = entry.get("license")
    return value if isinstance(value, str) else ""


def _v1_tree(deps: object) -> list[Declared]:
    """A lockfileVersion 1 nested `dependencies` tree."""
    if not isinstance(deps, dict):
        return []
    found = []
    for name, spec in deps.items():
        if isinstance(spec, dict):
            if isinstance(spec.get("version"), str) and not spec.get("bundled"):
                found.append(Declared(NPM, name, spec["version"], _license(spec)))
            found += _v1_tree(spec.get("dependencies"))
    return found


def package_lock(text: str) -> list[Declared]:
    """package-lock.json `packages` (v2/v3) or the v1 tree; links and platform-only entries skipped."""
    doc = json.loads(text)
    if not isinstance(doc, dict):
        return []
    packages = doc.get("packages")
    found = []
    for key, entry in (packages if isinstance(packages, dict) else {}).items():
        if "node_modules/" not in key or not isinstance(entry, dict) or entry.get("link"):
            continue
        if any(entry.get(k) for k in (*PLATFORM, "optional")) or not isinstance(entry.get("version"), str):
            continue
        found.append(Declared(NPM, key.rpartition("node_modules/")[2], entry["version"], _license(entry)))
    return found or _v1_tree(doc.get("dependencies"))


def pnpm_lock(text: str) -> list[Declared]:
    """`packages:` keys of the last YAML document, minus platform-only and optional ones.

    A key's indented block is checked for `os:`/`cpu:`/`libc:` (in `packages:`)
    and `optional: true` (in `snapshots:`). A tarball key holds a URL, not a version:
    its `version:` line has it, and kuhy's own tarballs get the license of their checkout."""
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line.rstrip() == "---"]
    lines = lines[starts[-1] + 1 :] if starts else lines
    found: dict[Declared, bool] = {}
    section = ""
    current: Declared | None = None
    tarball: tuple[str, str] | None = None
    for line in lines:
        if line and not line[0].isspace():
            section, current = line.strip(), None
        elif section in ("packages:", "snapshots:") and (m := PNPM_URL_KEY.match(line)):
            # Counted once its version is read below; its snapshot repeats it without one.
            current, tarball = None, (m[1], m[2]) if section == "packages:" else None
        elif tarball is not None and (v := PNPM_VERSION.match(line)):
            current = Declared(NPM, tarball[0], v[1], license_for_url(tarball[1]))
            found.setdefault(current, True)
            tarball = None
        elif section in ("packages:", "snapshots:") and (m := PNPM_KEY.match(line)):
            current, tarball = Declared(NPM, m[1], m[2]), None
            found.setdefault(current, section == "packages:")
        elif current is not None and line.startswith("    "):
            key, _, value = line.strip().partition(":")
            if key in PLATFORM or (key == "optional" and value.strip() == "true"):
                found[current] = False
    return [pin for pin, keep in found.items() if keep]


def declared_in(path: Path) -> list[Declared]:
    """Pinned packages of one lockfile or requirements file; an unreadable or broken one names none."""
    try:
        text = path.read_text(errors="replace")
        if path.name == "package-lock.json":
            return package_lock(text)
        if path.name == "pnpm-lock.yaml":
            return pnpm_lock(text)
        if path.name.endswith(".lock"):
            return toml_lock(text, path.name)
        return requirements_pins(text)
    except OSError, ValueError:
        return []
