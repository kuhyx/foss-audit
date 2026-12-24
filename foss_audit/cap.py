"""Hard cap on the scan's item count (every row it shows: programs, dependencies, caches).

The cap lives in `data/cap.json` (`{"maxItems": 6100}`). Each package-manager shim asks `gate`
before it runs: a call whose packages are all counted already (installed, cached, or pinned in a
~/src lockfile) goes ahead, and one that would add new names goes ahead only while the count plus
those names and what they pull in (cap_resolve) stays within the cap. `python -m foss_audit.cap`
rescans, prints `count/cap`, and exits 1 when over; the systemd user timer
runs it every hour. `python -m foss_audit.cap hook` is the pacman PreTransaction hook (as kuhy, via
runuser): it gates every package a transaction installs, `sudo pacman` and AUR helpers included;
a system upgrade is counted but never blocked.

`~/.cache/foss-audit/item-count.json` keeps the last count with the names it saw, per ecosystem
(cap_known), and the fingerprint (cap_fingerprint) of what it counted. A shim trusts it while that
fingerprint still matches and it is under two hours old, else rescans what changed (cap_parts), but
for a call that names only what it counted (`counted`; lockfile pins whatever its age); each
allowed install adds its new names to it, and every full scan (UI, CLI) saves its own count there."""

from __future__ import annotations

import fcntl
import json
import os
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from foss_audit import cap_fingerprint, cap_resolve
from foss_audit.banned.parse import parse_pacman
from foss_audit.cap_known import PACMAN, key
from foss_audit.cap_request import Want
from foss_audit.model import Item

CAP_FILE = Path(__file__).resolve().parent.parent / "data" / "cap.json"
COUNT_FILE = Path.home() / ".cache" / "foss-audit" / "item-count.json"
MAX_AGE_S = 2 * 3600
CAP_WORKERS = 4
FRESH_WORKERS = 1  # the hourly timer's: its unit has MemoryHigh=700M
PARTS = "parts"  # cap_parts' folder, next to COUNT_FILE
SHOWN = 6


@dataclass
class Snapshot:
    count: int
    at: float
    known: dict[str, set[str]] = field(default_factory=dict)
    # cap_fingerprint.fingerprint() when the count was taken; "" never matches.
    fp: str = ""
    # When its oldest part was read (cap_parts); None: all of it at `at`.
    oldest: float | None = None


def limit() -> int:
    """The cap from data/cap.json."""
    return int(json.loads(CAP_FILE.read_text())["maxItems"])


def scan_snapshot(at: float, fresh: bool = False) -> Snapshot:
    """A new count: the sources whose directories changed are read again, the rest are the saved parts
    under two hours old (cap_parts), folded like the scan folds them. `fresh`: every source is read.

    No curated verdicts and no banned-package walk: neither changes the count. A few workers, as most
    calls read a few sources; a fresh one reads them one at a time and so stays near 200 MB."""
    from foss_audit import cap_parts  # noqa: PLC0415
    from foss_audit.fold import fold  # noqa: PLC0415
    from foss_audit.scan import SCANNERS  # noqa: PLC0415

    max_age, workers = (0, FRESH_WORKERS) if fresh else (MAX_AGE_S, CAP_WORKERS)
    found, oldest = cap_parts.scan(SCANNERS, COUNT_FILE.parent / PARTS, at, max_age, workers)
    snap = snapshot_of(fold(found), at)
    snap.oldest = oldest
    return snap


def snapshot_of(items: list[Item], at: float, fp: str = "") -> Snapshot:
    """The count and per-ecosystem names of a folded scan."""
    from foss_audit.cap_known import known  # noqa: PLC0415 - every shim call imports cap; only a scan needs this

    return Snapshot(len(items), at, {eco: set(names) for eco, names in known(items).items()}, fp)


def save(snap: Snapshot) -> None:
    COUNT_FILE.parent.mkdir(parents=True, exist_ok=True)
    known = {eco: sorted(names) for eco, names in snap.known.items()}
    body = {"count": snap.count, "at": snap.at, "known": known, "fp": snap.fp}
    if snap.oldest is not None:
        body["oldest"] = snap.oldest
    tmp = COUNT_FILE.with_suffix(f".{os.getpid()}.tmp")  # concurrent shims each write their own
    tmp.write_text(json.dumps(body))
    tmp.replace(COUNT_FILE)


