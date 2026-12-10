"""Decide and report: which requested packages are refused, and the loud banner that says so."""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
from pathlib import Path

from foss_audit import cap, cap_request
from foss_audit.banned import approvals, parse, project
from foss_audit.banned.rules import Banned, Block

RULE = "=" * 78


def banner(blocks: list[Block], via: str) -> str:
    """Loud multi-line refusal: package, rule, reason and the torch-free alternative, per package."""
    out = [RULE, f"  BANNED PACKAGE REFUSED ({via}): nothing was downloaded or installed"]
    for b in blocks:
        out += ["", f"  package: {b.pkg}", f"  rule:    {b.rule}", f"  reason:  {b.reason}"]
        out.append(f"  instead: {b.command}")
        out.append(f"  allow:   run in a real terminal  python -m foss_audit.banned approve {b.pkg}")
    out += ["", "  An approval covers that one package for one hour. Agents cannot grant it.", RULE]
    return "\n".join(out)


def claude_line(block: Block) -> str:
    """The only text Claude sees: one line, well under 25 words."""
    return f"BANNED {block.pkg}: user approval required, ask the user, do not retry"


def notify(blocks: list[Block], via: str) -> None:
    """Desktop notification, best effort (no display or no notify-send is fine)."""
    names = ", ".join(b.pkg for b in blocks)
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        subprocess.run(
            ["notify-send", "-u", "critical", f"BANNED package refused ({via})", names],
            timeout=3,
            check=False,
            capture_output=True,
        )


def with_command(banned: Banned, blocks: list[Block]) -> list[Block]:
    """Every block carries the torch-free alternative, whichever rule matched."""
    return [Block(b.pkg, b.rule, b.reason, b.command or banned.torch.command) for b in blocks]


def request_indexes(
    manager: str, req: parse.Request, cwd: str, banned: Banned, env: dict[str, str]
) -> list[str]:
    """Index URLs from the argv plus the env vars and the project's pyproject that select them."""
    indexes = list(req.indexes)
    indexes += [env[v] for v in parse.INDEX_ENV if env.get(v)]
    if env.get("UV_TORCH_BACKEND") == "cpu":
        indexes.append("torch-backend:cpu")
    if manager == "uv" and banned.torch.cpu_index:
        for project in dict.fromkeys([cwd, *req.projects]):
            try:
                if banned.torch.cpu_index in Path(project, "pyproject.toml").read_text():
                    indexes.append(banned.torch.cpu_index)
            except OSError:
                pass
    return indexes


def unapproved(
    banned: Banned, invocations: list[parse.Invocation], cwd: str, log: Path, env: dict[str, str]
) -> list[Block]:
    """Blocks of every invocation that have no live approval."""
    found: list[Block] = []
    for inv in invocations:
        req = project.expand(parse.request_for(inv, cwd))
        blocks = banned.blocks(req.names, request_indexes(inv.manager, req, cwd, banned, env), inv.manager)
        found += [b for b in blocks if not approvals.approved(b.pkg, log)]
    return with_command(banned, list({b.pkg: b for b in found}.values()))


BANNED_MANAGERS = parse.PIP_LIKE | parse.PACMAN_LIKE | {"uvx"}


def under_cap(manager: str, argv: list[str], cwd: str) -> int:
    """0 while the item count has room for what this call adds, 1 (and the reason on stderr) when not."""
    stop = cap.gate(cap_request.wanted(manager, argv, cwd), manager)
    if stop is None:
        return 0
    sys.stderr.write(stop + "\n")
    cap.notify(stop)
    return 1


def run_shim_check(manager: str, argv: list[str], log: Path, banned: Banned) -> int:
    """Shim check: 0 = go ahead, 1 = refused. pip/uv/pipx/poetry/pacman calls face the ban list first
    (with the typed approval on a terminal); every call then needs room under the item cap (cap.py)."""
    manager = parse.program(manager)
    cwd, env = os.getcwd(), dict(os.environ)
    if manager not in BANNED_MANAGERS:
        return under_cap(manager, argv, cwd)
    inv = parse.Invocation(manager, argv)
    blocks = unapproved(banned, [inv], cwd, log, env)
    if not blocks:
        return under_cap(manager, argv, cwd)
    text = banner(blocks, manager)
    sys.stderr.write(text + "\n")
    for b in blocks:
        approvals.prompt_approve(b.pkg, log, "")
    if not unapproved(banned, [inv], cwd, log, env):
        return under_cap(manager, argv, cwd)
    notify(blocks, manager)
    return 1
