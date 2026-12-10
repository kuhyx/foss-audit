"""Finding banned packages that got in anyway: venvs, lockfiles, manifests, caches, scanned items;
the scan flag and --strict."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from banned_helpers import make_banned

from foss_audit import scan
from foss_audit.banned import walk
from foss_audit.model import Item, ScanError


def scanned_items() -> list[Item]:
    return [
        Item(name="nvidia-nvtx", source="pip-cache", verdict="nonfree"),
        Item(name="vim", source="pacman", verdict="foss"),
    ]


def clean_items() -> list[Item]:
    return [Item(name="vim", source="pacman", verdict="foss")]


def venv(root: Path, *dists: str) -> Path:
    site = root / "lib" / "python3.14" / "site-packages"
    site.mkdir(parents=True)
    (root / "pyvenv.cfg").write_text("home = /usr/bin\n")
    for d in dists:
        (site / f"{d}.dist-info").mkdir()
    return root


def kinds(found: list[dict[str, str]]) -> set[tuple[str, str]]:
    return {(e["name"], e["kind"]) for e in found}


def test_venv_dists_and_torch_cuda_build(tmp_path: Path) -> None:
    venv(
        tmp_path / "src/a/.venv",
        "nvidia_cublas_cu12-12.8.4.1",
        "requests-2.0",
        "torch-2.9.1+cu128",
        "nvidia_utils-1",
    )
    venv(tmp_path / "src/b/.venv", "torch-2.15.0+cpu")
    found = walk.find_present(make_banned(tmp_path), tmp_path, [])
    assert kinds(found) == {("nvidia_cublas_cu12", "venv"), ("torch", "venv"), ("nvidia_utils", "venv")} - {
        ("nvidia_utils", "venv")
    }
    assert all("a/.venv" in e["where"] for e in found)


def test_lockfiles_and_manifests(tmp_path: Path) -> None:
    proj = tmp_path / "src/mangatl"
    proj.mkdir(parents=True)
    (proj / "uv.lock").write_text(
        '[[package]]\nname = "nvidia-cudnn-cu13"\nversion = "9"\n[[package]]\nname = "x"\n'
    )
    (proj / "pyproject.toml").write_text(
        '[project]\nname="m"\ndependencies=["cuda-python>=1","requests"]\n'
        '[project.optional-dependencies]\nml=["nvidia-nccl-cu13"]\n'
        '[dependency-groups]\ndev=["pytest", {include-group="x"}]\n'
        '[tool.poetry.dependencies]\nnvidia-nvtx="1"\n[tool.poetry.group.t.dependencies]\ncuda_bindings="1"\n'
        '[tool.uv]\ndev-dependencies=["nvidia-cufft"]\n'
    )
    (proj / "requirements-dev.txt").write_text("nvidia-cusolver==1\nrequests\n")
    (proj / "Pipfile.lock").write_text(
        json.dumps({"default": {"nvidia-nvjitlink": {}}, "develop": {"pytest": {}}})
    )
    (proj / "broken.lock").write_text("x")
    (proj / "poetry.lock").write_text("not [ toml")
    node = proj / "node_modules/pkg"
    node.mkdir(parents=True)
    (node / "pyproject.toml").write_text('[project]\ndependencies=["nvidia-nvtx"]\n')
    found = walk.find_present(make_banned(tmp_path), tmp_path, [])
    assert {e["name"] for e in found} == {
        "nvidia-cudnn-cu13",
        "cuda-python",
        "nvidia-nccl-cu13",
        "nvidia-nvtx",
        "cuda_bindings",
        "nvidia-cufft",
        "nvidia-cusolver",
        "nvidia-nvjitlink",
    }
    assert {e["kind"] for e in found if e["name"] == "nvidia-cudnn-cu13"} == {"lockfile"}
    assert all("node_modules" not in e["where"] for e in found)


def test_deep_trees_are_cut_off(tmp_path: Path) -> None:
    deep = tmp_path / "src" / Path(*["d"] * (walk.MAX_DEPTH + 2))
    deep.mkdir(parents=True)
    (deep / "requirements.txt").write_text("nvidia-nvtx\n")
    assert walk.find_present(make_banned(tmp_path), tmp_path, []) == []


def test_caches(tmp_path: Path) -> None:
    uv = tmp_path / ".cache/uv"
    (uv / "wheels-v5/pypi/nvidia-cufft").mkdir(parents=True)
    (uv / "archive-v0/abc/nvidia_nvtx-13.0.dist-info").mkdir(parents=True)
    (uv / "archive-v0/abc/requests-2.0.dist-info").mkdir(parents=True)
    (uv / "archive-v0/plain-file").write_text("")
    pipw = tmp_path / ".cache/pip/wheels/a/b"
    pipw.mkdir(parents=True)
    (pipw / "nvidia_nccl_cu12-2.0-py3-none-any.whl").write_text("")
    (pipw / "requests-2.0-py3-none-any.whl").write_text("")
    (pipw / "notes.txt").write_text("")
    found = walk.find_present(make_banned(tmp_path), tmp_path, [])
    assert kinds(found) == {
        ("nvidia-cufft", "uv-cache"),
        ("nvidia_nvtx", "uv-cache"),
        ("nvidia_nccl_cu12", "pip-cache"),
    }


def test_scanned_items_by_source(tmp_path: Path) -> None:
    items = [
        Item(name="nvidia-cublas", source="pip-cache", verdict="nonfree"),
        Item(name="nvidia-utils", source="pacman", verdict="foss"),
        Item(name="cuda", source="pacman", verdict="nonfree"),
        Item(name="nvidia-thing", source="local-bin", verdict="nonfree"),
    ]
    found = walk.find_present(make_banned(tmp_path), tmp_path, items)
    assert {e["itemId"] for e in found} == {"pacman:cuda", "pip-cache:nvidia-cublas"}


def test_unreadable_and_missing_dirs_are_skipped(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src/pyvenv.cfg").write_text("")  # a venv with no site-packages
    assert walk.find_present(make_banned(tmp_path), tmp_path, []) == []


def test_scan_flags_items_and_strict_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    home = tmp_path / "scan-home"
    venv(home / "src/p/.venv", "nvidia_nvtx-13.0")
    monkeypatch.setattr(scan, "HOME", home)

    result = scan.run_scan({"pip-cache": scanned_items})
    verdicts = {i["id"]: i["verdict"] for i in result["items"]}
    # the ban never replaces the license verdict
    assert verdicts == {"pip-cache:nvidia-nvtx": "nonfree", "pacman:vim": "foss"}
    reasons = {i["id"]: i["reason"] for i in result["items"]}
    assert reasons["pip-cache:nvidia-nvtx"].startswith("BANNED (")
    assert "BANNED" not in reasons["pacman:vim"]
    assert {e["kind"] for e in result["banned_present"]} == {"venv", "item:pip-cache"}
    assert "banned present: 2" in scan.summary(result)
    monkeypatch.setattr(scan, "run_scan", lambda progress=None, full=False: result)
    assert scan.main([]) == 0
    plain = capsys.readouterr().out
    assert scan.main(["--strict"]) == 2
    assert capsys.readouterr().out == plain  # same JSON with or without --strict
    json.loads(plain)


def test_scan_strict_is_zero_when_clean(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    result = scan.run_scan({"pacman": clean_items})
    assert result["banned_present"] == []
    monkeypatch.setattr(scan, "run_scan", lambda progress=None, full=False: result)
    assert scan.main(["--strict"]) == 0
    assert json.loads(capsys.readouterr().out)["banned_present"] == []


def test_scan_reports_a_broken_list_as_an_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def broken(cls: object) -> None:
        raise scan.BannedConfigError("broken list")

    monkeypatch.setattr(scan.Banned, "load", classmethod(broken))
    errors: list[ScanError] = []
    assert scan.banned_present([], errors) == []
    assert errors == [ScanError("banned", "broken list")]


def test_agent_scratch_worktrees_keep_venvs_but_not_manifests(tmp_path: Path) -> None:
    tree = tmp_path / "src/app/.claude/worktrees/agent-1/tts"
    tree.mkdir(parents=True)
    (tree / "uv.lock").write_text('[[package]]\nname = "nvidia-nvtx"\n')
    venv(tree / ".venv", "nvidia_nvtx-13.0")
    found = walk.find_present(make_banned(tmp_path), tmp_path, [])
    assert kinds(found) == {("nvidia_nvtx", "venv")}
