#!/usr/bin/env python3
"""Write app/assets/data/fdroid/NN.json: the licence of every app F-Droid and IzzyOnDroid know.

The phone app looks each installed package up in it. The two indexes are 79 MB and
15 MB, so the app ships this extract and stays offline:
`{package: [name, license, source URL, repo, non-free part]}`, `repo` being 0 for F-Droid
and 1 for IzzyOnDroid. F-Droid wins where both know a package. A package's file is the
CRC-32 of its id modulo SHARDS: every file stays under kuhy's 15000-byte limit, and an
update rewrites only the files whose rows changed.

Usage: scripts/build_fdroid_index.py [fdroid-index-v2.json izzy-index-v2.json]
(no arguments: download both)
"""

from __future__ import annotations

import json
import sys
import urllib.request
import zlib
from pathlib import Path
from typing import Any, Final

REPOS: Final = (
    "https://f-droid.org/repo/index-v2.json",
    "https://apt.izzysoft.de/fdroid/repo/index-v2.json",
)
OUT: Final = Path(__file__).resolve().parent.parent / "app/assets/data/fdroid"
SHARDS: Final = 64
MAX_BYTES: Final = 15000
# Anti-features about the app's own parts. NonFreeNet (talks to a non-free service)
# and NonFreeAdd (promotes a non-free add-on) say nothing about the shipped code.
PARTIAL: Final = {
    "NonFreeAssets": "non-free assets",
    "NonFreeComp": "non-free library inside",
    "NonFreeDep": "needs a non-free app",
    "UpstreamNonFree": "upstream build is not free",
}


def english(value: Any) -> str:
    """The en-US text of a localised field, else its first one, else ''."""
    if not isinstance(value, dict) or not value:
        return ""
    return str(value.get("en-US") or next(iter(value.values())))


def newest(versions: dict[str, Any]) -> dict[str, Any]:
    """The version with the highest versionCode."""
    return max(versions.values(), key=lambda v: v["manifest"]["versionCode"], default={})


def entry(package: dict[str, Any], repo: int) -> list[Any] | None:
    """One row, or None when the index names no licence."""
    meta = package["metadata"]
    if not meta.get("license"):
        return None
    anti = newest(package["versions"]).get("antiFeatures") or {}
    parts = ", ".join(text for key, text in PARTIAL.items() if key in anti)
    return [english(meta.get("name")), meta["license"], meta.get("sourceCode", ""), repo, parts]


def extract(indexes: list[dict[str, Any]]) -> dict[str, list[Any]]:
    """All rows by package id; the first index that knows a package wins."""
    rows: dict[str, list[Any]] = {}
    for repo, index in enumerate(indexes):
        for name, package in index["packages"].items():
            row = entry(package, repo)
            if row is not None:
                rows.setdefault(name, row)
    return dict(sorted(rows.items()))


def fetch(url: str) -> dict[str, Any]:
    """Download one index."""
    with urllib.request.urlopen(url, timeout=120) as reply:
        return dict(json.load(reply))


def write(rows: dict[str, list[Any]]) -> None:
    """Write the shards; every one of them, or none when one would be too big."""
    shards: list[list[str]] = [[] for _ in range(SHARDS)]
    for name, row in rows.items():
        text = json.dumps(row, ensure_ascii=False, separators=(",", ":"))
        shards[zlib.crc32(name.encode()) % SHARDS].append(f"{json.dumps(name)}:{text}")
    texts = ["{\n" + ",\n".join(lines) + "\n}\n" for lines in shards]
    if (biggest := max(len(text.encode()) for text in texts)) > MAX_BYTES:
        sys.exit(f"a file would be {biggest} bytes, over {MAX_BYTES}: raise SHARDS")
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.json"):
        old.unlink()
    for number, text in enumerate(texts):
        (OUT / f"{number:02}.json").write_text(text)


def main(argv: list[str]) -> None:
    """Build the extract from two files, or from the live indexes."""
    indexes = [json.loads(Path(path).read_text()) for path in argv] or [fetch(url) for url in REPOS]
    rows = extract(indexes)
    write(rows)
    print(f"{OUT}: {len(rows)} apps in {SHARDS} files")


if __name__ == "__main__":
    main(sys.argv[1:])
