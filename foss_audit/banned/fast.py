"""The Claude PreToolUse hook's entry: answers "nothing to ban here" before the heavy imports.

Every Bash and Edit call waits for this hook (kuhy, 2026-12-24: "make each hook run for at most 100 ms");
hardly any of them names a package manager. Run by path, with `python3 -S -s`; it needs no site-packages. A call
that might matter goes to hook.answer unchanged, so this file never denies and never decides on a package."""

from __future__ import annotations

import json
import re
import sys

FILE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
GUARDED = re.compile(
    r"approvals\.log|\.config/foss-audit|FOSS_AUDIT_"
)  # hook.TAMPER; a test keeps them equal
MANAGER = re.compile(r"(?<![A-Za-z0-9_])(?:pip[\d.]*|pipx|uvx?|poetry|pacman|yay|paru)(?![A-Za-z0-9_])")
QUOTING = str.maketrans("", "", "\"'\\")


def quiet(event: object) -> bool:
    """True only when the full check would allow the call: it names no manager and no guarded file."""
    if not isinstance(event, dict):
        return False
    tool, tool_input = event.get("tool_name"), event.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        return False
    if tool in FILE_TOOLS:
        return not GUARDED.search(str(tool_input.get("file_path") or tool_input.get("notebook_path") or ""))
    if tool != "Bash":
        return True
    command = str(tool_input.get("command", ""))
    # `p"i"p`, `\pip` and a name broken over two lines are still pip
    joined = (command.replace("\\\n", x).translate(QUOTING) for x in ("", " "))
    return not (GUARDED.search(command) or any(MANAGER.search(text) for text in joined))


def main() -> int:
    raw = sys.stdin.read()
    try:
        if quiet(json.loads(raw)):
            return 0
    except ValueError:
        pass  # the full check says what it does with bad input
    sys.path[0] = __file__.rsplit("/", 3)[0]  # the repo, in place of this folder
    from foss_audit.banned import approvals, hook, rules  # noqa: PLC0415 - the slow part

    return hook.answer(raw, rules.CURATED_PATH, approvals.default_path())


if __name__ == "__main__":
    sys.exit(main())
