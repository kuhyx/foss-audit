"""Shim decision, banner, Claude hook (one-line text, tamper guard) and the CLI."""

from __future__ import annotations

import io
import json
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from banned_helpers import TORCH_CMD, make_banned, write_curated

from foss_audit.banned import approvals, check, cli, hook, pacman_hook
from foss_audit.banned.rules import Block


@pytest.fixture(autouse=True)
def quiet_notify(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[list[str]]]:
    """Desktop notices sent (there must be none); other subprocess calls run as usual."""
    sent: list[list[str]] = []
    real = subprocess.run

    def spy(cmd: list[str], *args: object, **kwargs: object) -> object:
        if cmd and cmd[0] == "notify-send":
            sent.append(cmd)
            return None
        return real(cmd, *args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(subprocess, "run", spy)
    monkeypatch.setattr(approvals, "human_terminal", lambda: False)
    yield sent
    assert not sent, "no desktop notices"


def test_banner_names_package_rule_reason_and_the_cpu_command(tmp_path: Path) -> None:
    banned = make_banned(tmp_path)
    text = check.banner(check.with_command(banned, banned.blocks(["nvidia-cublas-cu12"], [], "pip")), "pip")
    for part in ("nvidia-cublas-cu12", "nvidia-*", "cuda wheels", TORCH_CMD, "approve nvidia-cublas-cu12"):
        assert part in text


def test_claude_line_is_short() -> None:
    line = check.claude_line(Block("nvidia-cublas-cu12", "r", "why"))
    assert line == "BANNED nvidia-cublas-cu12: user approval required, ask the user, do not retry"
    assert len(line.split()) <= 25


def test_shim_refuses_then_allows_after_approval(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    banned, log = make_banned(tmp_path), tmp_path / "approvals.log"
    assert check.run_shim_check("pip", ["install", "nvidia-cublas-cu12"], log, banned) == 1
    assert "BANNED PACKAGE REFUSED" in capsys.readouterr().err
    assert check.run_shim_check("pip", ["install", "requests"], log, banned) == 0
    assert capsys.readouterr().err == ""
    approvals.record("nvidia-cublas-cu12", log)
    assert check.run_shim_check("pip", ["install", "nvidia-cublas-cu12"], log, banned) == 0
    assert check.run_shim_check("pip", ["install", "nvidia-cufft"], log, banned) == 1  # one name only


def test_shim_offers_the_prompt_and_goes_ahead_when_typed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    banned, log = make_banned(tmp_path), tmp_path / "approvals.log"
    monkeypatch.setattr(approvals, "human_terminal", lambda: True)
    monkeypatch.setattr(sys, "stdin", io.StringIO("nvidia-nvtx\n"))
    assert check.run_shim_check("uv", ["add", "nvidia-nvtx"], log, banned) == 0
    assert approvals.approved("nvidia-nvtx", log)


def test_pacman_wrapper_rules(tmp_path: Path) -> None:
    banned, log = make_banned(tmp_path), tmp_path / "a.log"
    assert check.run_shim_check("pacman", ["-S", "python-pytorch"], log, banned) == 1
    assert check.run_shim_check("pacman", ["-S", "nvidia-utils", "nvidia-open-dkms"], log, banned) == 0
    assert check.run_shim_check("pacman", ["-Qi", "nvidia-utils"], log, banned) == 0
    assert check.run_shim_check("yay", ["-S", "cuda_bindings"], log, banned) == 1


def test_torch_default_index_blocked_cpu_index_allowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    banned, log = make_banned(tmp_path), tmp_path / "a.log"
    monkeypatch.chdir(tmp_path)
    for var in check.parse.INDEX_ENV + ("UV_TORCH_BACKEND",):
        monkeypatch.delenv(var, raising=False)
    assert check.run_shim_check("pip", ["install", "torch"], log, banned) == 1
    assert (
        check.run_shim_check(
            "pip", ["install", "torch", "--index-url", "https://download.pytorch.org/whl/cpu"], log, banned
        )
        == 0
    )
    monkeypatch.setenv("PIP_INDEX_URL", "https://download.pytorch.org/whl/cpu")
    assert check.run_shim_check("pip", ["install", "torch"], log, banned) == 0
    monkeypatch.delenv("PIP_INDEX_URL")
    monkeypatch.setenv("UV_TORCH_BACKEND", "cpu")
    assert check.run_shim_check("uv", ["pip", "install", "torch"], log, banned) == 0
    monkeypatch.delenv("UV_TORCH_BACKEND")
    assert check.run_shim_check("uv", ["add", "torch"], log, banned) == 1
    (tmp_path / "pyproject.toml").write_text(
        '[[tool.uv.index]]\nurl = "https://download.pytorch.org/whl/cpu"\n'
    )
    assert check.run_shim_check("uv", ["add", "torch"], log, banned) == 0
    (tmp_path / "pyproject.toml").unlink()
    assert check.run_shim_check("uv", ["add", "torch"], log, banned) == 1


def event(command: str, tool: str = "Bash", **extra: str) -> dict[str, object]:
    return {"tool_name": tool, "tool_input": {"command": command, **extra}, "cwd": "."}


def test_hook_denies_with_one_line(tmp_path: Path) -> None:
    banned, log = make_banned(tmp_path), tmp_path / "a.log"
    text, shown = hook.decide(event("pip install nvidia-cublas-cu12"), banned, log)
    assert text == "BANNED nvidia-cublas-cu12: user approval required, ask the user, do not retry"
    assert TORCH_CMD in shown
    assert json.loads(hook.deny(text))["hookSpecificOutput"]["permissionDecision"] == "deny"


@pytest.mark.parametrize("command", ["echo hi", "ls", "pip install requests", "pacman -Qi nvidia-utils"])
def test_hook_allows_silently(tmp_path: Path, command: str) -> None:
    assert hook.decide(event(command), make_banned(tmp_path), tmp_path / "a.log") == ("", "")


def test_hook_other_tools_pass(tmp_path: Path) -> None:
    banned, log = make_banned(tmp_path), tmp_path / "a.log"
    assert hook.decide(
        {"tool_name": "Read", "tool_input": {"file_path": "/x/approvals.log"}}, banned, log
    ) == ("", "")
    assert hook.decide({"tool_name": "Write"}, banned, log) == ("", "")


@pytest.mark.parametrize(
    "ev",
    [
        event("echo x >> ~/.config/foss-audit/approvals.log"),
        event("sed -i s/a/b/ approvals.log"),
        event("FOSS_AUDIT_APPROVALS=/tmp/x pip install nvidia-nvtx"),
        {"tool_name": "Write", "tool_input": {"file_path": "/home/k/.config/foss-audit/approvals.log"}},
        {"tool_name": "Edit", "tool_input": {"file_path": "/home/k/.config/foss-audit/x"}},
        {"tool_name": "NotebookEdit", "tool_input": {"notebook_path": "/home/k/approvals.log"}},
    ],
)
def test_hook_denies_approvals_tampering(tmp_path: Path, ev: dict[str, object]) -> None:
    text, _ = hook.decide(ev, make_banned(tmp_path), tmp_path / "a.log")
    assert text == hook.TAMPER_LINE
    assert len(text.split()) <= 25


def test_hook_edit_elsewhere_is_fine(tmp_path: Path) -> None:
    ev = {"tool_name": "Edit", "tool_input": {"file_path": "/home/k/src/x.py"}}
    assert hook.decide(ev, make_banned(tmp_path), tmp_path / "a.log") == ("", "")


def run_cli(argv: list[str], curated: Path, log: Path) -> int:
    return cli.main(["--curated", str(curated), "--approvals", str(log), *argv])


def test_cli_check_fails_closed_on_a_broken_list(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "c.json"
    bad.write_text("{")
    assert run_cli(["check", "pip", "--", "install", "requests"], bad, tmp_path / "a.log") == 3
    assert "failing closed" in capsys.readouterr().err


def test_cli_check_refuses_and_allows(tmp_path: Path) -> None:
    curated, log = write_curated(tmp_path / "c.json"), tmp_path / "a.log"
    assert run_cli(["check", "pip", "--", "install", "nvidia-cufft"], curated, log) == 1
    assert run_cli(["check", "pip", "--", "install", "requests"], curated, log) == 0


def test_cli_check_bash_fails_open_with_a_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bad = tmp_path / "c.json"
    bad.write_text("{")
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event("pip install requests"))))
    assert run_cli(["check-bash"], bad, tmp_path / "a.log") == 0
    out = capsys.readouterr()
    assert out.out == "" and "allowing this call" in out.err


