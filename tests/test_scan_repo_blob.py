"""scan_repo_blob: closed-SDK libraries vendored in ~/src repos, by name or by MKL symbols."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from foss_audit import scan, scan_repo_blob

BIG = 1 << 20


@pytest.fixture
def src(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(scan_repo_blob, "HOME", tmp_path)
    root = tmp_path / "src"
    root.mkdir()
    return root


def put(path: Path, data: bytes = b"\x7fELF") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def fake_nm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    nm = tmp_path / "nm"
    nm.write_text(f"#!/bin/sh\n{body}\n")
    nm.chmod(0o755)
    monkeypatch.setattr(scan_repo_blob.shutil, "which", lambda name: str(nm) if name == "nm" else None)


def test_registered() -> None:
    assert scan.SCANNERS["repo-blob"] is scan_repo_blob.scan_repo_blob


def test_missing_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scan_repo_blob, "HOME", tmp_path)
    assert scan_repo_blob.scan_repo_blob() == []


@pytest.mark.parametrize(
    ("name", "lic"),
    [
        ("liboo2corelinux64.so.9", "LicenseRef-Oodle"),
        ("oo2core_9_win64.dll", "LicenseRef-Oodle"),
        ("Steam_API64.dll", "LicenseRef-Steamworks"),
        ("libcudart.so.12", "LicenseRef-NVIDIA-CUDA"),
        ("libmkl_core.a", "LicenseRef-Intel-ISSL"),
        ("bink2w64.dll", "LicenseRef-Bink"),
        ("libfmod.dylib", "LicenseRef-FMOD"),
        ("libcudart.h", None),
        ("binky.py", None),
        ("libssl.so.3", None),
    ],
)
def test_vendor(name: str, lic: str | None) -> None:
    found = scan_repo_blob.vendor(name)
    assert (found[0] if found else None) == lic


def test_scan(
    src: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    fake_nm(tmp_path, monkeypatch, 'grep -q mkl_serv_ "$3" && echo "0000 T mkl_serv_init"; exit 0')
    game = src / "game"
    put(game / "vendor/liboo2corelinux64.so.9")
    put(game / "bin/steam_api64.dll")
    (game / "vendor/liboo2core.so").symlink_to("liboo2corelinux64.so.9")
    put(game / "include/libcudart.h")
    put(game / ".git/objects/libfmod.so")
    put(game / "node_modules/x/libfmod.so")
    put(game / ".claude/worktrees/w/libfmod.so")
    put(game / ".claude/libfmod.so")
    put(game / "env/pyvenv.cfg", b"home = /usr\n")
    put(game / "env/lib/libmkl_core.so")
    put(game / "native/libnumeric.so", b"\0" * BIG + b"mkl_serv_init")
    put(game / "native/libplain.so.1", b"\0" * BIG + b"plain")
    put(game / "native/libsmall.so", b"mkl_serv_init")
    locked = game / "locked"
    put(locked / "libfmod.so")
    locked.chmod(0)
    request.addfinalizer(lambda: locked.chmod(0o755))
    (src / "linked").symlink_to(game)
    (src / "notes.txt").write_text("x")
    items = scan_repo_blob.scan_repo_blob()
    by = {i.name: i for i in items}
    assert list(by) == sorted(
        [
            "game/.claude/libfmod.so",
            "game/bin/steam_api64.dll",
            "game/native/libnumeric.so",
            "game/vendor/liboo2corelinux64.so.9",
        ]
    )
    assert all(i.source == "repo-blob" and i.verdict == "nonfree" for i in items)
    oodle = by["game/vendor/liboo2corelinux64.so.9"]
    assert oodle.license == "LicenseRef-Oodle"
    assert oodle.requiredBy == ["~/src/game"]
    assert oodle.reason == "vendored in ~/src/game: RAD/Epic Oodle compression SDK"
    assert oodle.removeCommand == f"rm -rf {game / 'vendor/liboo2corelinux64.so.9'}"
    assert by["game/native/libnumeric.so"].license == "LicenseRef-Intel-ISSL"
    # The nm answers are memoized: a broken nm changes nothing on a rescan.
    fake_nm(tmp_path, monkeypatch, "exit 1")
    assert [i.name for i in scan_repo_blob.scan_repo_blob()] == list(by)
    # A rewritten file is asked again.
    os.utime(game / "native/libnumeric.so", ns=(1, 1))
    assert "game/native/libnumeric.so" not in {i.name for i in scan_repo_blob.scan_repo_blob()}


def test_no_nm(src: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scan_repo_blob.shutil, "which", lambda name: None)
    put(src / "app/libbig.so", b"\0" * BIG + b"mkl_serv_init")
    put(src / "app/libfmod.so")
    assert [i.name for i in scan_repo_blob.scan_repo_blob()] == ["app/libfmod.so"]


def test_decode_mkl() -> None:
    assert scan_repo_blob.decode_mkl("mkl") is True
    assert scan_repo_blob.decode_mkl("") is False
    with pytest.raises(TypeError):
        scan_repo_blob.decode_mkl(1)
