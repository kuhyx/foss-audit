"""Scan ~/.local/opt: per-user tarball installs (the /opt of a home directory).

Each directory is one item; a directory holding only directories (a vendor or
suite folder such as wiki-kb-tools/) yields one item per child instead. The
license is the LICENSE/COPYING file shipped at the top of the install; release
archives rarely ship one, so the item is otherwise non-free until data/curated/
names the upstream license.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Final

from foss_audit.model import Item
from foss_audit.scan_userapp import licensed, rm_rf

SOURCE: Final = "local-opt"
HOME = Path.home()


def installs(root: Path) -> list[Path]:
    """The install dirs under `root`: its children, a files-less child replaced by its own children."""
    found: list[Path] = []
    for top in sorted(p for p in root.glob("*") if p.is_dir()):
        kids = sorted(top.iterdir())
        if kids and all(k.is_dir() for k in kids):
            found += kids
        else:
            found.append(top)
    return found


def scan_local_opt() -> list[Item]:
    """One item per ~/.local/opt install, licensed by its LICENSE file when it ships one."""
    root = HOME / ".local/opt"
    items = []
    for where in installs(root):
        name = where.relative_to(root).as_posix()
        item = licensed(name, where, where, removeCommand=rm_rf(where))
        items.append(dataclasses.replace(item, source=SOURCE))
    return items
