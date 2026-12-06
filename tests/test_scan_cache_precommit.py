"""scan_cache_precommit: db.db hook repos, py_env/node_env packages, requiredBy from configs, removal."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from foss_audit import memo, scan, scan_cache_pip_net, scan_cache_pip_used, scan_cache_precommit
from foss_audit import scan_cache_precommit as pc
from foss_audit.banned import walk


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(pc, "HOME", tmp_path)
    monkeypatch.setattr(pc, "PRE_COMMIT", tmp_path / ".cache/pre-commit")
    monkeypatch.setattr(pc, "SRC", tmp_path / "src")
    monkeypatch.setattr(scan_cache_pip_used, "checkouts", dict)
    monkeypatch.setattr(scan_cache_pip_net, "resolve", lambda records, _checkouts: records)
    (tmp_path / ".cache/pre-commit").mkdir(parents=True)
    return tmp_path


def db(home: Path, rows: list[tuple[str, str, str]]) -> None:
    with closing(sqlite3.connect(home / ".cache/pre-commit/db.db")) as conn:
        conn.execute("CREATE TABLE repos (repo TEXT, ref TEXT, path TEXT)")
        conn.executemany("INSERT INTO repos VALUES (?, ?, ?)", rows)
        conn.commit()


def dist(home: Path, repo: str, name: str, version: str, lic: str = "MIT") -> Path:
    site = home / ".cache/pre-commit" / repo / "py_env-python3/lib/python3.14/site-packages"
    folder = site / f"{name}-{version}.dist-info"
    folder.mkdir(parents=True)
    header = f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n"
    (folder / "METADATA").write_text(header + (f"License-Expression: {lic}\n" if lic else ""))
    return folder


def node(home: Path, repo: str, name: str, lic: str) -> None:
    pkg = home / ".cache/pre-commit" / repo / "node_env-default/lib/node_modules" / name
    pkg.mkdir(parents=True)
    (pkg / "package.json").write_text(json.dumps({"name": name, "version": "3.0.0", "license": lic}))


def test_registered_and_banned_aware() -> None:
    assert scan.SCANNERS["pre-commit-cache"] is scan_cache_precommit.scan_precommit_cache
    assert "pre-commit-cache" in walk.PACKAGE_SOURCES


def test_split_repo_and_labels() -> None:
    assert pc.split_repo("https://github.com/a/b") == ("https://github.com/a/b", "")
    assert pc.split_repo("https://github.com/a/b:x @ git+https://h/y,z") == (
        "https://github.com/a/b",
        "x @ git+https://h/y,z",
    )
    assert pc.split_repo("local:pyyaml") == ("local", "pyyaml")
    assert pc.HookRepo(Path("/c/repoA")).label == "repoA (not in db.db)"
    assert pc.HookRepo(Path("/c/r"), "u", "v1", "d").label == "u@v1 +d"
    assert pc.HookRepo(Path("/c/r"), "u").label == "u"


def test_db_rows_missing_and_broken(home: Path) -> None:
    root = home / ".cache/pre-commit"
    assert pc.db_rows(root) == {}
    (root / "db.db").write_text("not sqlite")
    assert pc.db_rows(root) == {}


def test_scan_reads_envs_users_and_removal(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = home / ".cache/pre-commit"
    db(home, [("https://github.com/astral-sh/ruff-pre-commit", "v1", str(root / "repoA"))])
    dist(home, "repoA", "ruff", "1.0")
    dist(home, "repoA", "pip", "25.0")
    dist(home, "repoB", "pip", "25.0")
    dist(home, "repoB", "nameless", "1.0").joinpath("METADATA").write_text("Metadata-Version: 2.4\n")
    dist(home, "repoB", "blank", "1.0", lic="")
    node(home, "repoB", "pip", "MIT")
    node(home, "repoB", "prettier", "MIT")
    (root / "repoB/py_env-python3/lib/other").mkdir()
    (root / "repoB/py_env-python3/lib/python3.14/site-packages/pip").mkdir()
    (root / "repoFile").write_text("")
    (root / "patch123").mkdir()
    config = home / "src/web/.pre-commit-config.yaml"
    config.parent.mkdir(parents=True)
    config.write_text("repos:\n  - repo: https://github.com/astral-sh/ruff-pre-commit.git\n  - repo: local\n")
    locked = home / "src/locked/.pre-commit-config.yaml"
    locked.parent.mkdir(parents=True)
    locked.write_text("")
    locked.chmod(0)
    items = {i.name: i for i in pc.scan_precommit_cache()}
    assert set(items) == {"ruff", "pip", "blank", "pip [npm]", "prettier"}
    assert items["ruff"].requiredBy == ["~/src/web"]
    assert items["ruff"].removeCommand == "rm -rf ~/.cache/pre-commit/repoA/py_env-python3"
    assert items["pip"].requiredBy == ["~/src/web"]
    assert "in 2 hook env(s) of https://github.com/astral-sh/ruff-pre-commit@v1, repoB (not in db.db)" in (
        items["pip"].note
    )
    assert items["pip [npm]"].removeCommand == "rm -rf ~/.cache/pre-commit/repoB/node_env-default"
    assert items["prettier"].requiredBy == []
    assert items["blank"].verdict == "nonfree"
    monkeypatch.setattr(pc, "MAX_ENVS", 1)
    monkeypatch.setattr(pc, "SHOWN_REPOS", 1)
    again = {i.name: i for i in pc.scan_precommit_cache()}
    assert again["pip"].removeCommand == "pre-commit clean"
    assert again["pip"].note.endswith("+1 more")


def test_read_dist_memo(home: Path, tmp_path: Path) -> None:
    folder = dist(home, "repoA", "ruff", "1.0")
    store = memo.Memo(tmp_path / "m.json")
    first = pc.read_dist(folder, store)
    (folder / "METADATA").write_text((folder / "METADATA").read_text())  # same size; memo keyed on it
    assert first is not None
    assert pc.read_dist(folder, store) == first
    blank = dist(home, "repoA", "blank", "1.0", lic="")
    assert pc.read_dist(blank, store) is not None
    assert pc.read_dist(blank, store) is not None
