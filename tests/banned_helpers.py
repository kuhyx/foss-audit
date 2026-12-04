"""Shared fixtures for the banned-package tests: a small ban list and an approvals file."""

from __future__ import annotations

import json
from pathlib import Path

from foss_audit.banned.rules import Banned

TORCH_CMD = "pip install torch --index-url https://download.pytorch.org/whl/cpu"
SECTION = {
    "patterns": [
        {"glob": "nvidia-*", "reason": "cuda wheels"},
        {"glob": "cuda-*", "reason": "cuda wheels"},
        {"glob": "cuda_*", "reason": "cuda wheels"},
        {"glob": "cuda", "reason": "toolkit"},
        {"glob": "python-pytorch", "reason": "pulls MKL"},
    ],
    "exempt": ["nvidia-open-dkms", "nvidia-utils", "nvidia-settings", "lib32-nvidia-utils"],
    "torch": {
        "names": ["torch", "torchvision"],
        "cpuIndex": "https://download.pytorch.org/whl/cpu",
        "command": TORCH_CMD,
        "reason": "default torch pulls nvidia-*",
    },
}


def write_curated(path: Path, section: object = SECTION) -> Path:
    path.write_text(json.dumps({"verdicts": {}, "alternatives": {}, "banned": section}, indent=2) + "\n")
    return path


def make_banned(tmp_path: Path) -> Banned:
    return Banned.load(write_curated(tmp_path / "curated.json"))
