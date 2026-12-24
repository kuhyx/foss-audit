"""scan_aur_build: ~/sdk/aur build dirs whose PKGBUILD license is non-free or unrecognised."""

from __future__ import annotations

from pathlib import Path

import pytest

from foss_audit import scan, scan_aur_build
from foss_audit.curated import Curated, apply


@pytest.fixture
def aur(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(scan_aur_build, "HOME", tmp_path)
    root = tmp_path / "sdk/aur"
    root.mkdir(parents=True)
    return root


def pkgbuild(root: Path, name: str, body: str) -> None:
    (root / name).mkdir()
    (root / name / "PKGBUILD").write_text(body)


def test_registered() -> None:
    assert scan.SCANNERS["aur-build"] is scan_aur_build.scan_aur_build


def test_missing_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scan_aur_build, "HOME", tmp_path)
    assert scan_aur_build.scan_aur_build() == []


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("pkgname=x\nlicense=('MIT')\n", ["MIT"]),
        ("license=(\n  'GPL3'  # the code\n  \"custom: commercial\"\n)\n", ["GPL3", "custom: commercial"]),
        ("license=(MIT 'a)b')\n", ["MIT", "a)b"]),
        ("license=()\n", []),
        ("license=MIT # scalar\npkgver=1\n", ["MIT"]),
        ("license=\npkgver=1\n", []),
        ("license=('MIT\n", None),
        ("license=(MIT\n", None),
        ("pkgname=x\n", None),
    ],
)
def test_license_words(text: str, words: list[str] | None) -> None:
    assert scan_aur_build.license_words(text) == words


@pytest.mark.parametrize(
    ("text", "ver"),
    [
        ("pkgver=1.2.3\n", "1.2.3"),
        ("pkgver='4.5' # quoted\n", "4.5"),
        ("pkgver=${_v}\n", None),
        ("pkgver=1.0$x\n", None),
        ("pkgname=x\n", None),
    ],
)
def test_version(text: str, ver: str | None) -> None:
    assert scan_aur_build.version(text) == ver


@pytest.mark.parametrize(
    ("text", "url"),
    [
        ("url='https://a.example/x'\n", "https://a.example/x"),
        ('url="https://b.example"  # home\n', "https://b.example"),
        ("url=https://c.example\n", "https://c.example"),
        ('url="https://github.com/$_name"\n', None),
        ("_url='https://d.example'\n", None),
        ("pkgname=x\n", None),
    ],
)
def test_homepage(text: str, url: str | None) -> None:
    assert scan_aur_build.homepage(text) == url


def test_scan(aur: Path) -> None:
    pkgbuild(aur, "free-git", "license=('GPL-3.0-or-later' 'MIT')\n")
    pkgbuild(aur, "teams", "pkgver=1.5\nurl='https://teams.example'\nlicense=('custom')\n")
    pkgbuild(aur, "code-bin", "license=('custom: commercial')\n")
    pkgbuild(aur, "blank", "license=()\n")
    pkgbuild(aur, "broken", "license=('MIT\n")
    (aur / "no-pkgbuild").mkdir()
    (aur / "stray.txt").write_text("x")
    items = {i.name: i for i in scan_aur_build.scan_aur_build()}
    assert sorted(items) == ["blank", "broken", "code-bin", "teams"]
    assert all(i.source == "aur-build" and i.verdict == "nonfree" for i in items.values())
    teams = items["teams"]
    assert teams.version == "1.5"
    assert teams.url == "https://teams.example"
    assert teams.license == "custom"
    assert teams.reason == "unrecognised license: custom"
    assert teams.to_json()["reason"] == "unrecognised license: custom; AUR build dir ~/sdk/aur/teams"
    assert teams.removeCommand == f"rm -rf {aur / 'teams'}"
    assert items["code-bin"].reason == "commercial"
    assert items["blank"].reason == "no license (all rights reserved)"
    assert items["broken"].reason == "no license= line readable in the PKGBUILD"


def test_curated_custom(aur: Path) -> None:
    pkgbuild(aur, "zsh-git", "license=('custom')\n")
    pkgbuild(aur, "xone-dongle-firmware", "license=('custom')\n")
    items = scan_aur_build.scan_aur_build()
    apply(items, Curated.load())
    found = {i.name: i for i in items}
    assert found["zsh-git"].verdict == "foss"
    assert found["xone-dongle-firmware"].verdict == "nonfree"
    assert found["zsh-git"].note == "AUR build dir ~/sdk/aur/zsh-git"