def load() -> Snapshot:
    raw = json.loads(COUNT_FILE.read_text())
    known = {str(eco): {str(n) for n in names} for eco, names in raw["known"].items()}
    oldest = raw.get("oldest")
    return Snapshot(
        int(raw["count"]),
        float(raw["at"]),
        known,
        str(raw.get("fp", "")),
        None if oldest is None else float(oldest),
    )


def saved() -> Snapshot | None:
    """The saved snapshot, None when there is none that reads."""
    try:
        return load()
    except OSError, ValueError, KeyError, TypeError, AttributeError:
        return None


def trusted(fp: str, at: float, max_age: float) -> Snapshot | None:
    """The saved snapshot when it counted `fp` and every part of it is younger than `max_age`."""
    snap = saved()
    if snap is None or snap.fp != fp:
        return None
    return snap if at - (snap.at if snap.oldest is None else snap.oldest) < max_age else None


@contextmanager
def locked() -> Iterator[None]:
    """The flock next to the count file."""
    COUNT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with COUNT_FILE.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def recount(at: float) -> Snapshot:
    """--fresh (the hourly timer): every source read again, whatever is saved. It takes 40-150 s, so the
    shims' calls are not held for it: only the save is under the lock, and a count begun after this one
    stays (it is newer; the parts this one read are saved for the next)."""
    fp = cap_fingerprint.fingerprint()
    snap = scan_snapshot(at, fresh=True)
    snap.fp = fp
    with locked():
        last = saved()
        if last is None or last.at <= at:
            save(snap)
    return snap


def current(max_age: float = MAX_AGE_S, now: float | None = None) -> Snapshot:
    """The saved snapshot while what it counted is unchanged and it is younger than `max_age`,
    else a new scan (saved). The fingerprint is taken before the scan, so a change during it
    shows on the next call. One scan at a time (locked): 9 agents' shims
    that found the count stale at once each rescanned for 40 s side by side (2026-12-20); now the
    rest wait for the first and take its count when their fingerprint still matches it, or when its
    scan began after they asked: that is newer than the scan they would have made without the wait.
    On a busy PC the fingerprint moves during every scan, and 10 waiters made 10 scans of two
    minutes in a row (2026-12-22); now any number of them costs two at most."""
    at = time.time() if now is None else now
    if max_age <= 0:
        return recount(at)
    fp = cap_fingerprint.fingerprint()
    snap = trusted(fp, at, max_age)
    if snap is not None:
        return snap
    with locked():
        snap = saved()
        if snap is not None and snap.at > at:
            return snap
        fp = cap_fingerprint.fingerprint()
        snap = trusted(fp, at, max_age)
        if snap is None:
            snap = scan_snapshot(time.time() if now is None else now)
            snap.fp = fp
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


def unresolved(names: list[str], manager: str) -> str:
    shown = ", ".join(names[:SHOWN]) + (f" and {len(names) - SHOWN} more" if len(names) > SHOWN else "")
    return (
        f"foss-audit: cannot tell what this {manager} call pulls in with {shown}: the resolver failed "
        "online and from its cache. Refused, so the item count stays exact (data/cap.json): check the "
        "names and versions, or retry online."
    )


def new_names(snap: Snapshot, want: Want) -> list[str] | None:
    """Keys of what the call adds that the snapshot lacks, dependencies included; None when unknown."""
    seen = snap.known.setdefault(want.eco, set())
    typed = sorted({key(want.eco, n) for n in want.names} - seen)
    loose = [n for n in typed if n not in want.locked]
    found = cap_resolve.closure(want.eco, loose, dict(want.specs), want.flags) if loose else []
    if found is None:
        return None
    return sorted(({key(want.eco, n) for n in found} | set(typed)) - seen)


def record(snap: Snapshot, eco: str, new: list[str]) -> None:
    snap.known.setdefault(eco, set()).update(new)
    snap.count += len(new)
    save(snap)


