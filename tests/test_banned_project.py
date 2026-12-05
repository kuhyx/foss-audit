"""Project syncs: `uv sync`/`uv run`/`pip install -e .` install what the project declares and locks."""

from __future__ import annotations

from pathlib import Path

import pytest
from banned_helpers import make_banned

from foss_audit.banned import check, parse, project

CPU = "https://download.pytorch.org/whl/cpu"
ML_PROJECT = (
    '[project]\nname = "m"\ndependencies = ["requests"]\n[project.optional-dependencies]\nml = ["torch==2"]\n'
)


def projects(manager: str, argv: list[str], cwd: Path) -> list[str]:
    return parse.request_for(parse.Invocation(manager, argv), str(cwd)).projects


@pytest.fixture
def ml(tmp_path: Path) -> Path:
    root = tmp_path / "mangatl"
    (root / "src/pkg").mkdir(parents=True)
    (root / "pyproject.toml").write_text(ML_PROJECT)
    return root


def test_which_calls_install_a_project(ml: Path, tmp_path: Path) -> None:
    deep = ml / "src/pkg"
    assert projects("uv", ["sync", "--extra", "ml"], deep) == [str(ml)]  # nearest pyproject upward
    assert projects("uv", ["run", "pytest"], ml) == [str(ml)]
    assert projects("uv", ["add", "requests"], ml) == [str(ml)]
    assert projects("uv", ["sync", "--project", "mangatl"], tmp_path) == [str(ml)]
    assert projects("uv", ["run", "--directory=mangatl", "x"], tmp_path) == [str(ml)]
    assert projects("uv", ["run", "--no-project", "x.py"], ml) == []
    assert projects("uv", ["sync"], tmp_path) == []  # no pyproject anywhere up to /
    assert projects("uv", ["lock"], ml) == []
    assert projects("poetry", ["install"], ml) == [str(ml)]
    assert projects("poetry", ["show"], ml) == []
    assert projects("pipx", ["install", "x"], ml) == []
    assert projects("pip", ["install", ".[ml]"], ml) == [str(ml)]
    assert projects("pip", ["install", "-e", "../mangatl"], ml) == [str(ml)]
    assert projects("uv", ["pip", "install", "-e.[ml]"], ml) == [str(ml)]
    assert projects("pip", ["install", "./nowhere", "git+https://h/r.git", "requests"], ml) == []


def test_expand_reads_declared_and_locked_names(ml: Path) -> None:
    (ml / "uv.lock").write_text('[[package]]\nname = "nvidia-cublas"\n[[package]]\nversion = "1"\n')
    (ml / "poetry.lock").write_text("not = [toml")
    req = project.expand(parse.Request(names=["x"], indexes=["I"], projects=[str(ml)]))
    assert req.names == ["x", "requests", "torch", "nvidia-cublas"]
    assert (req.indexes, req.projects) == (["I"], [str(ml)])
    assert project.project_names(ml / "missing") == []


def test_project_sync_with_default_torch_is_refused(
    ml: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    banned, log = make_banned(tmp_path), tmp_path / "a.log"
    for var in (*parse.INDEX_ENV, "UV_TORCH_BACKEND"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(ml / "src/pkg")
    assert check.run_shim_check("uv", ["sync", "--extra", "ml"], log, banned) == 1
    assert check.run_shim_check("uv", ["run", "--no-project", "x.py"], log, banned) == 0
    # The CPU index in the project's own pyproject (not the cwd's) makes torch fine for uv...
    (ml / "pyproject.toml").write_text(ML_PROJECT + f'[[tool.uv.index]]\nurl = "{CPU}"\nexplicit = true\n')
    assert check.run_shim_check("uv", ["sync", "--extra", "ml"], log, banned) == 0
    # ...but not for pip, which ignores [tool.uv], nor when the lock already pins a CUDA wheel.
    monkeypatch.chdir(ml)
    assert check.run_shim_check("pip", ["install", "-e", ".[ml]"], log, banned) == 1
    (ml / "uv.lock").write_text('[[package]]\nname = "nvidia-nvtx"\n')
    assert check.run_shim_check("uv", ["sync"], log, banned) == 1
