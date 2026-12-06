"""scan_tool_deps: pipx / uv tool venvs yield their tool and every dependency they hold."""

from __future__ import annotations

from pathlib import Path

import pytest

from foss_audit import scan, scan_cache_pip_net, scan_cache_pip_used, scan_python, scan_tool_deps
from foss_audit.banned import walk
from foss_audit.fold import fold
from foss_audit.model import Item


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(scan_python, "HOME", tmp_path)
    monkeypatch.setattr(scan_python, "PIPX_VENVS", tmp_path / "pipx")
    monkeypatch.setattr(scan_python, "UV_TOOLS", tmp_path / "uv")
    monkeypatch.setattr(scan_cache_pip_used, "checkouts", dict)
    monkeypatch.setattr(scan_cache_pip_net, "resolve", lambda records, _checkouts: records)
    return tmp_path


def dist(venv: Path, name: str, version: str, lic: str = "MIT", local: bool = False) -> None:
    folder = venv / "lib/python3.14/site-packages" / f"{name.replace('-', '_')}-{version}.dist-info"
    folder.mkdir(parents=True)
    (folder / "METADATA").write_text(
        f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\nLicense-Expression: {lic}\n"
    )
    if local:
        (folder / "direct_url.json").write_text('{"url": "file:///x", "dir_info": {"editable": true}}')


def test_registered_and_banned_aware() -> None:
    assert scan.SCANNERS["pipx"] is scan_tool_deps.scan_pipx
    assert scan.SCANNERS["uv-tool"] is scan_tool_deps.scan_uv_tools
    assert {"pipx", "uv-tool"} <= walk.PACKAGE_SOURCES


def test_pipx_dependencies_merge_across_venvs(home: Path) -> None:
    whisper, black = home / "pipx/openai-whisper", home / "pipx/black"
    dist(whisper, "openai-whisper", "2025.1")
    dist(whisper, "torch", "2.5.1", "BSD-3-Clause")
    dist(whisper, "numpy", "1.0")
    dist(whisper, "black", "24.1")  # a tool's name: joins that tool's requiredBy
    dist(whisper, "mine", "0.1", local=True)  # editable: the tool's own code, skipped
    dist(black, "black", "25.1")
    dist(black, "numpy", "2.0")
    dist(home / "pipx/renamed", "other", "1.0")  # no dist matches the venv: still a holder
    (home / "pipx/stray-file").write_text("")
    items = scan_tool_deps.scan_pipx()
    by = {i.name: i for i in items}
    assert [i.id for i in items] == [
        "pipx:black",
        "pipx:openai-whisper",
        "pipx:numpy",
        "pipx:other",
        "pipx:torch",
    ]
    assert (by["black"].version, by["black"].requiredBy) == ("25.1", ["openai-whisper"])
    assert by["openai-whisper"].requiredBy == []
    numpy = by["numpy"]
    assert (numpy.version, numpy.requiredBy) == ("2.0, 1.0", ["black", "openai-whisper"])
    assert numpy.removeCommand == "pipx uninstall black && pipx uninstall openai-whisper"
    assert numpy.removeVia == "dependency of black, openai-whisper: it goes with the tool's venv"
    assert (by["torch"].license, by["torch"].requiredBy) == ("BSD-3-Clause", ["openai-whisper"])
    assert by["other"].removeCommand == "pipx uninstall renamed"


def test_uv_tool_dependencies(home: Path) -> None:
    dist(home / "uv/ruff", "ruff", "0.9")
    dist(home / "uv/ruff", "Typing_Extensions", "4.0")
    by = {i.name: i for i in scan_tool_deps.scan_uv_tools()}
    assert by["ruff"].removeCommand == "uv tool uninstall ruff"
    dep = by["typing-extensions"]
    assert (dep.source, dep.removeCommand) == ("uv-tool", "uv tool uninstall ruff")


def test_project_deps_fold_into_a_tool_dependency(home: Path) -> None:
    dist(home / "pipx/openai-whisper", "openai-whisper", "2025.1")
    dist(home / "pipx/openai-whisper", "torch", "2.5.1")
    tool_items = scan_tool_deps.scan_pipx()
    repo = Item(
        name="torch",
        source="project-deps",
        verdict="foss",
        version="2.5.1, 2.4.0",
        note="pypi package",
        requiredBy=["~/src/a"],
    )
    folded = fold([*tool_items, repo])
    torch = next(i for i in folded if i.id == "pipx:torch")
    assert torch.requiredBy == ["openai-whisper", "~/src/a"]
    assert (repo.version, repo in folded) == ("2.4.0", True)