def counted(want: Want) -> bool:
    """Whether the last count saw every name: however old it is for lockfile pins, else under MAX_AGE_S.

    `uv run` in a synced project asks for its lockfile's names each time and adds none. On a busy PC the
    fingerprint moves all the time, so each agent's `uv run` still began, or waited for, a scan of 40 s
    and more, only to pass (2026-12-23). The hourly timer recounts, so the saved names are seldom older.
    `uv run --with X` types X each time: a name the count saw adds nothing to it, deleted since or not."""
    snap = saved()
    keys = {key(want.eco, n) for n in want.names}
    if snap is None or not keys <= snap.known.get(want.eco, set()):
        return False
    return keys <= want.locked or time.time() - snap.at < MAX_AGE_S


def gate(want: Want | None, manager: str, max_age: float = MAX_AGE_S) -> str | None:
    """Refusal text, or None (and the call's new names added to the saved snapshot)."""
    if want is None or not want.names or counted(want):
        return None
    snap = current(max_age)
    new = new_names(snap, want)
    if new is None:
        return unresolved(sorted(want.names), manager)
    if not new:
        return None
    stop = refusal(snap.count, new, limit(), manager)
    if stop is None:
        record(snap, want.eco, new)
    return stop


def ancestors(pid: int, depth: int = 12) -> list[list[str]]:
    """argv of each process above `pid`, nearest first (unreadable ones skipped)."""
    found: list[list[str]] = []
    for _ in range(depth):
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
            pid = int(stat.rpartition(")")[2].split()[1])
            argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        except OSError, ValueError, IndexError:
            break
        found.append([a.decode(errors="replace") for a in argv if a])
        if pid <= 1:
            break
    return found


def upgrade_typed(chain: list[list[str]]) -> list[str] | None:
    """In a system upgrade (`pacman -Syu`, `yay -Syu x`, ...): the names typed with it; else None."""
    managers = [argv[1:] for argv in chain if argv and is_pacman_like(argv[0])]
    sysupgrade = any(
        a == "--sysupgrade" or (a.startswith("-") and not a.startswith("--") and "u" in a[1:])
        for argv in managers
        for a in argv
    )
    if not sysupgrade:
        return None
    return [n for argv in managers for n in parse_pacman(argv).names]


def is_pacman_like(token: str) -> bool:
    base = Path(token).name
    return base.startswith("pacman") or base in ("yay", "paru")


def hook(lines: list[str], chain: list[list[str]]) -> int:
    """pacman hook: the packages a transaction installs (one per line, deps included) must fit.

    No age limit inside pacman (the timer keeps the count fresh), but a changed fingerprint still
    rescans (~25 s): a stale count refused installs for hours once, a true one is worth the wait.
    A system upgrade is never blocked (held-back updates cost more than a few items): what it pulls
    in is counted, and only the names typed with it face the cap; a broken check lets it through.
    A plain install fails closed. No desktop notices: the refusal goes to pacman's output."""
    names = tuple(n for line in lines if (n := line.strip()))
    typed = upgrade_typed(chain)
    if typed is None:
        stop = gate(Want(PACMAN, names), "pacman", max_age=float("inf"))
    else:
        try:
            stop = gate(Want(PACMAN, tuple(n for n in names if n in typed)), "pacman", max_age=float("inf"))
            snap = current(float("inf"))
            if stop is None and (rest := new_names(snap, Want(PACMAN, names))):
                record(snap, PACMAN, rest)
        except Exception as err:  # noqa: BLE001 - an upgrade must not hang on a broken cap check
            sys.stderr.write(f"foss-audit: the cap check broke ({err!r}); this upgrade goes ahead\n")
            return 0
    if stop is None:
        return 0
    sys.stderr.write(stop + "\n")
    return 1


def main(argv: list[str]) -> int:
    """Print `count/cap`; exit 1 when over. `--fresh` ignores the saved count."""
    if argv[:1] == ["hook"]:
        return hook(sys.stdin.readlines(), ancestors(os.getpid()))
    count = current(max_age=0 if "--fresh" in argv else MAX_AGE_S).count
    cap = limit()
    sys.stdout.write(f"{count}/{cap}\n")
    return 1 if count > cap else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
