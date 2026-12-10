"""Hard cap on the scan's item count (every row it shows: programs, dependencies, caches).

The cap lives in `data/cap.json` (`{"maxItems": 6000}`). Each package-manager shim asks `gate`
before it runs: a call whose packages are all counted already (installed, cached, or pinned in a
~/src lockfile) goes ahead, and one that would add new names goes ahead only while the count plus
those names and what they pull in (cap_resolve) stays within the cap. `python -m foss_audit.cap`
rescans, prints `count/cap`, and exits 1 (with a desktop notice) when over; the systemd user timer
runs it every hour. `python -m foss_audit.cap hook` is the pacman PreTransaction hook (as kuhy, via
runuser): it gates every package a transaction installs, `sudo pacman` and AUR helpers included.

`~/.cache/foss-audit/item-count.json` keeps the last count with the names it saw, per ecosystem
(cap_known), for two hours, so a shim rescans only when the timer has not run; each allowed install
adds its new names to it."""

from __future__ import annotations

import contextlib
import json
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from foss_audit import cap_resolve
from foss_audit.cap_known import PACMAN, key
from foss_audit.cap_request import Want

CAP_FILE = Path(__file__).resolve().parent.parent / "data" / "cap.json"
COUNT_FILE = Path.home() / ".cache" / "foss-audit" / "item-count.json"
MAX_AGE_S = 2 * 3600
CAP_WORKERS = 1
SHOWN = 6


@dataclass
class Snapshot:
    count: int
    at: float
    known: dict[str, set[str]] = field(default_factory=dict)


def limit() -> int:
    """The cap from data/cap.json."""
    return int(json.loads(CAP_FILE.read_text())["maxItems"])


def scan_snapshot(at: float) -> Snapshot:
    """A fresh count: the scan's sources one at a time, folded like the scan folds them.

    No curated verdicts and no banned-package walk: neither changes the count, and this way
    the hourly run stays near 200 MB where the 12-worker UI scan takes ~600 MB."""
    from foss_audit.cap_known import known  # noqa: PLC0415 - every shim call imports cap; only a rescan needs these
    from foss_audit.fold import fold  # noqa: PLC0415
    from foss_audit.progress import ScanProgress  # noqa: PLC0415
    from foss_audit.scan import SCANNERS  # noqa: PLC0415
    from foss_audit.scan_runner import run_sources  # noqa: PLC0415

    found, _ = run_sources(SCANNERS, ScanProgress(), workers=CAP_WORKERS)
    items = fold(found)
    return Snapshot(len(items), at, {eco: set(names) for eco, names in known(items).items()})


def save(snap: Snapshot) -> None:
    COUNT_FILE.parent.mkdir(parents=True, exist_ok=True)
    known = {eco: sorted(names) for eco, names in snap.known.items()}
    COUNT_FILE.write_text(json.dumps({"count": snap.count, "at": snap.at, "known": known}))


def load() -> Snapshot:
    raw = json.loads(COUNT_FILE.read_text())
    known = {str(eco): {str(n) for n in names} for eco, names in raw["known"].items()}
    return Snapshot(int(raw["count"]), float(raw["at"]), known)


def current(max_age: float = MAX_AGE_S, now: float | None = None) -> Snapshot:
    """The saved snapshot while fresh, else a new scan (saved)."""
    at = time.time() if now is None else now
    try:
        snap = load()
        if at - snap.at < max_age:
            return snap
    except OSError, ValueError, KeyError, TypeError, AttributeError:
        pass
    snap = scan_snapshot(at)
    save(snap)
    return snap


def refusal(count: int, new: list[str], cap: int, manager: str) -> str | None:
    """The message that stops a call whose new names would pass the cap, None while they fit."""
    if count + len(new) <= cap:
        return None
    more = f" and {len(new) - SHOWN} more" if len(new) > SHOWN else ""
    return (
        f"foss-audit: {count} items installed; this {manager} call adds {len(new)} new "
        f"({', '.join(new[:SHOWN])}{more}), past the cap of {cap} (data/cap.json). "
        "Refused: uninstall something first (see the foss-audit UI)."
    )


def gate(want: Want | None, manager: str, max_age: float = MAX_AGE_S) -> str | None:
    """Refusal text, or None (and the call's new names added to the saved snapshot)."""
    if want is None or not want.names:
        return None
    snap = current(max_age)
    seen = snap.known.setdefault(want.eco, set())
    typed = sorted({key(want.eco, n) for n in want.names} - seen)
    if not typed:
        return None
    new = sorted({key(want.eco, n) for n in cap_resolve.closure(want.eco, typed)} - seen)
    stop = refusal(snap.count, new, limit(), manager)
    if stop is None:
        seen.update(new)
        snap.count += len(new)
        save(snap)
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


def hook(lines: list[str]) -> int:
    """pacman hook: the packages a transaction installs (one per line, deps included) must fit.

    The saved count is used however old (the timer keeps it fresh): no 25 s rescan inside pacman."""
    names = tuple(n for line in lines if (n := line.strip()))
    stop = gate(Want(PACMAN, names), "pacman", max_age=float("inf"))
    if stop is None:
        return 0
    sys.stderr.write(stop + "\n")
    notify(stop)
    return 1


def main(argv: list[str]) -> int:
    """Print `count/cap`; exit 1 (and notify) when over. `--fresh` ignores the saved count."""
    if argv[:1] == ["hook"]:
        return hook(sys.stdin.readlines())
    count = current(max_age=0 if "--fresh" in argv else MAX_AGE_S).count
    cap = limit()
    sys.stdout.write(f"{count}/{cap}\n")
    if count > cap:
        notify(f"{count} items installed, over the cap of {cap}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
