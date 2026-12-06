"""scan_local_opt: ~/.local/opt installs, licensed by a shipped LICENSE file or curated."""

from __future__ import annotations

from pathlib import Path

import pytest
from userapp_helpers import MIT, write

from foss_audit import scan, scan_local_opt, scan_userapp
from foss_audit.curated import Curated, apply


@pytest.fixture
def opt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(scan_local_opt, "HOME", tmp_path)
    monkeypatch.setattr(scan_userapp, "HOME", tmp_path)
    return tmp_path / ".local/opt"


def test_registered() -> None:
    assert scan.SCANNERS["local-opt"] is scan_local_opt.scan_local_opt


def test_missing_root(opt: Path) -> None:
    assert scan_local_opt.scan_local_opt() == []


def test_installs(opt: Path) -> None:
    write(opt / "redscript/redscript-cli")
    write(opt / "tool/LICENSE", MIT, 0o644)
    write(opt / "suite/one/bin")
    write(opt / "suite/two/bin")
    write(opt / "licensed-suite/LICENSE", MIT, 0o644)
    write(opt / "licensed-suite/inner/bin")
    write(opt / "nested/kit/bin")
    write(opt / "COPYING", MIT, 0o644)
    (opt / "empty").mkdir()
    items = {i.name: i for i in scan_local_opt.scan_local_opt()}
    assert sorted(items) == [
        "empty",
        "licensed-suite",
        "nested/kit",
        "redscript",
        "suite/one",
        "suite/two",
        "tool",
    ]
    assert all(i.source == "local-opt" for i in items.values())
    red = items["redscript"]
    assert (red.verdict, red.reason) == ("nonfree", "~/.local/opt/redscript; no license file shipped")
    assert red.removeCommand == f"rm -rf {opt / 'redscript'}"
    assert (items["tool"].verdict, items["tool"].license) == ("foss", "MIT")
    assert items["suite/one"].verdict == "nonfree"
    assert items["licensed-suite"].verdict == "foss"


def test_curated(opt: Path) -> None:
    for rel in (
        "redscript/redscript-cli",
        "wolvenkit-cli/WolvenKit.CLI",
        "wiki-kb-tools/tweakdb_dump/TweakDbDump",
    ):
        write(opt / rel)
    items = {i.name: i for i in apply(scan_local_opt.scan_local_opt(), Curated.load())}
    assert {n: (i.verdict, i.license) for n, i in items.items()} == {
        "redscript": ("foss", "MIT"),
        "wolvenkit-cli": ("foss", "GPL-3.0"),
        "wiki-kb-tools/tweakdb_dump": ("foss", "MIT"),
    }
