"""Fold project-deps into the package caches that already judge the same versions.

A package in a ~/src venv or node_modules is usually also in pip's/uv's or
pnpm's/npm's cache, read from another copy and possibly resolved differently.
Scanners run in separate processes, so `run_scan` folds after `run_sources` and
before curated verdicts: every project-deps version a covering source lists
(PEP 503 names for PyPI) is dropped and the repos join that source's
`requiredBy`; an item with no version left is dropped. When the dropped version
set a non-free verdict, the rest are judged again from the "licenses differ by
version" note (to_items writes it when they differ; when they agree the verdict
holds for any of them).
"""

from __future__ import annotations

from foss_audit.licenses import classify_text
from foss_audit.model import Item, Source
from foss_audit.scan_cache_pip_meta import norm
from foss_audit.scan_project_deps_locks import CARGO, NPM, PYPI

PROJECT: Source = "project-deps"
COVER: dict[str, tuple[str, ...]] = {
    PYPI: ("pip-user", "pipx", "uv-tool", "pip-cache"),
    NPM: ("npm-global", "npm-cache", "bun-cache", "yarn-cache"),
    CARGO: ("cargo-cache",),
}
DIFFER = "licenses differ by version: "
SEVERITY = {"foss": 0, "foss-partial": 1, "nonfree": 2}


def ecosystem(item: Item) -> str:
    """The ecosystem project-deps put first in the note ("" when none)."""
    head = item.note.split(";", 1)[0]
    return next((eco for eco in COVER if head == f"{eco} package"), "")


def key(eco: str, name: str) -> str:
    bare = name.removesuffix(f" [{eco}]")
    return norm(bare) if eco == PYPI else bare


def versions(item: Item) -> list[str]:
    return [v for v in (item.version or "").split(", ") if v]


def differing(item: Item, mine: list[str]) -> dict[str, str]:
    """version -> license, from the note's "licenses differ by version" segment."""
    _, found, rest = item.note.partition(DIFFER)
    licenses: dict[str, str] = {}
    for part in rest.split("; ") if found else []:
        version, _, lic = part.partition(" ")
        if version not in mine:
            break
        licenses[version] = "" if lic == "?" else lic
    return licenses


def worst_version(item: Item, mine: list[str]) -> str:
    """The version that set the verdict: named first in the reason, else the newest."""
    head, sep, _ = item.reason.partition(": ")
    return head if sep and head in mine else mine[0]


def rejudge(item: Item, mine: list[str], kept: list[str]) -> None:
    """Judge the kept versions again when the dropped one set a non-free verdict."""
    licenses = differing(item, mine)
    if item.verdict == "foss" or worst_version(item, mine) in kept or not licenses:
        return
    judged = [(classify_text(licenses[v]), v) for v in kept]
    (verdict, reason), worst = max(judged, key=lambda j: SEVERITY[j[0][0]])
    item.verdict, item.license = verdict, licenses[kept[0]]
    item.reason = reason if worst == kept[0] or verdict == "foss" else f"{worst}: {reason}"


def fold(items: list[Item]) -> list[Item]:
    """`items` with project-deps versions other sources already judge folded into them."""
    covers: dict[tuple[str, str], list[Item]] = {}
    for item in items:
        for eco, sources in COVER.items():
            if item.source in sources:
                covers.setdefault((eco, key(eco, item.name)), []).append(item)
    kept_items: list[Item] = []
    for item in items:
        eco = ecosystem(item) if item.source == PROJECT else ""
        cover = covers.get((eco, key(eco, item.name)), []) if eco else []
        mine = versions(item)
        taken = [c for c in cover if set(versions(c)) & set(mine)]
        if not taken:
            kept_items.append(item)
            continue
        held = {v for c in taken for v in versions(c)}
        for other in taken:
            other.requiredBy = sorted({*other.requiredBy, *item.requiredBy})
        kept = [v for v in mine if v not in held]
        if not kept:
            continue
        gone = ", ".join(v for v in mine if v in held)
        rejudge(item, mine, kept)
        item.version = ", ".join(kept)
        item.note = f"{item.note}; {gone} judged in {', '.join(sorted({c.source for c in taken}))}"
        kept_items.append(item)
    return kept_items
