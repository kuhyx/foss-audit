"""Keeps the ids of a table selection in a file, for a prompt too short to name them all."""

from __future__ import annotations

import hashlib
import os
import threading
from pathlib import Path

# Not ~/.cache: a todo note may wait for weeks, and a cleaned cache would lose its items.
SELECTIONS = Path.home() / ".local/share/foss-audit/selections"


def save_selection(ids: list[str]) -> str:
    """Write `ids`, one per line in their order, and return the path; the same ids share one file."""
    if any("\n" in item_id for item_id in ids):
        raise ValueError("an id holds a line break")
    text = "".join(f"{item_id}\n" for item_id in ids)
    path = SELECTIONS / f"{hashlib.sha256(text.encode()).hexdigest()[:16]}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text)
    os.replace(tmp, path)
    return str(path)
