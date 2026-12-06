"""scan_cache_js: yarn/bun lock names, package dir and berry zip readings, memoised parallel reads, items."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from foss_audit import memo, scan_cache_js
from foss_audit.scan_cache_js import Copy

MIT = "MIT License\n\nPermission is hereby granted, free of charge, to any person...\n"


@pytest.fixture(autouse=True)
def src(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(scan_cache_js, "SRC", tmp_path / "src")
    return tmp_path / "src"


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_yarn_lock_names_v1_and_berry() -> None:
    text = (
        "# yarn lockfile v1\n\n"
        'acorn@^8.0.0, acorn@^8.1.0:\n  version "8.8.2"\n\n'
        '"@babel/core@npm:^7.0.0, @babel/core@npm:^7.1.0":\n  version: 7.1.0\n'
        "__metadata:\n  version: 6\n"
        "not a key\n"
    )
    assert scan_cache_js.yarn_lock_names(text) == {"acorn", "@babel/core"}


def test_bun_lock_names() -> None:
    text = (
        '{\n  "packages": {\n    "acorn": ["acorn@8.0.0", "", {}],\n'
        '    "a/@types/node": ["@types/node@20.0.0", ""],\n  }\n}\n'
    )
    assert scan_cache_js.bun_lock_names(text) == {"acorn", "@types/node"}


def test_lock_users_reads_yarn_and_bun_locks_and_skips_unreadable(src: Path) -> None:
    write(src / "web/yarn.lock", "left-pad@^1.0.0:\n  version 1.3.0\n")
    write(src / "app/bun.lock", '    "acorn": ["acorn@8.0.0"],\n')
    write(src / "locked/yarn.lock", "secret@^1:\n").chmod(0)
    users = scan_cache_js.lock_users(src)
    assert users == {"left-pad": {"~/src/web"}, "acorn": {"~/src/app"}}


def test_dir_found_reads_manifest_and_license_file(tmp_path: Path) -> None:
    pkg = tmp_path / "pkg"
    write(
        pkg / "package.json",
        json.dumps({"name": "real", "version": "2.0.0", "license": "SEE LICENSE IN LICENSE"}),
    )
    write(pkg / "LICENSE", MIT)
    (pkg / "lib").mkdir()
    got = scan_cache_js.dir_found(pkg, "fallback", "1.0.0", "here")
    assert (got.name, got.cached.version, got.cached.license) == ("real", "2.0.0", "MIT")


def test_dir_found_fills_gaps_and_reports_unreadable(tmp_path: Path) -> None:
    write(tmp_path / "list/package.json", "[]")
    got = scan_cache_js.dir_found(tmp_path / "list", "fallback", "1.0.0", "here")
    assert (got.name, got.cached.version) == ("fallback", "1.0.0")
    bad = scan_cache_js.dir_found(tmp_path / "missing", "gone", "3.0.0", "here")
    assert bad.cached.license == ""
    assert "package.json unreadable (FileNotFoundError" in bad.cached.license_from


def make_zip(path: Path, members: dict[str, str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name, text in members.items():
            archive.writestr(name, text)
    return path


def test_zip_found_reads_own_manifest_and_top_level_files(tmp_path: Path) -> None:
    path = make_zip(
        tmp_path / "x.zip",
        {
            "node_modules/@s/x/": "",
            "node_modules/@s/x/package.json": json.dumps({"name": "@s/x", "version": "1.0.0"}),
            "node_modules/@s/x/LICENSE": MIT,
            "node_modules/@s/x/lib/LICENSE": "nested, ignored",
            "node_modules/@s/x/node_modules/y/package.json": "{}",
        },
    )
    got = scan_cache_js.zip_found(path, "@s-x", "1.0.0", "berry")
    assert (got.name, got.cached.license) == ("@s/x", "MIT")
    assert got.cached.license_from.startswith("LICENSE")


def test_zip_found_non_object_manifest_and_failures(tmp_path: Path) -> None:
    listed = make_zip(tmp_path / "l.zip", {"node_modules/l/package.json": "[]"})
    assert scan_cache_js.zip_found(listed, "l", "1.0.0", "berry").name == "l"
    empty = make_zip(tmp_path / "e.zip", {"README": "x"})
    got = scan_cache_js.zip_found(empty, "e", "1.0.0", "berry")
    assert "zip has no node_modules/<name>/package.json" in got.cached.license_from
    broken = write(tmp_path / "b.zip", "not a zip")
    assert "BadZipFile" in scan_cache_js.zip_found(broken, "b", "", "berry").cached.license_from


def test_read_copies_memoises_and_drops_none(tmp_path: Path) -> None:
    pkg = tmp_path / "pkg"
    write(pkg / "package.json", json.dumps({"name": "a", "version": "1.0.0", "license": "MIT"}))
    calls: list[str] = []

    def reader(name: str) -> scan_cache_js.Found | None:
        calls.append(name)
        return scan_cache_js.dir_found(pkg, "a", "1.0.0", "here") if name == "a" else None

    store = memo.Memo(tmp_path / "memo.json")
    copies = [Copy("k-a", pkg, lambda: reader("a")), Copy("k-none", tmp_path / "n", lambda: reader("none"))]
    got = scan_cache_js.read_copies("bun-cache", copies, store)
    assert [(f.name, p) for f, p in got] == [("a", pkg)]
    again = scan_cache_js.read_copies("bun-cache", copies, store)
    assert len(again) == 1
    assert sorted(calls) == ["a", "none"]


def test_cache_items_merges_copies_and_names_users(tmp_path: Path, src: Path) -> None:
    write(src / "web/yarn.lock", "a@^1:\n")
    one = scan_cache_js.dir_found(
        write(tmp_path / "c1/package.json", '{"name":"a","version":"1.0.0","license":"MIT"}').parent,
        "a",
        "",
        "w",
    )
    two = scan_cache_js.dir_found(
        write(tmp_path / "c2/package.json", '{"name":"a","version":"1.0.0","license":"MIT"}').parent,
        "a",
        "",
        "w",
    )
    lone = scan_cache_js.dir_found(
        write(tmp_path / "c3/package.json", '{"name":"b","version":"2.0.0"}').parent, "b", "", "w"
    )
    items = scan_cache_js.cache_items(
        "bun-cache",
        [(one, tmp_path / "c1"), (two, tmp_path / "c2"), (lone, tmp_path / "c3")],
        tmp_path,
        {"a": tmp_path / "a"},
    )
    by = {i.name: i for i in items}
    assert by["a"].version == "1.0.0"
    assert by["a"].removeCommand == "rm -rf ~/a ~/c1 ~/c2"
    assert by["a"].removeVia == "cache only: ~/src/web install it again"
    assert by["b"].removeCommand == "rm -rf ~/c3"
    assert by["b"].removeVia == ""
    assert by["b"].verdict == "nonfree"
    assert scan_cache_js.cache_items("bun-cache", [], tmp_path) == []
