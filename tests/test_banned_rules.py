"""Matcher, exemptions, torch rule and the data/curated/ loader."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from banned_helpers import TORCH_CMD, make_banned, write_curated

from foss_audit.banned.rules import CURATED_PATH, Banned, BannedConfigError, norm


def test_norm_collapses_separators_and_case() -> None:
    assert norm(" NVIDIA_CuBLAS.cu12 ") == "nvidia-cublas-cu12"


@pytest.mark.parametrize(
    "name", ["nvidia-cublas-cu12", "NVIDIA_cudnn_cu13", "cuda-python", "cuda_bindings", "python-pytorch"]
)
def test_banned_names_match(tmp_path: Path, name: str) -> None:
    assert make_banned(tmp_path).match(name) is not None


@pytest.mark.parametrize(
    "name",
    [
        "requests",
        "nvidia-open-dkms",
        "nvidia-utils",
        "nvidia-settings",
        "lib32-nvidia-utils",
        "Nvidia_Utils",
        "cudatext",
    ],
)
def test_other_names_pass(tmp_path: Path, name: str) -> None:
    assert make_banned(tmp_path).match(name) is None


def test_torch_needs_the_cpu_index(tmp_path: Path) -> None:
    banned = make_banned(tmp_path)
    block = banned.block_for("Torch", [], "pip")
    assert block is not None
    assert block.command == TORCH_CMD
    assert banned.block_for("torch", ["https://download.pytorch.org/whl/cpu/"], "pip") is None
    assert banned.block_for("torch", ["torch-backend:cpu"], "uv") is None
    assert banned.block_for("torch", [], "pacman") is None
    assert banned.block_for("requests", [], "pip") is None


def test_blocks_lists_each_package_once(tmp_path: Path) -> None:
    blocks = make_banned(tmp_path).blocks(["nvidia-nccl-cu12", "NVIDIA_nccl_cu12", "", "requests"], [], "pip")
    assert [b.pkg for b in blocks] == ["nvidia-nccl-cu12"]


def test_load_errors_are_config_errors(tmp_path: Path) -> None:
    for text in ("{", json.dumps({"verdicts": {}}), json.dumps({"banned": {"patterns": [1], "exempt": []}})):
        bad = tmp_path / "bad.json"
        bad.write_text(text)
        with pytest.raises(BannedConfigError):
            Banned.load(bad)
    with pytest.raises(BannedConfigError):
        Banned.load(tmp_path / "missing.json")


def test_torchless_section_loads(tmp_path: Path) -> None:
    banned = Banned.load(write_curated(tmp_path / "c.json", {"patterns": [], "exempt": []}))
    assert banned.block_for("torch", [], "pip") is None


def test_the_real_list_has_the_seed_rules() -> None:
    banned = Banned.load(CURATED_PATH)
    globs = {g for g, _ in banned.patterns}
    assert {"nvidia-*", "cuda-*", "cuda_*", "python-pytorch"} <= globs
    assert banned.exempt == {"nvidia-open-dkms", "nvidia-utils", "nvidia-settings", "lib32-nvidia-utils"}
    assert all(banned.match(n) is None for n in banned.exempt)
    assert banned.match("nvidia-cublas-cu12") and banned.match("cuda_bindings")
    assert "onnxruntime" in banned.torch.command and "--index-url" not in banned.torch.command
