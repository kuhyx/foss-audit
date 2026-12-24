"""Scan ~/sdk/aur: AUR build directories (a PKGBUILD plus its downloaded sources and built pkg/).

The license is the PKGBUILD's `license=(...)` array, read as text (the PKGBUILD
is never run). Only directories whose license is non-free or unrecognised
("custom", "unknown", a LicenseRef) become items: the packages these build are
already listed with their license by the `aur` source once installed, so a
free build directory would only repeat them. data/curated/ settles the
"custom" ones by the directory name.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path
from typing import Final

from foss_audit.licenses import classify_spdx
from foss_audit.model import Item
from foss_audit.scan_userapp import rm_rf

SOURCE: Final = "aur-build"
HOME = Path.home()
LICENSE_START = re.compile(r"^[ \t]*license=", re.MULTILINE)
PKGVER = re.compile(r"^[ \t]*pkgver=([^\s#$`]+)[ \t]*(?:#.*)?$", re.MULTILINE)

URL = re.compile(r"""^[ \t]*url=(["']?)(\w+://[^\s"'$`]+)\1[ \t]*(?:#.*)?$""", re.MULTILINE)


def license_words(pkgbuild: str) -> list[str] | None:
    """The words of the `license=` array or scalar; None when there is none or it does not parse."""
    start = LICENSE_START.search(pkgbuild)
    if start is None:
        return None
    rest = pkgbuild[start.end() :]
    try:
        if not rest.startswith("("):
            return shlex.split(rest.split("\n", 1)[0], comments=True)
        lexer = shlex.shlex(rest[1:], posix=True, punctuation_chars="()")
        lexer.whitespace_split = True
        words: list[str] = []
        for word in iter(lexer.get_token, ")"):
            if word is None:
                return None
            words.append(word)
    except ValueError:  # an unclosed quote
        return None
    return words


def version(pkgbuild: str) -> str | None:
    """The literal `pkgver=` value; None when it is computed (`$...`) or missing."""
    found = PKGVER.search(pkgbuild)
    return found.group(1).strip("'\"") if found else None


def homepage(pkgbuild: str) -> str | None:
    """The literal `url=` value; None when it is computed (`$...`) or missing."""
    found = URL.search(pkgbuild)
    return found.group(2) if found else None


def build_item(where: Path) -> Item | None:
    """The item for one build dir, or None when its PKGBUILD names only free licenses."""
    text = (where / "PKGBUILD").read_text(errors="replace")
    words = license_words(text)
    expr = " ".join(words or [])
    verdict, reason = classify_spdx(where.name, expr)
    if verdict == "foss":
        return None
    if words is None:
        reason = "no license= line readable in the PKGBUILD"
    return Item(
        name=where.name,
        source=SOURCE,
        verdict=verdict,
        version=version(text),
        license=expr,
        reason=reason,
        url=homepage(text),
        note=f"AUR build dir ~/{where.relative_to(HOME)}",
        removeCommand=rm_rf(where),
    )


def scan_aur_build() -> list[Item]:
    """One item per ~/sdk/aur/<pkg> build dir whose PKGBUILD license is non-free or unrecognised."""
    root = HOME / "sdk/aur"
    dirs = sorted(p.parent for p in root.glob("*/PKGBUILD") if p.is_file())
    return [item for where in dirs if (item := build_item(where)) is not None]