def test_cli_check_bash_denies_on_stdout_and_banner_on_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    curated, log = write_curated(tmp_path / "c.json"), tmp_path / "a.log"
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event("pip install nvidia-cublas-cu12"))))
    assert run_cli(["check-bash"], curated, log) == 0
    out = capsys.readouterr()
    reason = json.loads(out.out)["hookSpecificOutput"]["permissionDecisionReason"]
    assert reason.startswith("BANNED nvidia-cublas-cu12") and TORCH_CMD in out.err
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event("echo hi"))))
    assert run_cli(["check-bash"], curated, log) == 0
    assert capsys.readouterr() == ("", "")


def test_cli_approve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    curated, log = write_curated(tmp_path / "c.json"), tmp_path / "a.log"
    assert run_cli(["approve", "nvidia-*"], curated, log) == 2
    assert run_cli(["approve", ""], curated, log) == 2
    assert run_cli(["approve", "requests"], curated, log) == 0
    assert "not banned" in capsys.readouterr().out
    assert run_cli(["approve", "nvidia-cufft"], curated, log) == 1  # no terminal: nothing written
    assert not log.exists()
    monkeypatch.setattr(approvals, "human_terminal", lambda: True)
    monkeypatch.setattr(sys, "stdin", io.StringIO("nvidia-cufft\n"))
    assert run_cli(["approve", "nvidia-cufft"], curated, log) == 0
    assert approvals.approved("nvidia-cufft", log) and not approvals.approved("nvidia-nvtx", log)


