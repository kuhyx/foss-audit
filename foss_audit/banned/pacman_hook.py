"""The /etc/pacman.d/hooks file, generated from the ban list (printed for kuhy to install as root)."""

from __future__ import annotations

from pathlib import Path

from foss_audit.banned.rules import Banned

HOOK_NAME = "00-foss-audit-banned.hook"
HOOK_DIR = "/etc/pacman.d/hooks"


def render(banned: Banned, repo: Path, approvals: Path, curated: Path) -> str:
    """A PreTransaction hook: aborts the transaction when a new package matches the list unapproved."""
    targets = "".join(f"Target = {g}\n" for g in dict.fromkeys(g for g, _ in banned.patterns))
    exec_line = (
        f"/usr/bin/env PYTHONPATH={repo} /usr/bin/python3 -m foss_audit.banned "
        f"--curated {curated} --approvals {approvals} pacman-hook"
    )
    return (
        "[Trigger]\nOperation = Install\nType = Package\n"
        f"{targets}\n"
        "[Action]\nDescription = foss-audit: refusing banned packages (data/curated.json banned)\n"
        f"When = PreTransaction\nExec = {exec_line}\nAbortOnFail\nNeedsTargets\n"
    )


def instructions(body: str) -> str:
    """The file plus the command that installs it; nothing is written by this program."""
    cmd = f"python3 -m foss_audit.banned print-pacman-hook --raw | sudo tee {HOOK_DIR}/{HOOK_NAME} >/dev/null"
    return (
        f"# {HOOK_DIR}/{HOOK_NAME}  (needs root; this program never writes under /etc)\n{body}\n"
        f"# install it yourself, from the foss-audit checkout:\n{cmd}\n"
    )
