"""Read data/curated/: hand-verified data split into small JSON files, merged in filename order.

Every `*.json` in the directory is read in sorted filename order and merged by top-level
key, as if it were one file. A top-level object continues key by key in file order, so
the glob maps (`verdicts`, `alternatives`, first match wins) keep their order across
files; the same glob in two files is an error, not a silent override. In the record
sections (`banned`, `ranking`) a field may continue in a later file too: a list extends
(`ranking.fit`), an object gains keys (`ranking.reasons`). A plain file path also works,
which tests and `--curated FILE` callers use.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

CURATED_DIR = Path(__file__).resolve().parent.parent / "data" / "curated"


def files(path: Path) -> list[Path]:
    """The JSON files that make up `path`, in merge order."""
    return sorted(path.glob("*.json")) if path.is_dir() else [path]


# Sections whose keys are fields rather than globs: one field may span several files.
RECORDS = frozenset({"banned", "ranking"})


def merge_into(into: dict[str, Any], part: dict[str, Any], where: str) -> None:
    """Add one file's top-level keys; raise ValueError on a repeated key."""
    for key, value in part.items():
        if key not in into:
            into[key] = value
        elif isinstance(into[key], dict) and isinstance(value, dict):
            for sub, inner in value.items():
                into[key][sub] = continued(into[key], sub, inner, key in RECORDS, f"{where}: {key}")
        elif isinstance(into[key], list) and isinstance(value, list):
            into[key].extend(value)
        else:
            raise ValueError(f"{where}: {key} is already set by an earlier file")


def continued(section: dict[str, Any], sub: str, value: Any, record: bool, where: str) -> Any:
    """`value` for section[sub], extended by an earlier file's list or object when allowed."""
    if sub not in section:
        return value
    old = section[sub]
    if record and isinstance(old, list) and isinstance(value, list):
        return [*old, *value]
    if record and isinstance(old, dict) and isinstance(value, dict) and not old.keys() & value.keys():
        return {**old, **value}
    raise ValueError(f"{where}.{sub} is already set by an earlier file")


def load(path: Path = CURATED_DIR) -> dict[str, Any]:
    """The merged curated data; OSError / ValueError when a file is missing or broken."""
    merged: dict[str, Any] = {}
    for one in files(path):
        part = json.loads(one.read_text())
        if not isinstance(part, dict):
            raise ValueError(f"{one}: top level is not an object")
        merge_into(merged, part, str(one))
    return merged


def file_with(path: Path, key: str) -> Path:
    """The file that holds top-level `key` (the one an edit of that section must go to)."""
    for one in files(path):
        if key in json.loads(one.read_text()):
            return one
    raise KeyError(f"no file in {path} has a top-level {key!r}")
