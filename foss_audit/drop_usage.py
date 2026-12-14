"""When kuhy last used a program, for the drop-safety score.

`/` is mounted noatime, so file access times only show install time. What is left:
- zsh's extended history (`: <epoch>:<secs>;<command>`): the command word of every
  pipeline part, after wrappers like `sudo`, `env VAR=x`, `nice`, `timeout 5`;
- GTK's recently-used.xbel: the app that opened each file, with a timestamp;
- an app's own state dirs (~/.config/<app>, ~/.local/share/<app>, ~/.cache/<app>, ~/.<app>):
  the newest mtime of the dir and what is two levels below it.
Programs started from dmenu leave no trace beyond their state dirs."""

from __future__ import annotations

import html
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

HOME = Path.home()
HISTORY_LINE = re.compile(r"^: (\d+):\d+;(.*)$")
SEGMENT_SPLIT = re.compile(r"\|\||&&|[|;&`]|\$\(|\(")
WORD = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
# Prefix commands that run the next word; the value is how many arguments they take first.
WRAPPERS = {
    "sudo": 0, "doas": 0, "env": 0, "nice": 0, "ionice": 0, "time": 0, "exec": 0, "nohup": 0,
    "command": 0, "builtin": 0, "noglob": 0, "stdbuf": 0, "watch": 0, "xargs": 0, "timeout": 1,
    "unbuffer": 0, "chrt": 1, "taskset": 1, "firejail": 0, "torsocks": 0, "proxychains": 0,
}  # fmt: skip
XBEL_APP = re.compile(r'<bookmark:application name="[^"]*" exec="([^"]*)" modified="([^"]+)"')
STATE_ROOTS = (".config", ".local/share", ".local/state", ".cache", ".var/app")
# Home dot dirs that are roots or shared by every program, never one app's state.
NOT_APP_STATE = frozenset(
    {"local", "cache", "config", "var", "ssh", "pki", "gnupg", "icons", "themes", "fonts"}
)
STATE_SCAN_LIMIT = 300


@dataclass
class Use:
    """The latest sign a program ran: epoch seconds and where that came from."""

    when: float
    how: str


def command_words(command: str) -> list[str]:
    """The program each pipeline part of a shell command line runs."""
    out: list[str] = []
    for segment in SEGMENT_SPLIT.split(command):
        words = segment.split()
        skip = 0
        for word in words:
            token = word.strip("'\"")
            if skip:
                skip -= 1
                continue
            if token.startswith("-") or "=" in token or token.replace(".", "").isdigit():
                continue
            base = token.rsplit("/", 1)[-1]
            if base in WRAPPERS:
                skip = WRAPPERS[base]
                continue
            if WORD.match(base):
                out.append(base)
            break
    return out


def zsh_history(path: Path | None = None) -> tuple[dict[str, Use], float | None]:
    """Program -> its latest run in the zsh history, and when the history starts."""
    path = path or Path(os.environ.get("HISTFILE", HOME / ".zsh_history"))
    try:
        text = path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return {}, None
    uses: dict[str, Use] = {}
    first: float | None = None
    for line in text.splitlines():
        match = HISTORY_LINE.match(line)
        if not match:
            continue
        when = float(match.group(1))
        first = when if first is None else min(first, when)
        for word in command_words(match.group(2)):
            if word not in uses or uses[word].when < when:
                uses[word] = Use(when, "zsh history")
    return uses, first


def recently_used(path: Path | None = None) -> dict[str, Use]:
    """Program -> the latest file it opened, from GTK's recently-used.xbel."""
    path = path or HOME / ".local/share/recently-used.xbel"
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return {}
    uses: dict[str, Use] = {}
    for exec_line, modified in XBEL_APP.findall(text):
        words = command_words(html.unescape(exec_line).replace("'", " "))
        try:
            when = datetime.fromisoformat(modified.replace("Z", "+00:00")).timestamp()
        except ValueError:
            continue
        for word in words[:1]:
            if word not in uses or uses[word].when < when:
                uses[word] = Use(when, "recently-used files")
    return uses


def state_dirs(home: Path = HOME) -> dict[str, list[Path]]:
    """Lower-cased app name -> its state dirs and files under the usual roots."""
    out: dict[str, list[Path]] = {}
    for root in STATE_ROOTS:
        try:
            entries = list((home / root).iterdir())
        except OSError:
            continue
        for entry in entries:
            out.setdefault(entry.name.lower(), []).append(entry)
    try:
        dots = [e for e in home.iterdir() if e.name.startswith(".")]
    except OSError:
        dots = []
    for entry in dots:
        key = entry.name[1:].lower()
        if key and key not in NOT_APP_STATE:
            out.setdefault(key, []).append(entry)
    return out


def newest_mtime(path: Path, limit: int = STATE_SCAN_LIMIT) -> float:
    """Newest mtime of a path and of up to `limit` entries at most two levels below it."""
    best = _mtime(path)
    level = [path] if path.is_dir() and not path.is_symlink() else []
    budget = limit
    for _depth in range(2):
        below: list[Path] = []
        for folder in level:
            try:
                with os.scandir(folder) as entries:
                    for entry in entries:
                        if budget <= 0:
                            return best
                        budget -= 1
                        try:
                            best = max(best, entry.stat(follow_symlinks=False).st_mtime)
                        except OSError:
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            below.append(Path(entry.path))
            except OSError:
                continue
        level = below
    return best


def _mtime(path: Path) -> float:
    try:
        return path.lstat().st_mtime
    except OSError:
        return 0.0
