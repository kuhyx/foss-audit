"""The item cap: saved snapshot, only new names count, the shim gate and the timer's check."""

from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from banned_helpers import make_banned, write_curated

from foss_audit import cap, cap_resolve, fold, scan_runner
from foss_audit.banned import approvals, check, cli
from foss_audit.cap import scan_snapshot as real_scan_snapshot
from foss_audit.cap_request import Want
from foss_audit.model import Item


@pytest.fixture(autouse=True)
def quiet(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    sent: list[list[str]] = []
    monkeypatch.setattr(cap.subprocess, "run", lambda cmd, **_: sent.append(cmd))
    monkeypatch.setattr(approvals, "human_terminal", lambda: False)
    return sent


CAP = 6000  # data/cap.json


def seed(count: int, known: dict[str, set[str]]) -> None:
    cap.save(cap.Snapshot(count, 1e12, known))


def test_limit_reads_data_cap_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert cap.limit() == CAP  # the real file
    monkeypatch.setattr(cap, "CAP_FILE", tmp_path / "cap.json")
    (tmp_path / "cap.json").write_text('{"maxItems": 7}')
    assert cap.limit() == 7


def test_scan_snapshot_folds_one_worker_and_keeps_the_names(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[int] = []

    def run_sources(scanners: object, state: object, workers: int) -> tuple[list[Item], list[object]]:
        seen.append(workers)
        return [
            Item(name="Requests", source="pip-cache", verdict="foss"),
            Item(name="x", source="docker", verdict="foss"),
        ], []

    monkeypatch.setattr(scan_runner, "run_sources", run_sources)
    monkeypatch.setattr(fold, "fold", lambda items: items)
    snap = real_scan_snapshot(5.0)
    assert (snap.count, snap.at, snap.known, seen) == (2, 5.0, {"pypi": {"requests"}}, [cap.CAP_WORKERS])


def test_current_scans_once_then_trusts_the_snapshot_while_fresh(cap_count: list[int]) -> None:
    cap_count[0] = 42
    assert cap.current(now=1000.0).count == 42
    cap_count[0] = 99
    assert cap.current(now=1000.0 + cap.MAX_AGE_S - 1).count == 42
    assert cap.current(now=1000.0 + cap.MAX_AGE_S).count == 99
    assert json.loads(cap.COUNT_FILE.read_text()) == {"count": 99, "at": 1000.0 + cap.MAX_AGE_S, "known": {}}


@pytest.mark.parametrize(
    "body", ["{", '{"at": 1, "count": 1}', '{"count": 1, "at": null, "known": {}}', "[]"]
)
def test_current_rescans_on_a_broken_or_old_file(cap_count: list[int], body: str) -> None:
    cap.COUNT_FILE.parent.mkdir(parents=True)
    cap.COUNT_FILE.write_text(body)
    cap_count[0] = 5
    assert cap.current().count == 5


def test_refusal_names_the_new_packages_past_the_cap() -> None:
    assert cap.refusal(4999, ["a"], 5000, "pip") is None
    text = cap.refusal(4999, list("abcdefgh"), 5000, "yay")
    assert text is not None
    assert "adds 8 new (a, b, c, d, e, f and 2 more)" in text and "cap of 5000" in text
    assert "adds 1 new (z)," in (cap.refusal(5000, ["z"], 5000, "pip") or "")


def test_gate_counts_only_names_the_scan_has_not_seen() -> None:
    assert cap.gate(None, "pip") is None
    assert cap.gate(Want("pypi", ()), "pip") is None
    assert not cap.COUNT_FILE.exists()  # no scan for a call that fetches nothing
    seed(CAP, {"pypi": {"requests"}})
    assert cap.gate(Want("pypi", ("Requests",)), "pip") is None  # cached already: no new item
    assert cap.gate(Want("npm", ("requests",)), "npm") is not None  # another ecosystem's name is new
    seed(CAP - 2, {"pypi": {"requests"}})
    assert cap.gate(Want("pypi", ("a", "requests")), "pip") is None
    assert cap.gate(Want("pypi", ("a",)), "pip") is None  # counted by the call before
    assert cap.gate(Want("pypi", ("b", "c")), "pip") is not None
    saved = json.loads(cap.COUNT_FILE.read_text())
    assert saved["count"] == CAP - 1 and saved["known"]["pypi"] == ["a", "requests"] and saved["at"] == 1e12


def test_notify_survives_a_missing_notify_send(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_: object, **__: object) -> None:
        raise subprocess.TimeoutExpired("notify-send", 10)

    monkeypatch.setattr(cap.subprocess, "run", boom)
    cap.notify("x")


def test_main_prints_and_notifies_only_over_the_cap(
    cap_count: list[int], quiet: list[list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    cap_count[0] = CAP
    assert cap.main([]) == 0
    cap_count[0] = CAP + 1
    assert cap.main([]) == 0  # the saved count is still fresh
    assert cap.main(["--fresh"]) == 1
    assert capsys.readouterr().out == f"{CAP}/{CAP}\n{CAP}/{CAP}\n{CAP + 1}/{CAP}\n"
    assert quiet[-1][-1] == f"{CAP + 1} items installed, over the cap of {CAP}"


def test_shim_refuses_only_new_names_past_the_cap(
    tmp_path: Path, quiet: list[list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    banned, log = make_banned(tmp_path), tmp_path / "approvals.log"
    seed(CAP, {"pypi": {"requests"}, "npm": {"left-pad"}})
    assert check.run_shim_check("pip3", ["install", "flask"], log, banned) == 1
    assert "adds 1 new (flask)" in capsys.readouterr().err
    assert quiet
    assert check.run_shim_check("pip3", ["install", "requests"], log, banned) == 0
    assert check.run_shim_check("pip", ["install", "--dry-run", "flask"], log, banned) == 0
    assert check.run_shim_check("pacman", ["-Syu"], log, banned) == 0  # an upgrade names no package
    assert check.run_shim_check("npm", ["install", "left-pad@1"], log, banned) == 0  # no ban check for npm
    assert check.run_shim_check("cargo", ["install", "ripgrep"], log, banned) == 1


def test_shim_applies_the_cap_after_an_approval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    banned, log = make_banned(tmp_path), tmp_path / "approvals.log"
    monkeypatch.setattr(approvals, "prompt_approve", lambda pkg, path, _: approvals.record(pkg, path))
    seed(CAP, {})
    assert check.run_shim_check("pip", ["install", "nvidia-cufft"], log, banned) == 1
    seed(0, {})
    assert check.run_shim_check("pip", ["install", "nvidia-cufft"], log, banned) == 0


def test_cli_check_fails_closed_when_the_count_breaks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(at: float) -> cap.Snapshot:
        raise RuntimeError("scan broke")

    monkeypatch.setattr(cap, "scan_snapshot", boom)
    curated = write_curated(tmp_path / "c.json")
    argv = [
        "--curated",
        str(curated),
        "--approvals",
        str(tmp_path / "a.log"),
        "check",
        "pip",
        "--",
        "install",
        "x",
    ]
    assert cli.main(argv) == 3
    assert "RuntimeError: scan broke" in capsys.readouterr().err


def test_gate_resolves_only_new_names_and_counts_their_deps(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[list[str]] = []

    def deps(names: list[str]) -> list[str]:
        asked.append(names)
        return [*names, "Werkzeug", "click", "requests"]

    monkeypatch.setattr(cap_resolve, "RESOLVERS", {"pypi": deps})
    seed(CAP - 3, {"pypi": {"requests", "jinja2"}})
    assert cap.gate(Want("pypi", ("requests",)), "pip") is None
    assert asked == []  # nothing new: nothing to resolve
    assert cap.gate(Want("pypi", ("flask", "jinja2")), "pip") is None  # flask, werkzeug, click: 3 fit
    assert asked == [["flask"]]
    assert sorted(cap.load().known["pypi"]) == ["click", "flask", "jinja2", "requests", "werkzeug"]
    stop = cap.gate(Want("pypi", ("django",)), "pip")
    assert stop is not None and "adds 1 new (django)" in stop  # its deps are all known now


def test_hook_gates_the_transaction_on_the_saved_count_however_old(
    monkeypatch: pytest.MonkeyPatch, quiet: list[list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    cap.save(cap.Snapshot(CAP, 1.0, {"pacman": {"zsh"}}))  # decades old: still used, no rescan
    monkeypatch.setattr(cap, "scan_snapshot", lambda at: pytest.fail("rescan inside pacman"))
    monkeypatch.setattr(sys, "stdin", io.StringIO("zsh\n\n"))
    assert cap.main(["hook"]) == 0
    monkeypatch.setattr(sys, "stdin", io.StringIO("zsh\nfish\n"))
    assert cap.main(["hook"]) == 1
    assert "this pacman call adds 1 new (fish)" in capsys.readouterr().err
    assert quiet and "fish" in quiet[-1][-1]
