"""The cap count's scan, one part per source: a source is read again only when what it reads changed.

Every install anywhere moved the fingerprint, and the call after it read all 36 sources again: 50 s, 150 s
with cold disk caches (2026-12-22), though one npm call changes npm's cache only. `~/.cache/foss-audit/parts/
<source>.json` keeps a source's items with a digest of the stamps (cap_fingerprint) under the directories
it reads (ROOTS). A part is taken while that digest still holds and it is under `max_age` old. A source
that is not in ROOTS has no stamp to tell it changed: it is read every time, as is one whose scan failed.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterable
from dataclasses import asdict
from pathlib import Path

from foss_audit import cap_fingerprint
from foss_audit.model import Item
from foss_audit.progress import ScanProgress

HOME = Path.home()
SRC = HOME / "src"
# source -> what decides which items it finds, each one stamped by cap_fingerprint. (~/src also gives the
# package caches their "used by" and remove command, which the count does not need.)
ROOTS: dict[str, tuple[Path, ...]] = {
    "pacman": (Path("/var/lib/pacman/local"),),
    "local-bin": (HOME / ".local/bin",),
    "npm-cache": (HOME / ".npm/_cacache/index-v5", HOME / ".local/share/pnpm/store"),
    "maven-cache": (HOME / ".gradle/caches/modules-2/files-2.1", HOME / ".m2/repository"),
    "pub-cache": (HOME / ".pub-cache/hosted",),
    "pip-cache": (HOME / ".cache/pip", HOME / ".cache/uv"),
    "cargo-cache": (HOME / ".cargo/registry", HOME / ".cargo/git/checkouts"),
    "nuget-cache": (HOME / ".nuget/packages",),
    "bun-cache": (HOME / ".bun/install/cache",),
    "pre-commit-cache": (HOME / ".cache/pre-commit",),
    "project-deps": (SRC,),
    "repo-blob": (SRC,),
}

Scanner = Callable[[], list[Item]]


def code_stamp() -> str:
    """Moves with every change to the scanners: a part another version read is read again."""
    return str(max(p.stat().st_mtime_ns for p in Path(__file__).parent.glob("*.py")))


def digest_of(source: str, stamps: Iterable[str], code: str) -> str:
    """The digest of the stamps under `source`'s roots; "" (never matches) when it has none."""
    under = tuple(f"{root}{end}" for root in ROOTS.get(source, ()) for end in ("\t", "/"))
    mine = [s for s in stamps if s.startswith(under)] if under else []
    return cap_fingerprint.digest([code, *mine]) if mine else ""


def load(path: Path, digest: str, since: float) -> tuple[float, list[Item]] | None:
    """When the part was read and its items; None unless it holds `digest` and is newer than `since`."""
    try:
        raw = json.loads(path.read_text())
        if not digest or raw["digest"] != digest or raw["at"] <= since:
            return None
        return float(raw["at"]), [Item(**item) for item in raw["items"]]
    except OSError, ValueError, KeyError, TypeError:
        return None


def save(path: Path, digest: str, at: float, items: list[Item]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps({"digest": digest, "at": at, "items": [asdict(i) for i in items]}))
    tmp.replace(path)


def scan(
    scanners: dict[str, Scanner], folder: Path, at: float, max_age: float, workers: int
) -> tuple[list[Item], float]:
    """Every source's items (in `scanners` order) and when the oldest part of them was read.

    The stamps are taken before the scan, so a change during it is read by the next one."""
    from foss_audit.scan_runner import run_each  # noqa: PLC0415 - every shim call imports cap; only a scan needs it

    stamps, code = cap_fingerprint.stamps(), code_stamp()
    digests = {source: digest_of(source, stamps, code) for source in scanners}
    kept = {source: load(folder / f"{source}.json", d, at - max_age) for source, d in digests.items()}
    found = {source: part[1] for source, part in kept.items() if part is not None}
    stale = {source: scanner for source, scanner in scanners.items() if source not in found}
    read, _ = run_each(stale, ScanProgress(), workers=workers)
    for source, items in read.items():
        if digests[source]:
            save(folder / f"{source}.json", digests[source], at, items)
    found |= read
    oldest = min([at, *(part[0] for part in kept.values() if part is not None)])
    return [item for source in scanners for item in found.get(source, [])], oldest
