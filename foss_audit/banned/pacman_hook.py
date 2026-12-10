"""The /etc/pacman.d/hooks files (printed for kuhy to install as root): the ban list's, and the item cap's.

Both fire on every package a transaction newly installs, dependencies included, from any caller:
`sudo pacman`, yay/paru's own pacman runs, and the shims alike. The cap hook runs as the user
(runuser), so it reads and updates the user's saved count and never writes a root-owned file there."""

from __future__ import annotations

import pwd
from pathlib import Path

from foss_audit.banned.rules import Banned

HOOK_NAME = "00-foss-audit-banned.hook"
HOOK_DIR = "/etc/pacman.d/hooks"
CAP_HOOK_NAME = "00-foss-audit-cap.hook"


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
        "[Action]\nDescription = foss-audit: refusing banned packages (data/curated/ banned)\n"
        f"When = PreTransaction\nExec = {exec_line}\nAbortOnFail\nNeedsTargets\n"
    )


def render_cap(repo: Path, uid: int) -> str:
    """A PreTransaction hook on every new package: aborts when the new names pass the item cap."""
    user = pwd.getpwuid(uid)
    exec_line = (
        f"/usr/bin/runuser -u {user.pw_name} -- /usr/bin/env HOME={user.pw_dir} PYTHONPATH={repo} "
        f"DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{uid}/bus /usr/bin/python3 -m foss_audit.cap hook"
    )
    return (
        "[Trigger]\nOperation = Install\nType = Package\nTarget = *\n\n"
        "[Action]\nDescription = foss-audit: item cap (data/cap.json)\n"
        f"When = PreTransaction\nExec = {exec_line}\nAbortOnFail\nNeedsTargets\n"
    )


def instructions(body: str, cap: bool = False) -> str:
    """The file plus the command that installs it; nothing is written by this program."""
    name, flag = (CAP_HOOK_NAME, " --cap") if cap else (HOOK_NAME, "")
    cmd = (
        f"python3 -m foss_audit.banned print-pacman-hook{flag} --raw | sudo tee {HOOK_DIR}/{name} >/dev/null"
    )
    return (
        f"# {HOOK_DIR}/{name}  (needs root; this program never writes under /etc)\n{body}\n"
        f"# install it yourself, from the foss-audit checkout:\n{cmd}\n"
    )
