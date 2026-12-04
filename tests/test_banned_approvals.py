"""approvals.log: one hour, one exact name, written only by the typed prompt."""

from __future__ import annotations

import io
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from foss_audit.banned import approvals

NOW = datetime(2026, 11, 6, 12, 0, 0, tzinfo=UTC)


def stamp(minutes_ago: float) -> str:
    return (NOW - timedelta(minutes=minutes_ago)).strftime(approvals.STAMP)


def test_default_path_is_in_the_account_home() -> None:
    assert approvals.default_path().parts[-3:] == (".config", "foss-audit", "approvals.log")


def test_missing_file_is_not_approved(tmp_path: Path) -> None:
    assert not approvals.approved("nvidia-cublas-cu12", tmp_path / "none", NOW)


def test_one_hour_window_and_exact_name(tmp_path: Path) -> None:
    log = tmp_path / "approvals.log"
    log.write_text(
        f"{stamp(10)}\tnvidia-cublas-cu12\n{stamp(61)}\tnvidia-cufft\n{stamp(1)}\tnvidia-*\n"
        f"garbage\n{stamp(1)}\n{stamp(0)}\tnvidia-nccl-cu12\n"
    )
    assert approvals.approved("NVIDIA_cublas_cu12", log, NOW)
    assert not approvals.approved("nvidia-cufft", log, NOW)  # aged out
    assert not approvals.approved("nvidia-cudnn-cu12", log, NOW)  # wildcard line covers nothing
    assert not approvals.approved("nvidia-anything", log, NOW)
    assert approvals.approved("nvidia-nccl-cu12", log, NOW)


def test_future_stamps_beyond_slack_do_not_count(tmp_path: Path) -> None:
    log = tmp_path / "a.log"
    log.write_text(f"{stamp(-30)}\tnvidia-nvtx\n")
    assert not approvals.approved("nvidia-nvtx", log, NOW)


def test_record_appends_one_line(tmp_path: Path) -> None:
    log = tmp_path / "sub" / "approvals.log"
    approvals.record("NVIDIA_nvtx", log, NOW)
    approvals.record("cuda-python", log, NOW)
    assert log.read_text() == f"{stamp(0)}\tnvidia-nvtx\n{stamp(0)}\tcuda-python\n"


def test_human_terminal_rejects_agents_and_pipes(monkeypatch: pytest.MonkeyPatch) -> None:
    class Tty(io.StringIO):
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr(sys, "stdin", Tty())
    monkeypatch.setattr(sys, "stderr", Tty())
    assert approvals.human_terminal({})
    assert not approvals.human_terminal({"CLAUDECODE": "1"})
    monkeypatch.setattr(sys, "stdin", io.StringIO())
    assert not approvals.human_terminal({})


def test_prompt_needs_a_terminal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    log = tmp_path / "a.log"
    monkeypatch.setattr(approvals, "human_terminal", lambda: False)
    assert not approvals.prompt_approve("nvidia-nvtx", log, "banner")
    assert not log.exists()


@pytest.mark.parametrize(
    ("typed", "ok"), [("nvidia-nvtx\n", True), ("nvidia-nv\n", False), ("\n", False), ("*\n", False)]
)
def test_prompt_needs_the_exact_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], typed: str, ok: bool
) -> None:
    log = tmp_path / "a.log"
    monkeypatch.setattr(approvals, "human_terminal", lambda: True)
    monkeypatch.setattr(sys, "stdin", io.StringIO(typed))
    assert approvals.prompt_approve("nvidia_nvtx", log, "LOUD BANNER") is ok
    assert log.exists() is ok
    assert "LOUD BANNER" in capsys.readouterr().err
