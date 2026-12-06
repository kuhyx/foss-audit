"""scan_hf_models: hub repos licensed by their model card (canned API answers), torch checkpoints."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from foss_audit import cache_common, scan, scan_hf_models
from foss_audit import scan_hf_models as hf


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(hf, "HOME", tmp_path)
    monkeypatch.setattr(hf, "HUB", tmp_path / ".cache/huggingface/hub")
    monkeypatch.setattr(hf, "TORCH_HUB", tmp_path / ".cache/torch/hub/checkpoints")
    return tmp_path


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """Canned hub API answers by repo path ("models/org/name"); others fail like offline."""
    answers: dict[str, object] = {}

    def fetch(url: str) -> bytes:
        key = url.removeprefix(hf.API + "/")
        if key not in answers:
            raise OSError("offline")
        value = answers[key]
        return value if isinstance(value, bytes) else json.dumps(value).encode()

    monkeypatch.setattr(cache_common, "fetch_cached", fetch)
    return answers


def repo(home: Path, folder: str, blobs: dict[str, int] | None = None, ref: str | None = "a" * 40) -> Path:
    path = home / ".cache/huggingface/hub" / folder
    (path / "snapshots").mkdir(parents=True)
    if blobs is not None:
        (path / "blobs").mkdir()
        for name, size in blobs.items():
            (path / "blobs" / name).write_bytes(b"x" * size)
    if ref:
        (path / "refs").mkdir()
        (path / "refs/main").write_text(ref + "\n")
    return path


def by_name(items: list) -> dict:
    return {i.name: i for i in items}


def test_registered() -> None:
    assert scan.SCANNERS["hf-models"] is scan_hf_models.scan_hf_models


def test_card_licenses(home: Path, api: dict[str, object]) -> None:
    repo(home, "models--org--free", {"b1": 2048, "b2": 100})
    api["models/org/free"] = {"cardData": {"license": "apache-2.0"}}
    repo(home, "models--org--rail", ref=None)
    api["models/org/rail"] = {"cardData": {"license": "creativeml-openrail-m"}}
    repo(home, "models--org--flux")
    api["models/org/flux"] = {
        "cardData": {"license": "other", "license_name": "flux-1-dev-non-commercial-license"}
    }
    repo(home, "models--org--dual")
    api["models/org/dual"] = {"cardData": {"license": ["llama3", "mit"]}}
    repo(home, "models--org--tag")
    api["models/org/tag"] = {"cardData": None, "tags": ["text", "license:cc-by-nc-4.0"]}
    repo(home, "models--org--odd")
    api["models/org/odd"] = {"cardData": {"license": "other"}}
    repo(home, "models--org--none")
    api["models/org/none"] = []
    repo(home, "datasets--org--data")
    api["datasets/org/data"] = {"cardData": {"license": "cc0-1.0"}}
    repo(home, "models--org--offline")
    repo(home, "models--org--broken")
    api["models/org/broken"] = b"<html>"
    (home / ".cache/huggingface/hub/blobs").mkdir()
    (home / ".cache/huggingface/hub/version.txt").write_text("1")
    items = by_name(hf.scan_hf_models())
    free = items["org/free"]
    assert (free.verdict, free.license, free.version, free.source) == (
        "foss",
        "apache-2.0",
        "a" * 12,
        "hf-models",
    )
    assert free.note.startswith("2.1 KB on disk")
    assert free.removeCommand == "rm -rf ~/.cache/huggingface/hub/models--org--free"
    assert free.url == "https://huggingface.co/org/free"
    assert items["org/rail"].verdict == "nonfree" and "use-restricted" in items["org/rail"].reason
    assert items["org/rail"].version is None and items["org/rail"].note.startswith("0 B on disk")
    assert items["org/flux"].license == "flux-1-dev-non-commercial-license"
    assert (items["org/dual"].verdict, items["org/dual"].license) == ("foss", "llama3 OR mit")
    assert (items["org/tag"].verdict, items["org/tag"].license) == ("nonfree", "cc-by-nc-4.0")
    assert items["org/odd"].reason == "unrecognised model license: other"
    assert "names none" in items["org/none"].reason
    data = items["datasets/org/data"]
    assert (data.verdict, data.url) == ("foss", "https://huggingface.co/datasets/org/data")
    assert "fetch failed" in items["org/offline"].reason and items["org/offline"].license == ""
    assert "fetch failed" in items["org/broken"].reason
    assert len(items) == 10


def test_torch_checkpoints(home: Path, api: dict[str, object]) -> None:
    ckpt = home / ".cache/torch/hub/checkpoints"
    ckpt.mkdir(parents=True)
    (ckpt / "resnet50.pth").write_bytes(b"x" * (3 << 20))
    (ckpt / "sub").mkdir()
    (item,) = hf.scan_hf_models()
    assert (item.name, item.verdict, item.license) == ("torch-hub/resnet50.pth", "nonfree", "")
    assert item.note == "3.0 MB on disk"
    assert item.removeCommand == "rm -f ~/.cache/torch/hub/checkpoints/resnet50.pth"


def test_human_size() -> None:
    assert hf.human_size(5 << 30) == "5.0 GB"
