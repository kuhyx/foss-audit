"""data/curated/: small files merged in filename order into the one curated dict."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from foss_audit.curated_files import CURATED_DIR, file_with, files, load

CAP = 15000  # the commit hook rejects any text file above this


def write(folder: Path, name: str, data: object) -> None:
    folder.mkdir(exist_ok=True)
    (folder / name).write_text(json.dumps(data))


def test_real_directory_files_stay_under_the_cap() -> None:
    names = [p.name for p in files(CURATED_DIR)]
    assert names[0] == "10-verdicts-01.json" and "30-banned.json" in names and "40-ranking.json" in names
    assert all(p.stat().st_size <= CAP for p in files(CURATED_DIR))
    assert not (CURATED_DIR.parent / "curated.json").exists()


def test_real_directory_merges_in_section_order() -> None:
    real = load()
    assert list(real) == ["_comment", "verdicts", "alternatives", "banned", "ranking"]
    assert list(real["verdicts"])[:2] == ["jdk*-openjdk", "jdk-openjdk"]
    assert set(real["banned"]) == {"_comment", "patterns", "exempt", "torch"}
    assert file_with(CURATED_DIR, "banned").name == "30-banned.json"


def test_glob_order_follows_file_order(tmp_path: Path) -> None:
    write(tmp_path, "20-b.json", {"verdicts": {"x*": ["foss", "late"]}, "alternatives": {"q": None}})
    write(
        tmp_path, "10-a.json", {"_comment": "c", "verdicts": {"z": ["foss", "z"], "xy": ["nonfree", "early"]}}
    )
    write(tmp_path, "05-list.json", {"extra": [1]})
    write(tmp_path, "30-list.json", {"extra": [2]})
    (tmp_path / "notes.txt").write_text("ignored")
    merged = load(tmp_path)
    assert list(merged["verdicts"]) == ["z", "xy", "x*"]
    assert merged["extra"] == [1, 2] and merged["alternatives"] == {"q": None}


def test_record_fields_continue_across_files(tmp_path: Path) -> None:
    write(tmp_path, "1.json", {"ranking": {"fit": ["a"], "reasons": {"a": "r"}}})
    write(tmp_path, "2.json", {"ranking": {"fit": ["b"], "effort": ["b"], "reasons": {"b": "s"}}})
    assert load(tmp_path)["ranking"] == {"fit": ["a", "b"], "reasons": {"a": "r", "b": "s"}, "effort": ["b"]}


@pytest.mark.parametrize(
    "later",
    [
        {"verdicts": {"a": ["foss", "again"]}},  # same glob twice: no silent override
        {"ranking": {"reasons": {"a": "again"}}},
        {"ranking": {"note": "x"}},
        {"_comment": "twice"},
        {"verdicts": ["not", "an", "object"]},
    ],
)
def test_repeats_are_errors(tmp_path: Path, later: dict[str, object]) -> None:
    first = {
        "_comment": "c",
        "verdicts": {"a": ["foss", "x"]},
        "ranking": {"reasons": {"a": "r"}, "note": "n"},
    }
    write(tmp_path, "1.json", first)
    write(tmp_path, "2.json", later)
    with pytest.raises(ValueError, match="already set by an earlier file"):
        load(tmp_path)


def test_single_file_and_broken_input(tmp_path: Path) -> None:
    one = tmp_path / "c.json"
    one.write_text(json.dumps({"verdicts": {}}))
    assert load(one) == {"verdicts": {}} and file_with(one, "verdicts") == one
    with pytest.raises(KeyError):
        file_with(one, "banned")
    one.write_text("[1]")
    with pytest.raises(ValueError, match="not an object"):
        load(one)
    with pytest.raises(OSError):
        load(tmp_path / "missing")
