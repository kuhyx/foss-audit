"""A count reads again only the sources whose directories changed (cap_parts)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from foss_audit import cap, cap_fingerprint, cap_parts, scan_runner
from foss_audit.model import Item, ScanError
from foss_audit.scan import SCANNERS

Scan = Callable[[float], tuple[list[str], float]]


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[list[str], list[str], Scan]:
    """The stamps (mutable), the sources read by the last scan, and the scan: its item names and oldest."""
    stamps = ["/npm\t1", "/npm/a\t1", "/npm-other\t1", "/pip\t1"]
    read: list[str] = []
    monkeypatch.setattr(cap_fingerprint, "stamps", lambda: list(stamps))
    monkeypatch.setattr(cap_parts, "code_stamp", lambda: "v1")
    monkeypatch.setattr(cap_parts, "ROOTS", {"npm-cache": (Path("/npm"),), "pip-cache": (Path("/pip"),)})

    def run_each(
        scanners: dict[str, object], state: object, workers: int
    ) -> tuple[dict[str, list[Item]], list[ScanError]]:
        read[:] = scanners
        return {
            s: [Item(name=f"{s}-item", source="docker", verdict="foss")] for s in scanners if s != "broken"
        }, []

    monkeypatch.setattr(scan_runner, "run_each", run_each)
    names: tuple[str, ...] = ("npm-cache", "docker", "pip-cache")

    def scan(at: float) -> tuple[list[str], float]:
        items, oldest = cap_parts.scan(dict.fromkeys(names, list), tmp_path / "parts", at, 100.0, 2)
        return [i.name for i in items], oldest

    return stamps, read, scan


def test_only_a_changed_source_and_one_without_stamps_are_read_again(
    world: tuple[list[str], list[str], Scan],
) -> None:
    stamps, read, scan = world
    everything = ["npm-cache-item", "docker-item", "pip-cache-item"]
    assert scan(10.0) == (everything, 10.0) and read == ["npm-cache", "docker", "pip-cache"]
    assert scan(20.0) == (everything, 10.0) and read == ["docker"]
    stamps[1] = "/npm/a\t2"
    assert scan(30.0) == (everything, 10.0) and read == ["npm-cache", "docker"]
    stamps[2] = "/npm-other\t2"  # a neighbour with the same prefix is not under the root
    assert scan(40.0) == (everything, 10.0) and read == ["docker"]
    assert scan(110.0) == (everything, 30.0) and read == ["docker", "pip-cache"]  # 100 s old


def test_a_new_scanner_version_reads_every_part_again(
    world: tuple[list[str], list[str], Scan], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, read, scan = world
    scan(10.0)
    monkeypatch.setattr(cap_parts, "code_stamp", lambda: "v2")
    scan(20.0)
    assert read == ["npm-cache", "docker", "pip-cache"]


def test_a_broken_part_is_read_again(world: tuple[list[str], list[str], Scan], tmp_path: Path) -> None:
    _, read, scan = world
    scan(10.0)
    (tmp_path / "parts/npm-cache.json").write_text('{"digest": 1')
    assert scan(20.0)[0] == ["npm-cache-item", "docker-item", "pip-cache-item"]
    assert read == ["npm-cache", "docker"]


def test_a_failed_source_is_not_kept(world: tuple[list[str], list[str], Scan], tmp_path: Path) -> None:
    items, _ = cap_parts.scan({"broken": list}, tmp_path / "parts", 1.0, 100.0, 1)
    assert items == [] and not (tmp_path / "parts").exists()


def test_every_part_is_a_source_whose_roots_are_stamped() -> None:
    """A root the fingerprint does not stamp would keep a part for ever."""
    stamped = [root for root, _ in (*cap_fingerprint.ROOTS, *cap_fingerprint.NAME_ROOTS)] + [cap_parts.SRC]
    for source, roots in cap_parts.ROOTS.items():
        assert source in SCANNERS
        for root in roots:
            assert any(s == root or root in s.parents for s in stamped), (source, root)


def test_a_fresh_scan_reads_every_part_again(
    world: tuple[list[str], list[str], Scan], tmp_path: Path
) -> None:
    _, read, scan = world
    scan(10.0)
    cap_parts.scan(dict.fromkeys(("npm-cache", "pip-cache"), list), tmp_path / "parts", 11.0, 0, 1)
    assert read == ["npm-cache", "pip-cache"]


def test_fresh_holds_no_call_up_and_keeps_a_count_begun_after_it(
    cap_count: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A shim's call during the hourly full scan makes its own count, which the full one leaves saved."""

    def scan(at: float, fresh: bool = False) -> cap.Snapshot:
        if fresh and at == 5.0:
            assert cap.current(now=6.0).count == 7  # it would wait for ever on the lock
        return cap.Snapshot(40 if fresh else 7, at)

    monkeypatch.setattr(cap, "scan_snapshot", scan)
    assert cap.current(max_age=0, now=5.0).count == 40
    assert cap.load().count == 7
    assert cap.current(max_age=0, now=8.0).count == cap.load().count == 40
