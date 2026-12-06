"""scan_cache_yarn: yarn v1 unpacked dirs and berry zips, merged per name, remove commands."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from foss_audit import scan, scan_cache_js, scan_cache_yarn
from foss_audit import scan_cache_yarn as yarn

SHA = "1b2f25db02af965399b9776b0c2c391276d37c4a"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(yarn, "HOME", tmp_path)
    monkeypatch.setattr(yarn, "YARN_V1", tmp_path / ".cache/yarn")
    monkeypatch.setattr(yarn, "BERRY", tmp_path / ".yarn/berry/cache")
    monkeypatch.setattr(scan_cache_js, "SRC", tmp_path / "src")
    return tmp_path


def v1(home: Path, dirname: str, name: str, manifest: dict[str, str]) -> Path:
    pkg = home / ".cache/yarn/v6" / dirname / "node_modules" / name
    pkg.mkdir(parents=True)
    (pkg / "package.json").write_text(json.dumps(manifest))
    return pkg


def berry(home: Path, filename: str, name: str, manifest: dict[str, str]) -> Path:
    path = home / ".yarn/berry/cache" / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(f"node_modules/{name}/package.json", json.dumps(manifest))
    return path


def test_registered() -> None:
    assert scan.SCANNERS["yarn-cache"] is scan_cache_yarn.scan_yarn_cache


def test_scan_merges_v1_and_berry_copies(home: Path) -> None:
    v1(home, f"npm-acorn-8.8.2-{SHA}-integrity", "acorn", {"name": "acorn", "license": "MIT"})
    v1(
        home,
        f"npm-@babel-core-7.1.0-{SHA}-integrity",
        "@babel/core",
        {"name": "@babel/core", "license": "MIT"},
    )
    (home / ".cache/yarn/v6/.tmp").mkdir()
    (home / ".cache/yarn/v6" / f"npm-acorn-8.8.2-{SHA}-integrity/node_modules/.bin").mkdir()
    (home / ".cache/yarn/other").mkdir()
    berry(
        home,
        "acorn-npm-8.8.2-965f95d0fd-10.zip",
        "acorn",
        {"name": "acorn", "version": "8.8.2", "license": "MIT"},
    )
    berry(home, "acorn-npm-8.8.2-965f95d0fd-10c0.zip", "acorn", {"name": "acorn", "license": "MIT"})
    berry(home, "resolve-patch-4254c24959-10c0.zip", "resolve", {"name": "resolve", "version": "1.22.8"})
    (home / ".yarn/berry/cache/notes.txt").write_text("")
    items = {i.name: i for i in yarn.scan_yarn_cache()}
    assert set(items) == {"acorn", "@babel/core", "resolve"}
    assert items["acorn"].version == "8.8.2"
    assert items["acorn"].removeCommand == (
        f"rm -rf ~/.cache/yarn/v6/npm-acorn-8.8.2-{SHA}-integrity "
        "~/.yarn/berry/cache/acorn-npm-8.8.2-965f95d0fd-10.zip "
        "~/.yarn/berry/cache/acorn-npm-8.8.2-965f95d0fd-10c0.zip"
    )
    assert items["@babel/core"].version == "7.1.0"
    assert items["resolve"].version == "1.22.8"
    assert items["resolve"].verdict == "nonfree"


def test_missing_caches_are_empty(home: Path) -> None:
    assert yarn.scan_yarn_cache() == []