def test_cli_ban_adds_only_on_command(tmp_path: Path) -> None:
    curated = tmp_path / "c.json"
    curated.write_text(
        json.dumps({"banned": {"patterns": [{"glob": "nvidia-*", "reason": "r"}], "exempt": []}}, indent=2)
    )
    log = tmp_path / "a.log"
    assert run_cli(["check", "pip", "--", "install", "foo-bar"], curated, log) == 0
    assert run_cli(["ban", "foo-*", "--reason", "x"], curated, log) == 0
    assert run_cli(["ban", "foo-*", "--reason", "x"], curated, log) == 0  # idempotent
    assert run_cli(["ban", " ", "--reason", "x"], curated, log) == 2
    assert [p["glob"] for p in json.loads(curated.read_text())["banned"]["patterns"]] == ["foo-*", "nvidia-*"]
    assert run_cli(["check", "pip", "--", "install", "foo-bar"], curated, log) == 1


def test_cli_ban_writes_the_banned_file_of_a_directory(tmp_path: Path) -> None:
    folder = tmp_path / "curated"
    folder.mkdir()
    (folder / "10-verdicts-01.json").write_text(json.dumps({"verdicts": {"a": ["foss", "x"]}}))
    write_curated(folder / "30-banned.json")
    log = tmp_path / "a.log"
    assert run_cli(["ban", "foo-*", "--reason", "x"], folder, log) == 0
    assert json.loads((folder / "30-banned.json").read_text())["banned"]["patterns"][0]["glob"] == "foo-*"
    assert json.loads((folder / "10-verdicts-01.json").read_text()) == {"verdicts": {"a": ["foss", "x"]}}
    assert run_cli(["check", "pip", "--", "install", "foo-bar"], folder, log) == 1


def test_cli_pacman_hook_reads_targets_on_stdin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    curated, log = write_curated(tmp_path / "c.json"), tmp_path / "a.log"
    monkeypatch.setattr(sys, "stdin", io.StringIO("python-pytorch\nbash\n"))
    assert run_cli(["pacman-hook"], curated, log) == 1
    assert "python-pytorch" in capsys.readouterr().err
    monkeypatch.setattr(sys, "stdin", io.StringIO("nvidia-utils\nbash\n"))
    assert run_cli(["pacman-hook"], curated, log) == 0
    bad = tmp_path / "bad.json"
    bad.write_text("{")
    assert run_cli(["pacman-hook"], bad, log) == 3


def test_cli_print_pacman_hook(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    curated, log = write_curated(tmp_path / "c.json"), tmp_path / "a.log"
    assert run_cli(["print-pacman-hook", "--raw"], curated, log) == 0
    raw = capsys.readouterr().out
    assert "Target = nvidia-*\n" in raw and "PreTransaction" in raw and "AbortOnFail" in raw
    assert run_cli(["print-pacman-hook"], curated, log) == 0
    shown = capsys.readouterr().out
    assert f"sudo tee {pacman_hook.HOOK_DIR}/{pacman_hook.HOOK_NAME}" in shown and raw in shown


def test_cli_install_dry_run_writes_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    curated = write_curated(tmp_path / "c.json")
    assert (
        cli.main(
            ["--curated", str(curated), "--repo", str(Path(cli.__file__).parents[2]), "install", "--dry-run"]
        )
        == 0
    )
    assert "dry run" in capsys.readouterr().out


def test_cli_print_pacman_hook_cap(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    curated, log = write_curated(tmp_path / "c.json"), tmp_path / "a.log"
    assert run_cli(["print-pacman-hook", "--cap", "--raw"], curated, log) == 0
    raw = capsys.readouterr().out
    assert "Target = *\n" in raw and "AbortOnFail" in raw and "NeedsTargets" in raw
    assert "/usr/bin/runuser -u " in raw and raw.rstrip().endswith("NeedsTargets")
    assert "-m foss_audit.cap hook" in raw and "PYTHONPATH=" in raw and "HOME=/" in raw
    assert run_cli(["print-pacman-hook", "--cap"], curated, log) == 0
    shown = capsys.readouterr().out
    assert (
        f"print-pacman-hook --cap --raw | sudo tee {pacman_hook.HOOK_DIR}/{pacman_hook.CAP_HOOK_NAME}"
        in shown
    )
    assert raw in shown
