"""Read pacman's local database (/var/lib/pacman/local) for the drop-safety score.

One pass over every package's `desc` and `files`: install date, groups, hard and optional
dependencies, what it provides, and the files that tell how it gets used (executables in
/usr/bin, .desktop launchers, systemd units, shared libraries). An entry with an empty or
broken `desc` is skipped; pacman's own view of it stays in scan_pacman."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

LOCAL_DB = Path("/var/lib/pacman/local")
# A dependency string's name: `foo>=1.2: why` -> `foo`.
DEP_NAME = re.compile(r"^([^<>=:\s]+)")
UNIT_DIRS = ("usr/lib/systemd/system/", "usr/lib/systemd/user/")
DESKTOP_DIR = "usr/share/applications/"


@dataclass
class Package:
    """What the drop-safety score needs to know about one installed package."""

    name: str
    installed: int = 0
    groups: list[str] = field(default_factory=list)
    depends: list[str] = field(default_factory=list)
    optdepends: list[str] = field(default_factory=list)
    provides: list[str] = field(default_factory=list)
    bins: list[str] = field(default_factory=list)
    desktops: list[str] = field(default_factory=list)
    units: list[str] = field(default_factory=list)
    libs: list[str] = field(default_factory=list)


def _sections(text: str) -> dict[str, list[str]]:
    """`%KEY%` blocks of a desc/files file, each a list of its non-empty lines."""
    out: dict[str, list[str]] = {}
    key = ""
    for line in text.splitlines():
        if line.startswith("%") and line.endswith("%") and len(line) > 2:
            key = line.strip("%")
            out[key] = []
        elif key and line:
            out[key].append(line)
    return out


def dep_name(dep: str) -> str:
    """Bare package name of a depends / optdepends / provides entry."""
    match = DEP_NAME.match(dep.strip())
    return match.group(1) if match else dep.strip()


def parse_entry(desc: str, files: str) -> Package | None:
    """One local-db entry; None when `desc` names no package."""
    meta = _sections(desc)
    names = meta.get("NAME", [])
    if not names:
        return None
    paths = _sections(files).get("FILES", [])
    pkg = Package(name=names[0])
    date = meta.get("INSTALLDATE", ["0"])[0]
    pkg.installed = int(date) if date.isdigit() else 0
    pkg.groups = meta.get("GROUPS", [])
    pkg.depends = [dep_name(d) for d in meta.get("DEPENDS", [])]
    pkg.optdepends = [dep_name(d) for d in meta.get("OPTDEPENDS", [])]
    pkg.provides = [dep_name(d) for d in meta.get("PROVIDES", [])]
    for path in paths:
        if path.endswith("/"):
            continue
        base = path.rsplit("/", 1)[-1]
        if path.startswith("usr/bin/"):
            pkg.bins.append(base)
        elif path.startswith(DESKTOP_DIR) and base.endswith(".desktop"):
            pkg.desktops.append(base.removesuffix(".desktop"))
        elif path.startswith(UNIT_DIRS):
            pkg.units.append(base)
        elif path.startswith("usr/lib/") and ".so" in base:
            pkg.libs.append("/" + path)
    return pkg


def read_local_db(root: Path = LOCAL_DB) -> dict[str, Package]:
    """Every readable entry of the local database, by package name."""
    out: dict[str, Package] = {}
    if not root.is_dir():
        return out
    for entry in root.iterdir():
        try:
            desc = (entry / "desc").read_text(errors="replace")
            files = (entry / "files").read_text(errors="replace") if (entry / "files").exists() else ""
        except OSError:
            continue
        pkg = parse_entry(desc, files)
        if pkg is not None:
            out[pkg.name] = pkg
    return out


def providers(packages: dict[str, Package]) -> dict[str, str]:
    """Name or provided name -> the installed package that satisfies it."""
    out: dict[str, str] = {}
    for pkg in packages.values():
        for provided in pkg.provides:
            out.setdefault(provided, pkg.name)
    for name in packages:
        out[name] = name
    return out


def closure(roots: Iterable[str], packages: dict[str, Package]) -> set[str]:
    """The roots and every installed package their hard dependencies pull in."""
    by_name = providers(packages)
    seen: set[str] = set()
    todo = [by_name[r] for r in roots if r in by_name]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        todo.extend(by_name[d] for d in packages[name].depends if d in by_name)
    return seen


def optional_for(packages: dict[str, Package]) -> dict[str, list[str]]:
    """Package -> the installed packages that list it as an optional dependency."""
    by_name = providers(packages)
    out: dict[str, list[str]] = {}
    for pkg in packages.values():
        for dep in pkg.optdepends:
            if dep in by_name:
                out.setdefault(by_name[dep], []).append(pkg.name)
    return out
