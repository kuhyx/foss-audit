"""fold: project-deps versions a package cache already judges are folded into that cache's item."""

from __future__ import annotations

from typing import Any

from foss_audit import scan
from foss_audit.fold import ecosystem, fold
from foss_audit.model import Item


def dep(name: str, version: str, note: str = "pypi package", **kw: Any) -> Item:
    kw.setdefault("verdict", "foss")
    return Item(name=name, source="project-deps", version=version, note=note, requiredBy=["~/src/a"], **kw)


def cache(name: str, version: str, source: Any = "pip-cache", verdict: Any = "nonfree") -> Item:
    return Item(name=name, source=source, verdict=verdict, version=version, requiredBy=["~/src/z"])


def test_ecosystem_from_note() -> None:
    assert ecosystem(dep("x", "1", note="npm package; license from y")) == "npm"
    assert ecosystem(dep("x", "1", note="license from y")) == ""


def test_same_version_shows_once_with_the_cache_verdict() -> None:
    torch = cache("torch", "2.5.1, 2.4.0")
    items = fold([dep("torch", "2.5.1", verdict="foss"), torch, cache("other", "1")])
    assert [i.id for i in items] == ["pip-cache:torch", "pip-cache:other"]
    assert torch.verdict == "nonfree" and torch.requiredBy == ["~/src/a", "~/src/z"]


def test_pep503_names_and_suffixed_npm_names() -> None:
    pypi = dep("Typing_Extensions", "4.0")
    npm = dep("six [npm]", "1.0.0", note="npm package")
    npm_cache = cache("six", "1.0.0", source="npm-cache")
    items = fold([pypi, cache("typing-extensions", "4.0"), npm, npm_cache, cache("six", "1.0.0")])
    assert pypi not in items and npm not in items
    assert npm_cache.requiredBy == ["~/src/a", "~/src/z"]


def test_other_ecosystem_or_source_or_version_is_kept() -> None:
    kept = [
        dep("serde", "1.0", note="cargo package"),
        dep("lodash", "4.0", note="npm package"),
        dep("x", "1", note="no ecosystem"),
    ]
    others = [cache("serde", "1.0"), cache("lodash", "3.0", source="npm-cache"), cache("x", "1")]
    assert fold(kept + others) == kept + others


def test_partial_fold_keeps_the_rest_and_rejudges() -> None:
    note = "pypi package; licenses differ by version: 2.0 BUSL-1.1; 1.0 MIT; license from x"
    item = dep("lib", "2.0, 1.0", note=note, verdict="nonfree", license="BUSL-1.1", reason="BUSL-1.1")
    fold([item, cache("lib", "2.0")])
    assert (item.version, item.verdict, item.license, item.reason) == ("1.0", "foss", "MIT", "")
    assert item.note.endswith("; 2.0 judged in pip-cache")


def test_rejudge_names_the_worst_kept_version() -> None:
    note = "pypi package; licenses differ by version: 3.0 MIT; 2.0 ?; 1.0 BUSL-1.1; license from x"
    item = dep("lib", "3.0, 2.0, 1.0", note=note, verdict="nonfree", reason="1.0: BUSL-1.1")
    fold([item, cache("lib", "1.0")])
    assert item.verdict == "nonfree" and item.reason.startswith("2.0: no license")
    newest = dep(
        "lib", "2.0, 1.0", note="pypi package; licenses differ by version: 2.0 ?; 1.0 MIT", verdict="nonfree"
    )
    fold([newest, cache("lib", "2.0")])
    assert newest.verdict == "foss"
    worst_first = dep(
        "lib",
        "2.0, 1.0",
        note="pypi package; licenses differ by version: 2.0 ?; 1.0 BUSL-1.1",
        verdict="nonfree",
    )
    fold([worst_first, cache("lib", "1.0")])
    assert worst_first.verdict == "nonfree" and worst_first.reason == ""


def test_verdict_holds_when_licenses_agree_or_the_item_is_free() -> None:
    same = dep("lib", "2.0, 1.0", verdict="nonfree", reason="no license")
    fold([same, cache("lib", "2.0")])
    assert same.verdict == "nonfree" and same.version == "1.0"
    free = dep("lib", "2.0, 1.0", note="pypi package; licenses differ by version: 2.0 MIT; 1.0 BSD")
    fold([free, cache("lib", "2.0")])
    assert free.verdict == "foss" and free.license == ""


def project_deps_six() -> list[Item]:
    return [dep("six", "1.16")]


def pip_cache_six() -> list[Item]:
    return [cache("six", "1.16", verdict="foss")]


def test_run_scan_folds_before_curation() -> None:
    result = scan.run_scan({"project-deps": project_deps_six, "pip-cache": pip_cache_six})
    assert result["errors"] == []
    assert [i["id"] for i in result["items"]] == ["pip-cache:six"]
    assert result["items"][0]["requiredBy"] == ["~/src/a", "~/src/z"]
