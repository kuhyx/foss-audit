"""Hard cap on the scan's item count (every row it shows: programs, dependencies, caches).

The cap lives in `data/cap.json` (`{"maxItems": 5000}`). The package-manager shims refuse an install
that names packages while the count is at or over the cap; `python -m foss_audit.cap` prints the count
and exits 1 (with a desktop notice) when over it, which the systemd user timer runs every hour.
The last count is kept in `~/.cache/foss-audit/item-count.json` for ten minutes, so a run of
installs does not rescan each time; each allowed install adds its package count to it."""

from __future__ import annotations

import contextlib
import json
import subprocess
import sys
import time
from pathlib import Path

CAP_FILE = Path(__file__).resolve().parent.parent / "data" / "cap.json"
COUNT_FILE = Path.home() / ".cache" / "foss-audit" / "item-count.json"
MAX_AGE_S = 600


def limit() -> int:
    """The cap from data/cap.json."""
    return int(json.loads(CAP_FILE.read_text())["maxItems"])


def scan_count() -> int:
    """A fresh scan's item count."""
    from foss_audit.scan import run_scan  # noqa: PLC0415 - every shim call imports cap; only a rescan needs scan

    return len(run_scan()["items"])


def save(count: int, at: float) -> None:
    COUNT_FILE.parent.mkdir(parents=True, exist_ok=True)
    COUNT_FILE.write_text(json.dumps({"count": count, "at": at}))


def current(max_age: float = MAX_AGE_S, now: float | None = None) -> int:
    """The item count: the cached one while fresh, else a new scan (and the cache refreshed)."""
    at = time.time() if now is None else now
    try:
        saved = json.loads(COUNT_FILE.read_text())
        if at - float(saved["at"]) < max_age:
            return int(saved["count"])
    except OSError, ValueError, KeyError, TypeError:
        pass
    count = scan_count()
    save(count, at)
    return count


def refusal(count: int, cap: int, manager: str) -> str | None:
    """The message that stops an install at or over the cap, None while there is room."""
    if count < cap:
        return None
    return (
        f"foss-audit: {count} items installed, the cap is {cap} (data/cap.json). "
        f"Refusing this {manager} install: uninstall something first (see the foss-audit UI)."
    )


def gate(names: list[str], manager: str) -> str | None:
    """Refusal text for an install of `names`, or None (and the cached count raised by len(names))."""
    if not names:
        return None
    count = current()
    stop = refusal(count, limit(), manager)
    if stop is None:
        save(count + len(names), time.time())
    return stop


def notify(text: str) -> None:
    """A desktop notice; silent when notify-send is missing."""
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        subprocess.run(
            ["notify-send", "-u", "critical", "foss-audit cap", text],
            check=False,
            timeout=10,
            capture_output=True,
        )


def main(argv: list[str]) -> int:
    """Print `count/cap`; exit 1 (and notify) when over. `--fresh` ignores the cached count."""
    count = current(max_age=0 if "--fresh" in argv else MAX_AGE_S)
    cap = limit()
    sys.stdout.write(f"{count}/{cap}\n")
    if count > cap:
        notify(f"{count} items installed, over the cap of {cap}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
