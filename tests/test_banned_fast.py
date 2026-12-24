"""The hook's fast entry may only wave through what the full check allows."""

from __future__ import annotations

import json
import random
import subprocess
import sys
from pathlib import Path

import pytest

from foss_audit.banned import fast, hook, parse

ENTRY = Path(fast.__file__)
NAMES = ["pip", "pip3", "pip3.12", "pipx", "uv", "uvx", "poetry", "pacman", "yay", "paru", "python -m pip"]


def bash(command: str) -> dict[str, object]:
    return {"tool_name": "Bash", "tool_input": {"command": command}}


def run(raw: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-S", "-s", str(ENTRY)], input=raw, capture_output=True, text=True, check=True
    )


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize(
    "form",
    ["{} install x", "sudo /usr/bin/{} -S x", "bash -c '{} add x'", "a=$({} -S x)", "cd /x&&{} install x"],
)
def test_a_manager_goes_to_the_full_check(name: str, form: str) -> None:
    assert not fast.quiet(bash(form.format(name)))


@pytest.mark.parametrize(
    "command", ['p"i"p install x', "\\pip install x", "pi\\\np install x", "pacm'an' -S x"]
)
def test_quoting_does_not_hide_a_manager(command: str) -> None:
    assert not fast.quiet(bash(command))


def test_what_the_parser_finds_is_never_waved_through() -> None:
    rng = random.Random(7)
    bits = [
        *NAMES,
        "install",
        "-S",
        "x",
        "&&",
        ";",
        "\n",
        "\\\n",
        '"',
        "'",
        "\\",
        " ",
        " ",
        "/",
        "$(",
        ")",
        "`",
        "bash -c",
        "|",
    ]
    found = 0
    for _ in range(20000):
        command = "".join(rng.choice(bits) for _ in range(rng.randint(2, 9)))
        try:
            hit = parse.parse_command(command)
        except ValueError:
            continue
        if hit:
            found += 1
            assert not fast.quiet(bash(command)), command
    assert found > 100


@pytest.mark.parametrize("command", ["ls -la", "git push", "echo pipeline uvula", "cat yaypy.txt"])
def test_an_ordinary_command_is_quiet(command: str) -> None:
    assert fast.quiet(bash(command))


def test_the_guarded_file_goes_to_the_full_check() -> None:
    assert fast.GUARDED.pattern == hook.TAMPER.pattern
    assert fast.FILE_TOOLS == hook.FILE_TOOLS
    path = "/home/x/.config/foss-audit/approvals.log"
    assert not fast.quiet({"tool_name": "Write", "tool_input": {"file_path": path}})
    assert not fast.quiet(bash(f"cat {path}"))
    assert fast.quiet({"tool_name": "Write", "tool_input": {"file_path": "/x/a.py", "content": path}})


def test_odd_events_go_to_the_full_check() -> None:
    assert not fast.quiet([])
    assert not fast.quiet({"tool_name": "Bash", "tool_input": "x"})
    assert fast.quiet({"tool_name": "Read"})


def test_the_entry_denies_and_allows() -> None:
    assert run(json.dumps(bash("ls"))).stdout == ""
    out = run(json.dumps({"tool_name": "Write", "tool_input": {"file_path": "/a/approvals.log"}}))
    assert json.loads(out.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
