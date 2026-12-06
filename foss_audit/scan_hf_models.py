"""Scan downloaded model weights: the Hugging Face hub cache and torch hub checkpoints.

Every `~/.cache/huggingface/hub/models--<org>--<name>` (and `datasets--*`) is one item,
licensed by its model card on huggingface.co (`cardData.license`, its `license_name`
when that is "other", else a `license:` tag), fetched once through `fetch_cached`.
Offline, the license is unknown and the reason says the lookup failed.

Weights licenses are judged on their own terms: OpenRAIL, Llama, Gemma, CC-BY-NC,
FLUX.1-dev and Stability community licenses restrict use, so they are non-free;
only licenses from the free list below are `foss`. A torch hub checkpoint carries no
license at all: unknown, best effort.
"""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from foss_audit import cache_common, progress
from foss_audit.model import NO_LICENSE, Item, Verdict
from foss_audit.remove_cmd import shell_path

HOME = Path.home()
HUB = HOME / ".cache/huggingface/hub"
TORCH_HUB = HOME / ".cache/torch/hub/checkpoints"
API = "https://huggingface.co/api"
WORKERS = 8
# Hugging Face license ids (huggingface.co/docs/hub/repositories-licenses) that are free.
FREE_IDS = re.compile(
    r"(?i)^(apache-2\.0|mit|bsd(-[\w.-]+)?|bsl-1\.0|cc0-1\.0|cc-by-[\d.]+|cc-by-sa-[\d.]+|gpl(-[\d.]+)?|lgpl(-[\w.]+)?"
    r"|agpl-3\.0|mpl-2\.0|epl-[\d.]+|ecl-2\.0|afl-3\.0|osl-3\.0|isc|zlib|unlicense|wtfpl|artistic-2\.0|odc-by|odbl"
    r"|pddl|cdla-permissive-[\d.]+|cdla-sharing-1\.0|postgresql|ofl-1\.1|eupl-1\.[12]|ncsa|etalab-2\.0)$"
)
# Use-restricted "responsible AI" and vendor model licenses: why they are not free.
RESTRICTED = re.compile(
    r"(?i)openrail|bigscience|creativeml|llama|gemma|deepfloyd|faipl|cc-by-nc|non-?commercial|stability|flux"
    r"|research|apple-a|c-uda"
)


def human_size(size: int) -> str:
    """Bytes as `12.3 GB` / `456 MB` / `7 KB`."""
    for unit, scale in (("GB", 1 << 30), ("MB", 1 << 20), ("KB", 1 << 10)):
        if size >= scale:
            return f"{size / scale:.1f} {unit}"
    return f"{size} B"


def blobs_size(folder: Path) -> int:
    """Total size of the files in a repo's blobs dir (what `du` counts; snapshots only link there)."""
    blobs = folder / "blobs"
    return sum(p.stat().st_size for p in blobs.iterdir() if p.is_file()) if blobs.is_dir() else 0


def card_license(info: dict[str, Any]) -> str:
    """The card's license id: `license_name` for "other", else the license, else a `license:` tag."""
    card = info.get("cardData") or {}
    lic = card.get("license")
    if isinstance(lic, list):
        lic = " OR ".join(str(x) for x in lic)
    if lic == "other" and card.get("license_name"):
        return str(card["license_name"])
    if lic:
        return str(lic)
    tags = [str(t).removeprefix("license:") for t in info.get("tags") or [] if str(t).startswith("license:")]
    return " OR ".join(tags)


def judge(license_id: str) -> tuple[Verdict, str]:
    """Verdict for a weights license (an `A OR B` takes the free option when there is one)."""
    if not license_id:
        return "nonfree", f"{NO_LICENSE}: the model card names none"
    if any(FREE_IDS.match(part.strip()) for part in license_id.split(" OR ")):
        return "foss", ""
    if RESTRICTED.search(license_id):
        return "nonfree", f"use-restricted model license {license_id} (not OSI/FSF free)"
    return "nonfree", f"unrecognised model license: {license_id}"


def lookup(kind: str, repo_id: str) -> tuple[str, str]:
    """(license, "") from the hub API; ("", why) when the lookup fails."""
    url = f"{API}/{kind}/{repo_id}"
    try:
        info = json.loads(cache_common.fetch_cached(url))
    except (OSError, ValueError) as err:
        return "", f"license unknown: fetch failed for {url} ({err})"
    return card_license(info if isinstance(info, dict) else {}), ""


def repo_of(folder: Path) -> tuple[str, str]:
    """("models" | "datasets", "<org>/<name>") from `models--org--name`."""
    kind, _, rest = folder.name.partition("--")
    return kind, rest.replace("--", "/", 1)


def hub_item(folder: Path, answer: tuple[str, str]) -> Item:
    """One hub repo: its card license, size on disk and `rm -rf`."""
    kind, repo_id = repo_of(folder)
    lic, failed = answer
    verdict, reason = judge(lic)
    if failed:
        verdict, reason = "nonfree", failed
    ref = folder / "refs/main"
    version = ref.read_text().strip()[:12] if ref.is_file() else None
    path = repo_id if kind == "models" else f"datasets/{repo_id}"
    return Item(
        name=path,
        source="hf-models",
        verdict=verdict,
        version=version,
        license=lic,
        reason=reason,
        url=f"https://huggingface.co/{path}",
        note=f"{human_size(blobs_size(folder))} on disk; license from the card at {API}/{kind}/{repo_id}",
        removeCommand=f"rm -rf {shell_path(folder, HOME)}",
    )


def torch_item(path: Path) -> Item:
    """A torch hub checkpoint: a bare weights file, license unknown."""
    return Item(
        name=f"torch-hub/{path.name}",
        source="hf-models",
        verdict="nonfree",
        license="",
        reason=f"{NO_LICENSE}: a torch hub checkpoint carries no license or model card",
        note=f"{human_size(path.stat().st_size)} on disk",
        removeCommand=f"rm -f {shell_path(path, HOME)}",
    )


def scan_hf_models() -> list[Item]:
    """Every cached hub model/dataset repo and torch hub checkpoint."""
    repos = sorted(
        p for p in HUB.glob("*--*") if p.is_dir() and p.name.split("--")[0] in {"models", "datasets"}
    )
    checkpoints = sorted(p for p in TORCH_HUB.glob("*") if p.is_file()) if TORCH_HUB.is_dir() else []
    shared = progress.counter("hf-models")
    shared.add_total(len(repos))
    with ThreadPoolExecutor(WORKERS) as pool:
        answers = list(pool.map(lambda p: lookup(*repo_of(p)), repos))
    items = []
    for folder, answer in zip(repos, answers, strict=True):
        shared.advance()
        items.append(hub_item(folder, answer))
    return items + [torch_item(p) for p in checkpoints]
