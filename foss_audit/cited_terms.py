"""Native binaries that name their own proprietary terms (claude's binary says
it is "a Beta product per Anthropic's Commercial Terms of Service")."""

from __future__ import annotations

import os
from pathlib import Path

from foss_audit.model import Item

# Proprietary terms a native binary names itself (claude: "... a Beta product
# per Anthropic's Commercial Terms of Service"); first match wins.
CITED_TERMS = ((b"Anthropic's Commercial Terms", "LicenseRef-Anthropic-Commercial-Terms"),)


def is_elf(path: Path) -> bool:
    with path.open("rb") as fh:
        return fh.read(4) == b"\x7fELF"


CHUNK = 1 << 20
OVERLAP = max(len(marker) for marker, _ in CITED_TERMS) - 1


def cited_terms(path: Path) -> str:
    """LicenseRef of the terms an ELF binary cites, "" when it names none.

    Read in 1 MB chunks (with an overlap so a marker on a seam is found), and each read
    chunk is dropped from the page cache: the claude binary is ~290 MB, and a whole read
    or an mmap kept all of it in memory (the cap timer's scan peaked past 2 GB)."""
    if not is_elf(path):
        return ""
    tail = b""
    with path.open("rb") as fh:
        while chunk := fh.read(CHUNK):
            data = tail + chunk
            found = next((ref for marker, ref in CITED_TERMS if marker in data), "")
            os.posix_fadvise(fh.fileno(), 0, fh.tell(), os.POSIX_FADV_DONTNEED)
            if found:
                return found
            tail = data[-OVERLAP:]
    return ""


def cited_item(name: str, target: Path, link: str) -> Item | None:
    """A nonfree ~/.local/bin binary licensed by the terms it cites, else None."""
    terms = cited_terms(target) if target.is_file() else ""
    if not terms:
        return None
    return Item(
        name=name,
        source="local-bin",
        verdict="nonfree",
        license=terms,
        reason=f"{link}; binary cites {terms.removeprefix('LicenseRef-')}",
    )
