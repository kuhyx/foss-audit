"""Claude Code PreToolUse handler: refuse banned installs in Bash, keep approvals.log out of agent hands.

Allow path: prints nothing. Deny path: JSON with a one-line reason on stdout (what Claude sees), the
full banner on stderr and a desktop notification (what kuhy sees)."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from foss_audit.banned import check, parse
from foss_audit.banned.rules import Banned

TAMPER = re.compile(r"approvals\.log|\.config/foss-audit|FOSS_AUDIT_")
TAMPER_LINE = "BANNED approvals.log: only the user writes it, do not touch it, ask the user"
FILE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}


def deny(reason: str) -> str:
    return json.dumps(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }
    )


def decide(event: dict[str, Any], banned: Banned, log: Path) -> tuple[str, str]:
    """(claude_text, stderr_banner); both empty to allow."""
    tool = event.get("tool_name", "")
    tool_input = event.get("tool_input") or {}
    if tool in FILE_TOOLS:
        path = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
        return (TAMPER_LINE, f"foss-audit: blocked {tool} on {path}") if TAMPER.search(path) else ("", "")
    if tool != "Bash":
        return "", ""
    command = str(tool_input.get("command", ""))
    if TAMPER.search(command):
        return TAMPER_LINE, f"foss-audit: blocked a Bash command that touches the approvals file:\n{command}"
    blocks = check.unapproved(
        banned, parse.parse_command(command), str(event.get("cwd") or os.getcwd()), log, dict(os.environ)
    )
    if not blocks:
        return "", ""
    return check.claude_line(blocks[0]), check.banner(blocks, "Claude Bash")


def answer(raw: str, curated: Path, log: Path) -> int:
    """Claude hook entry: fail open (0 + a stderr warning) on any breakage."""
    try:
        text, shown = decide(json.loads(raw), Banned.load(curated), log)
    except Exception as err:  # noqa: BLE001 - a broken checker must not stop every Bash call
        sys.stderr.write(f"foss-audit hook: {type(err).__name__}: {err}; allowing this call\n")
        return 0
    if text:
        sys.stderr.write(shown + "\n")
        sys.stdout.write(deny(text) + "\n")
    return 0
