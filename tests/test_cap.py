"""The item cap: cached count, refusal at the cap, the shim gate and the timer's check."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from banned_helpers import make_banned, write_curated

from foss_audit import cap, scan
from foss_audit.banned import approvals, check, cli
from foss_audit.cap import scan_count as real_scan_count


@pytest.fixture(autouse=True)
def quiet(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    sent: list[list[str]] = []
    monkeypatch.setattr(cap.subprocess, "run", lambda cmd, **_: sent.append(cmd))
    monkeypatch.setattr(approvals, "human_terminal", lambda: False)
    return sent


def test_limit_reads_data_cap_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert cap.limit() == 5000  # the real file
    monkeypatch.setattr(cap, "CAP_FILE", tmp_path / "cap.json")
    (tmp_path / "cap.json").write_text('{"maxItems": 7}')
    assert cap.limit() == 7


def test_scan_count_counts_the_scan_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scan, "run_scan", lambda: {"items": [{}, {}, {}]})
    assert real_scan_count() == 3


def test_current_scans_once_then_trusts_the_cache_while_fresh(cap_count: list[int]) -> None:
    cap_count[0] = 42
    assert cap.current(now=1000.0) == 42
    cap_count[0] = 99
    assert cap.current(now=1000.0 + cap.MAX_AGE_S - 1) == 42
    assert cap.current(now=1000.0 + cap.MAX_AGE_S) == 99
    assert json.loads(cap.COUNT_FILE.read_text()) == {"count": 99, "at": 1000.0 + cap.MAX_AGE_S}


@pytest.mark.parametrize("body", ["{", '{"at": 1}', '{"count": 1, "at": null}', "[]"])
def test_current_rescans_on_a_broken_cache(cap_count: list[int], body: str) -> None:
    cap.COUNT_FILE.parent.mkdir(parents=True)
    cap.COUNT_FILE.write_text(body)
    cap_count[0] = 5
    assert cap.current() == 5


def test_refusal_starts_at_the_cap() -> None:
    assert cap.refusal(4999, 5000, "pip") is None
    text = cap.refusal(5000, 5000, "yay")
    assert text is not None
    assert "5000 items" in text and "yay" in text


def test_gate_lets_reads_through_and_counts_each_allowed_install(cap_count: list[int]) -> None:
    assert cap.gate([], "pip") is None
    assert not cap.COUNT_FILE.exists()  # no scan for a call that installs nothing
    cap_count[0] = 4998
    assert cap.gate(["a"], "pip") is None
    assert cap.gate(["b"], "pip") is None  # 4999 cached
    assert cap.gate(["c"], "pip") is not None  # 5000 cached: refused, count unchanged
    assert json.loads(cap.COUNT_FILE.read_text())["count"] == 5000


def test_notify_survives_a_missing_notify_send(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_: object, **__: object) -> None:
        raise subprocess.TimeoutExpired("notify-send", 10)

    monkeypatch.setattr(cap.subprocess, "run", boom)
    cap.notify("x")


def test_main_prints_and_notifies_only_over_the_cap(
    cap_count: list[int], quiet: list[list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    cap_count[0] = 5000
    assert cap.main([]) == 0
    assert capsys.readouterr().out == "5000/5000\n"
    cap_count[0] = 5001
    assert cap.main([]) == 0  # cached 5000 still fresh
    assert cap.main(["--fresh"]) == 1
    assert capsys.readouterr().out == "5000/5000\n5001/5000\n"
    assert quiet[-1][-1] == "5001 items installed, over the cap of 5000"


def test_shim_refuses_an_install_at_the_cap(
    tmp_path: Path, cap_count: list[int], quiet: list[list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    banned, log = make_banned(tmp_path), tmp_path / "approvals.log"
    cap_count[0] = 5000
    assert check.run_shim_check("pip", ["install", "requests"], log, banned) == 1
    assert "the cap is 5000" in capsys.readouterr().err
    assert quiet
    assert check.run_shim_check("pip", ["list"], log, banned) == 0
    assert check.run_shim_check("pacman", ["-Syu"], log, banned) == 0  # upgrades name no package
    assert check.run_shim_check("yay", ["-S", "foo"], log, banned) == 1


def test_shim_applies_the_cap_after_an_approval(
    tmp_path: Path, cap_count: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    banned, log = make_banned(tmp_path), tmp_path / "approvals.log"
    monkeypatch.setattr(approvals, "prompt_approve", lambda pkg, path, _: approvals.record(pkg, path))
    cap_count[0] = 5000
    assert check.run_shim_check("pip", ["install", "nvidia-cufft"], log, banned) == 1
    cap_count[0] = 0
    cap.COUNT_FILE.unlink()
    assert check.run_shim_check("pip", ["install", "nvidia-cufft"], log, banned) == 0


def test_cli_check_fails_closed_when_the_count_breaks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom() -> int:
        raise RuntimeError("scan broke")

    monkeypatch.setattr(cap, "scan_count", boom)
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
