"""approvals.log: one `<UTC timestamp>\t<exact package>` line per approval, valid for one hour.

Only the typed-name prompt below writes it. No wildcards, no env or HOME override: the path comes
from the account database, so `HOME=/tmp pip install ...` cannot point the check at another file."""

from __future__ import annotations

import os
import pwd
import sys
from datetime import UTC, datetime
from pathlib import Path

from foss_audit.banned.rules import norm

TTL_SECONDS = 3600
FUTURE_SLACK_SECONDS = 60
STAMP = "%Y-%m-%dT%H:%M:%SZ"
# Set by Claude Code in every tool shell; an approval typed there is not kuhy's.
AGENT_ENV = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "AI_AGENT")


def default_path() -> Path:
    return Path(pwd.getpwuid(os.getuid()).pw_dir) / ".config" / "foss-audit" / "approvals.log"


def approved(pkg: str, path: Path, now: datetime | None = None) -> bool:
    """True when the log has a line for exactly this package younger than an hour."""
    now = now or datetime.now(UTC)
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return False
    for line in lines:
        stamp, _, name = line.partition("\t")
        if not name or any(c in name for c in "*?[]") or norm(name) != norm(pkg):
            continue
        try:
            age = (now - datetime.strptime(stamp, STAMP).replace(tzinfo=UTC)).total_seconds()
        except ValueError:
            continue
        if -FUTURE_SLACK_SECONDS <= age < TTL_SECONDS:
            return True
    return False


def record(pkg: str, path: Path, now: datetime | None = None) -> None:
    """Append one approval line (the caller has already checked the human typed the name)."""
    now = now or datetime.now(UTC)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as log:
        log.write(f"{now.strftime(STAMP)}\t{norm(pkg)}\n")


def human_terminal(env: dict[str, str] | None = None) -> bool:
    """A real interactive terminal, and not a Claude tool shell."""
    names = os.environ if env is None else env
    return sys.stdin.isatty() and sys.stderr.isatty() and not any(v in names for v in AGENT_ENV)


def prompt_approve(pkg: str, path: Path, banner: str) -> bool:
    """Show the loud banner, ask for the package name typed back, record it on an exact match."""
    if not human_terminal():
        return False
    sys.stderr.write(banner + f"\nTo allow {norm(pkg)!r} for one hour, type its exact name (Enter aborts): ")
    sys.stderr.flush()
    typed = sys.stdin.readline().strip()
    if typed != norm(pkg):
        sys.stderr.write("Not approved; nothing written.\n")
        return False
    record(pkg, path)
    sys.stderr.write(f"Approved {norm(pkg)} for one hour ({path}).\n")
    return True
