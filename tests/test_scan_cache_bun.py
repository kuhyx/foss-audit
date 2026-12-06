"""scan_cache_bun: version dirs (plain and scoped), symlink dirs in the remove command, memo."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from foss_audit import scan, scan_cache_bun, scan_cache_js
from foss_audit import scan_cache_bun as bun


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(bun, "HOME", tmp_path)
    monkeypatch.setattr(bun, "BUN", tmp_path / ".bun/install/cache")
    monkeypatch.setattr(scan_cache_js, "SRC", tmp_path / "src")
    return tmp_path


def version_dir(home: Path, dirname: str, manifest: dict[str, str]) -> Path:
    folder = home / ".bun/install/cache" / dirname
    folder.mkdir(parents=True)
    (folder / "package.json").write_text(json.dumps(manifest))
    return folder


def test_registered() -> None:
    assert scan.SCANNERS["bun-cache"] is scan_cache_bun.scan_bun_cache


def test_scan_reads_plain_and_scoped_versions(home: Path) -> None:
    cache = home / ".bun/install/cache"
    version_dir(home, "acorn@8.16.0@@@1", {"name": "acorn", "version": "8.16.0", "license": "MIT"})
    version_dir(home, "acorn@8.15.0@@@1", {"name": "acorn", "version": "8.15.0", "license": "MIT"})
    (cache / "acorn").mkdir()
    (cache / "acorn/8.16.0@@@1").symlink_to(cache / "acorn@8.16.0@@@1")
    version_dir(home, "@types/node@20.0.0@@@1", {"name": "@types/node", "license": "MIT"})
    (cache / "@types/node").mkdir()
    (cache / ".tmp").mkdir()
    (cache / "stray@1.0.0@@@1").write_text("a file, not a dir")
    (cache / "@notadir").write_text("")
    items = {i.name: i for i in bun.scan_bun_cache()}
    assert set(items) == {"acorn", "@types/node"}
    assert items["acorn"].version == "8.16.0, 8.15.0"
    assert items["acorn"].removeCommand == (
        "rm -rf ~/.bun/install/cache/acorn ~/.bun/install/cache/acorn@8.15.0@@@1 "
        "~/.bun/install/cache/acorn@8.16.0@@@1"
    )
    assert items["@types/node"].version == "20.0.0"
    assert items["@types/node"].removeCommand == (
        "rm -rf ~/.bun/install/cache/@types/node ~/.bun/install/cache/@types/node@20.0.0@@@1"
    )
    assert items["@types/node"].verdict == "foss"


def test_missing_cache_is_empty(home: Path) -> None:
    assert bun.scan_bun_cache() == []


def test_link_dirs_use_the_listed_name_not_the_manifest(home: Path) -> None:
    evil = version_dir(home, "x@1.0.0@@@1", {"name": "../../..", "version": "1.0.0", "license": "MIT"})
    linked = version_dir(home, "y@1.0.0@@@1", {"name": "y", "license": "MIT"})
    (linked.parent / "y").symlink_to(linked)
    readings = [(scan_cache_js.dir_found(p, "x", "1.0.0", "w"), p) for p in (evil, linked)]
    readings.append((readings[0][0], home / "odd-dir"))
    assert bun.link_dirs(readings) == {}
