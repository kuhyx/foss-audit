"""Write the user-level enforcement: PATH shims, the Claude hook shim and its settings.json entry.

Everything lands under $HOME; nothing under /etc (that one file is printed by `print-pacman-hook`)."""

from __future__ import annotations

import json
import os
import pwd
from pathlib import Path

SHIMS = (
    "pip", "pip3", "uv", "uvx", "pipx", "poetry", "pacman", "yay", "paru",
    "npm", "npx", "pnpm", "yarn", "bun", "bunx", "cargo",
)  # fmt: skip
MATCHER = "Bash|Edit|Write|MultiEdit|NotebookEdit"
PATH_LINE = 'export PATH="$HOME/.local/share/foss-audit/shims:$PATH"  # foss-audit banned-package shims'

SHIM = """#!/bin/bash
# foss-audit banned-package shim for {name} (written by `python -m foss_audit.banned install`).
# Fails CLOSED: if the checker is broken, {name} does not run.
here=$(cd "$(dirname "${{BASH_SOURCE[0]}}")" && pwd -P)
# pyenv's shim resolves {name} back to THIS shim (pyenv-which), so taking it as
# "real" loops forever: 366 stacked pip processes on 2026-12-05. Skip it.
pyenv_shims=$(cd "${{PYENV_ROOT:-$HOME/.pyenv}}/shims" 2>/dev/null && pwd -P)
# todoImplementer's build queue has a {name} wrapper that execs the first other {name} on PATH: this one. Each
# took the other as "real" forever (2026-12-23). The pid survives exec, so when this process comes back here
# it skips every dir it already took; a child has its own pid and starts afresh. The check below always runs.
mark="$$ {name} "
tried=":"
[[ "${{SHIM_TRIED_DIRS:-}}" != "$mark"* ]] || tried="${{SHIM_TRIED_DIRS#"$mark"}}"
real=""
IFS=: read -ra dirs <<<"$PATH"
for d in "${{dirs[@]}}"; do
    resolved=$(cd "$d" 2>/dev/null && pwd -P)
    [[ -n "$d" && "$resolved" != "$here" && -x "$d/{name}" && ! -d "$d/{name}" ]] || continue
    [[ -z "$pyenv_shims" || "$resolved" != "$pyenv_shims" ]] || continue
    [[ "$tried" != *":$resolved:"* ]] || continue
    real="$d/{name}"
    export SHIM_TRIED_DIRS="$mark$tried$resolved:"
    break
done
[[ -n "$real" ]] || {{ echo "foss-audit shim: no real {name} on PATH" >&2; exit 127; }}
PYTHONPATH={repo} /usr/bin/python3 -m foss_audit.banned check {name} -- "$@"
rc=$?
if (( rc != 0 )); then
    (( rc == 1 )) || echo "foss-audit: checker failed (exit $rc), refusing to run {name}" >&2
    exit "$rc"
fi
exec "$real" "$@"
"""

HOOK = """#!/bin/bash
# PreToolUse shim: banned packages in Bash, and approvals.log out of agents' hands.
# Prints nothing when it allows. Fails OPEN with one stderr line, so a broken file never bricks Bash.
input=$(cat) || exit 0
out=$(PYTHONPATH={repo} /usr/bin/python3 -m foss_audit.banned check-bash <<<"$input")
rc=$?
(( rc == 0 )) || {{ echo "foss-audit hook failed (exit $rc), allowing this call" >&2; exit 0; }}
[[ -z "$out" ]] || printf '%s\\n' "$out"
exit 0
"""


CAP_SERVICE = """[Unit]
Description=foss-audit item cap: rescan, exit 1 when over data/cap.json

[Service]
Type=oneshot
Environment=PYTHONPATH={repo}
ExecStart=/usr/bin/python3 -m foss_audit.cap --fresh
# Last in line for the CPU and the disk, with the capped side jobs.
Slice=capped.slice
Nice=19
IOSchedulingClass=idle
# The scan needs ~210 MB, and the kernel keeps the listings of the folders it walks on top. At 240M there was no
# room for them: on a busy PC it read the same folders again and again, 75 MB/s for 12 minutes (2026-12-23).
MemoryHigh=700M
SuccessExitStatus=1
"""

CAP_TIMER = """[Unit]
Description=foss-audit item cap check, hourly

[Timer]
OnBootSec=2min
OnUnitActiveSec=1h
Persistent=true

[Install]
WantedBy=timers.target
"""


def home() -> Path:
    return Path(pwd.getpwuid(os.getuid()).pw_dir)


def write(path: Path, text: str, mode: int = 0o755) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)


def register(settings: Path, command: str) -> bool:
    """Add the PreToolUse entry once; True when it changed the file."""
    data = json.loads(settings.read_text()) if settings.exists() else {}
    settings.parent.mkdir(parents=True, exist_ok=True)
    entries = data.setdefault("hooks", {}).setdefault("PreToolUse", [])
    if any(command in h.get("command", "") for e in entries for h in e.get("hooks", [])):
        return False
    entries.append({"matcher": MATCHER, "hooks": [{"type": "command", "command": command}]})
    settings.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return True


def run(repo: Path, dry: bool = False, base: Path | None = None) -> list[str]:
    """Install everything under `base` (default: the real home); returns what it did, one line each."""
    base = base or home()
    if not (repo / "foss_audit" / "banned" / "__init__.py").exists():
        return [f"refusing: {repo} has no foss_audit/banned (ship this work first, or pass --repo)"]
    shim_dir = base / ".local/share/foss-audit/shims"
    hook = base / ".claude/hooks/banned_pretool.sh"
    settings = base / ".claude/settings.json"
    # .zshenv covers non-interactive shells; .zshrc prepends pyenv, nvm and ~/.local/bin later,
    # so the same line has to come last there too or pip, uv, npm and cargo skip the shims.
    rcs = (base / ".zshenv", base / ".zshrc")
    units = base / ".config/systemd/user"
    log = [
        f"shims in {shim_dir}: {', '.join(SHIMS)}",
        f"hook shim {hook}",
        f"settings entry in {settings}",
        f"PATH line in {rcs[0]} and at the end of {rcs[1]}",
        f"item-cap timer {units}/foss-audit-cap.timer",
    ]
    if dry:
        return ["dry run, would write:", *log]
    for name in SHIMS:
        write(shim_dir / name, SHIM.format(name=name, repo=repo))
    write(hook, HOOK.format(repo=repo))
    register(settings, str(hook))
    write(units / "foss-audit-cap.service", CAP_SERVICE.format(repo=repo), 0o644)
    write(units / "foss-audit-cap.timer", CAP_TIMER, 0o644)
    for rc in rcs:
        text = rc.read_text() if rc.exists() else ""
        if PATH_LINE not in text:
            rc.write_text(text + ("" if text.endswith("\n") or not text else "\n") + PATH_LINE + "\n")
    return [
        "wrote:",
        *log,
        "open a new shell (or `source ~/.zshrc`) so the shims come first on PATH",
        "start the cap timer: systemctl --user daemon-reload && "
        "systemctl --user enable --now foss-audit-cap.timer",
    ]
