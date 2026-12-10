"""Which package names the scan already counts, per ecosystem (the item cap's "is this new?").

An install that only fetches names the scan already shows (a cached wheel, a package pinned in some
~/src lockfile, an installed pacman package) adds no item, so the cap lets it through. Names are
compared by `key`: PEP 503 for PyPI, `_` = `-` for crates, lower case everywhere, and the
` [npm]`/` [base]` clash suffix the scanners add dropped."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from foss_audit.model import Item

PACMAN, PYPI, NPM, CARGO = "pacman", "pypi", "npm", "cargo"
SOURCE_ECO = {
    "pacman": PACMAN,
    "aur": PACMAN,
    "aur-build": PACMAN,
    "pip-user": PYPI,
    "pipx": PYPI,
    "uv-tool": PYPI,
    "pip-cache": PYPI,
    "pre-commit-cache": PYPI,
    "npm-global": NPM,
    "npm-system": NPM,
    "npm-cache": NPM,
    "bun-cache": NPM,
    "yarn-cache": NPM,
    "cargo": CARGO,
    "cargo-cache": CARGO,
}
SUFFIX = re.compile(r" \[[^\]]*\]$")


@dataclass(frozen=True)
class Want:
    """What one call fetches: package names in one ecosystem, and how to resolve the new ones.

    `specs` maps a name's key to what the resolver gets instead of the bare name (`flask[async]>=3`,
    `vite@^5`, `ripgrep@=14.1.0`); `flags` go to the resolving tool as they are (`--python 3.12`,
    `--features pcre2`); `locked` keys come from a lockfile, which pins every dependency already."""

    eco: str
    names: tuple[str, ...]
    specs: Mapping[str, str] = field(default_factory=dict, compare=False, hash=False)
    flags: tuple[str, ...] = field(default=(), compare=False)
    locked: frozenset[str] = field(default=frozenset(), compare=False)


def key(eco: str, name: str) -> str:
    """The form two spellings of one package share."""
    bare = SUFFIX.sub("", name).strip().lower()
    if eco == PYPI:
        return re.sub(r"[-_.]+", "-", bare)
    return bare.replace("_", "-") if eco == CARGO else bare


def eco_of(item: Item) -> str:
    """The ecosystem of a scanned item, "" for the ones no package manager installs by name."""
    if item.source == "project-deps":
        from foss_audit.fold import ecosystem  # noqa: PLC0415 - fold pulls the license tables; shims never call this

        return ecosystem(item)
    return SOURCE_ECO.get(item.source, "")


def known(items: Iterable[Item]) -> dict[str, list[str]]:
    """eco -> sorted keys of every counted name in it."""
    found: dict[str, set[str]] = {}
    for item in items:
        if eco := eco_of(item):
            found.setdefault(eco, set()).add(key(eco, item.name))
    return {eco: sorted(names) for eco, names in sorted(found.items())}
