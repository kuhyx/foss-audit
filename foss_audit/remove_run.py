"""Runs the remove commands of chosen items: POST /api/uninstall, kuhy's own click.

The commands are the scan's own `removeCommand`s, looked up by item id on the
server; the browser only names ids, it never sends a command. Each runs with
no terminal and stdin closed, so the managers that ask first get their
yes-flag (`unattended`). pacman names merge into one transaction; when it
refuses (one name another package still needs), every name is retried alone,
round after round while any still goes, so an order inside the selection
never blocks. Everything else runs one item at a time; a failed item never
stops the rest.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PACMAN = "sudo pacman -Rns "
# (pattern, replacement): managers that prompt get the flag that answers yes.
YES_FLAGS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bsudo pacman -Rns (?!--noconfirm)"), "sudo pacman -Rns --noconfirm "),
    (re.compile(r"(?<!uv )\bpip uninstall (?!-y )"), "pip uninstall -y "),
    (re.compile(r"\bmicromamba remove (?!-y )"), "micromamba remove -y "),
    (re.compile(r"\bflatpak uninstall (?!-y )"), "flatpak uninstall -y "),
    (re.compile(r"\bgem uninstall (?!-x )"), "gem uninstall -x "),
)
# A step a person has to do: an editor to open, the Steam client to answer.
INTERACTIVE = re.compile(r"\$\{EDITOR|\bvi \+|steam://")
STEP_TIMEOUT = 30 * 60
OUTPUT_TAIL = 4000
PLAIN_NAME = re.compile(r"^[\w@%+,./:=-]+$")


def unattended(command: str) -> str | None:
    """`command` with every prompt answered yes, or None when a person has to take part."""
    if INTERACTIVE.search(command):
        return None
    for pattern, replacement in YES_FLAGS:
        command = pattern.sub(replacement, command)
    return command


@dataclass
class Result:
    id: str
    ok: bool
    command: str
    output: str = ""

    def as_json(self) -> dict[str, Any]:
        return {"id": self.id, "ok": self.ok, "command": self.command, "output": self.output}


@dataclass
class Job:
    """One removal run; `snapshot` is what GET /api/uninstall shows."""

    ids: list[str]
    results: list[Result] = field(default_factory=list)
    current: str | None = None
    running: bool = True
    started: float = field(default_factory=time.time)
    finished: float | None = None

    def snapshot(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "total": len(self.ids),
            "done": len(self.results),
            "current": self.current,
            "startedAt": _iso(self.started),
            "finishedAt": None if self.finished is None else _iso(self.finished),
            "results": [result.as_json() for result in self.results],
        }


def _iso(when: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(when))


Runner = Callable[[str], tuple[int, str]]


def run_shell(command: str) -> tuple[int, str]:
    """(exit code, last output) of `command` under bash, in $HOME, with no stdin."""
    env = {**os.environ, "CI": "1", "DEBIAN_FRONTEND": "noninteractive", "PIP_NO_INPUT": "1"}
    try:
        done = subprocess.run(  # noqa: S603 - the scan's own command, chosen by id
            ["/bin/bash", "-c", command],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=STEP_TIMEOUT,
            cwd=Path.home(),
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired as err:
        out = err.stdout if isinstance(err.stdout, str) else ""
        return 124, f"{out}\ntimed out after {STEP_TIMEOUT} s"
    return done.returncode, (done.stdout + done.stderr)[-OUTPUT_TAIL:]


def _pacman_name(command: str) -> str | None:
    rest = command.removeprefix(PACMAN)
    return rest if command.startswith(PACMAN) and PLAIN_NAME.match(rest) else None


class Removal:
    """Runs `commands` ({id: removeCommand}) in `ids` order on a thread; one job at a time."""

    def __init__(self, runner: Runner | None = None, on_done: Callable[[], None] | None = None) -> None:
        self._lock = threading.Lock()
        self._job: Job | None = None
        self._runner = runner
        self._on_done = on_done

    def snapshot(self) -> dict[str, Any] | None:
        with self._lock:
            return None if self._job is None else self._job.snapshot()

    def start(self, ids: Sequence[str], commands: dict[str, str | None]) -> dict[str, Any] | None:
        """The new job's snapshot, or None while one still runs."""
        with self._lock:
            if self._job is not None and self._job.running:
                return None
            job = Job(ids=list(dict.fromkeys(ids)))
            self._job = job
            snapshot = job.snapshot()
        threading.Thread(target=self._run, args=(job, commands), name="removal", daemon=True).start()
        return snapshot

    def wait(self, timeout: float = 10.0) -> None:
        """For tests: block until the job ends."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                if self._job is None or not self._job.running:
                    return
            time.sleep(0.01)

    def _record(self, job: Job, result: Result) -> None:
        with self._lock:
            job.results.append(result)

    def _step(self, job: Job, item_id: str, command: str) -> tuple[bool, str]:
        with self._lock:
            job.current = item_id
        # Looked up per call, so the test suite's stand-in replaces run_shell everywhere.
        code, output = (self._runner or run_shell)(command)
        return code == 0, output

    def _run(self, job: Job, commands: dict[str, str | None]) -> None:
        try:
            pacman: list[tuple[str, str]] = []
            for item_id in job.ids:
                command = commands.get(item_id)
                name = None if command is None else _pacman_name(command)
                if name is not None:
                    pacman.append((item_id, name))
            if pacman:
                self._pacman(job, pacman)
            done = {item_id for item_id, _ in pacman}
            for item_id in job.ids:
                if item_id not in done:
                    self._one(job, item_id, commands.get(item_id))
        finally:
            with self._lock:
                job.running, job.current, job.finished = False, None, time.time()
            if self._on_done is not None:
                self._on_done()

    def _one(self, job: Job, item_id: str, command: str | None) -> None:
        if not command:  # None, or "" from a scanner that found nothing to delete
            self._record(job, Result(item_id, ok=False, command="", output="no remove command"))
            return
        ready = unattended(command)
        if ready is None:
            self._record(
                job, Result(item_id, ok=False, command=command, output="needs a person: run it by hand")
            )
            return
        ok, output = self._step(job, item_id, ready)
        self._record(job, Result(item_id, ok=ok, command=ready, output=output))

    def _pacman(self, job: Job, named: list[tuple[str, str]]) -> None:
        """One transaction for all; if pacman refuses it, rounds of one name each."""
        command = f"{PACMAN}--noconfirm {' '.join(name for _, name in named)}"
        ok, output = self._step(job, named[0][0], command)
        if ok or len(named) == 1:  # one name alone would only repeat the same command
            for item_id, _ in named:
                self._record(job, Result(item_id, ok=ok, command=command, output=output))
            return
        left = list(named)
        last: dict[str, tuple[str, str]] = {}
        while left:
            still: list[tuple[str, str]] = []
            for item_id, name in left:
                single = f"{PACMAN}--noconfirm {name}"
                ok, output = self._step(job, item_id, single)
                # -Rns of an earlier name can take this one along as its unneeded dependency.
                if ok or f"target not found: {name}" in output:
                    self._record(job, Result(item_id, ok=True, command=single, output=output))
                else:
                    still.append((item_id, name))
                    last[item_id] = (single, output)
            if len(still) == len(left):
                break
            left = still
        for item_id, _ in left:
            single, output = last[item_id]
            self._record(job, Result(item_id, ok=False, command=single, output=output))
