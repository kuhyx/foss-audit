"""Which installed packages the AUR builds need, for the drop-safety score.

A build tool such as meson, mold or gperf never shows up in zsh history: makepkg runs it when
an AUR package is built or upgraded. The AUR helper keeps every clone it built (yay in
~/.cache/yay, paru in ~/.cache/paru/clone), each with a `.SRCINFO`. The `makedepends` and
`checkdepends` of every clone whose package is still installed name the tools to keep."""

from __future__ import annotations

from pathlib import Path

from foss_audit.drop_pacman_db import Package, dep_name, providers

HOME = Path.home()
CLONE_ROOTS = (HOME / ".cache/yay", HOME / ".cache/paru/clone")
BUILD_KEYS = ("makedepends", "checkdepends")


def parse_srcinfo(text: str) -> tuple[list[str], list[str]]:
    """(pkgnames, build-only dependency names) of one `.SRCINFO`."""
    names: list[str] = []
    deps: list[str] = []
    for raw in text.splitlines():
        key, sep, value = raw.strip().partition(" = ")
        if not sep:
            continue
        if key == "pkgname":
            names.append(value.strip())
        elif key.split("_", 1)[0] in BUILD_KEYS:
            deps.append(dep_name(value))
    return names, deps


def build_deps(packages: dict[str, Package], roots: tuple[Path, ...] = CLONE_ROOTS) -> dict[str, list[str]]:
    """Installed package -> the installed AUR packages whose build needs it."""
    by_name = providers(packages)
    out: dict[str, list[str]] = {}
    for root in roots:
        if not root.is_dir():
            continue
        for srcinfo in sorted(root.glob("*/.SRCINFO")):
            try:
                names, deps = parse_srcinfo(srcinfo.read_text(errors="replace"))
            except OSError:
                continue
            built = next((n for n in names if n in packages), None)
            if built is None:
                continue
            for dep in deps:
                tool = by_name.get(dep)
                if tool is not None and tool != built and built not in out.get(tool, []):
                    out.setdefault(tool, []).append(built)
    return out
