"""The item cap: saved snapshot, only new names count, the shim gate and the timer's check."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from banned_helpers import make_banned, write_curated

from foss_audit import cap, cap_fingerprint, cap_parts, cap_resolve, fold
from foss_audit.banned import approvals, check, cli
from foss_audit.cap import scan_snapshot as real_scan_snapshot
from foss_audit.cap_request import Want
from foss_audit.model import Item


@pytest.fixture(autouse=True)
def quiet(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[list[str]]]:
    """Desktop notices sent (there must be none); other subprocess calls run as usual."""
    sent: list[list[str]] = []
    real = subprocess.run

    def spy(cmd: list[str], *args: object, **kwargs: object) -> object:
        if cmd and cmd[0] == "notify-send":
            sent.append(cmd)
            return None
        return real(cmd, *args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(subprocess, "run", spy)
    monkeypatch.setattr(approvals, "human_terminal", lambda: False)
    yield sent
    assert not sent, "no desktop notices"


CAP = 5500  # data/cap.json


def seed(count: int, known: dict[str, set[str]]) -> None:
    cap.save(cap.Snapshot(count, 1e12, known, "fp"))


def test_limit_reads_data_cap_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert cap.limit() == CAP  # the real file
    monkeypatch.setattr(cap, "CAP_FILE", tmp_path / "cap.json")
    (tmp_path / "cap.json").write_text('{"maxItems": 7}')
    assert cap.limit() == 7


def test_scan_snapshot_folds_the_parts_and_dates_the_oldest(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[object] = []

    def scan(scanners: object, folder: Path, *args: object) -> tuple[list[Item], float]:
        seen.extend([folder, *args])
        return [
            Item(name="Requests", source="pip-cache", verdict="foss"),
            Item(name="x", source="docker", verdict="foss"),
        ], 4.0

    monkeypatch.setattr(cap_parts, "scan", scan)
    monkeypatch.setattr(fold, "fold", lambda items: items)
    snap = real_scan_snapshot(5.0)
    assert (snap.count, snap.at, snap.oldest, snap.known) == (2, 5.0, 4.0, {"pypi": {"requests"}})
    assert seen == [cap.COUNT_FILE.parent / cap.PARTS, 5.0, cap.MAX_AGE_S, cap.CAP_WORKERS]


def test_a_count_is_as_old_as_its_oldest_part(cap_count: list[int]) -> None:
    cap_count[0] = 7
    cap.save(cap.Snapshot(5, 9000.0, {}, "fp", oldest=2000.0))
    assert cap.current(now=2000.0 + cap.MAX_AGE_S - 1).count == 5
    assert cap.current(now=2000.0 + cap.MAX_AGE_S).count == 7


def test_current_scans_once_then_trusts_the_snapshot_while_fresh(cap_count: list[int]) -> None:
    cap_count[0] = 42
    assert cap.current(now=1000.0).count == 42
    cap_count[0] = 99
    assert cap.current(now=1000.0 + cap.MAX_AGE_S - 1).count == 42
    assert cap.current(now=1000.0 + cap.MAX_AGE_S).count == 99
    saved = {"count": 99, "at": 1000.0 + cap.MAX_AGE_S, "known": {}, "fp": "fp"}
    assert json.loads(cap.COUNT_FILE.read_text()) == saved


def test_current_rescans_once_what_it_counted_changes(
    cap_count: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The 2026-12-17 stale gate: an archive clone was trimmed, yet shims kept refusing with the
    count taken before it until the two hours ran out."""
    cap_count[0] = 6312
    assert cap.current(now=1000.0).count == 6312
    cap_count[0] = 5058
    assert cap.current(now=1001.0).count == 6312  # nothing changed: the saved count holds
    monkeypatch.setattr(cap_fingerprint, "fingerprint", lambda: "trimmed")
    assert cap.current(now=1002.0).count == 5058  # young, but its fingerprint no longer matches
    assert cap.current(now=1003.0, max_age=float("inf")).count == 5058  # the pacman hook's call too
    cap_count[0] = 1
    assert cap.current(now=1004.0, max_age=float("inf")).count == 5058


def test_a_snapshot_without_a_fingerprint_is_rescanned(cap_count: list[int]) -> None:
    cap.COUNT_FILE.parent.mkdir(parents=True)
    cap.COUNT_FILE.write_text('{"count": 6312, "at": 1e12, "known": {}}')  # written before fingerprints
    cap_count[0] = 5058
    assert cap.current(now=1e12).count == 5058


@pytest.mark.parametrize(
    "body", ["{", '{"at": 1, "count": 1}', '{"count": 1, "at": null, "known": {}}', "[]"]
)
def test_current_rescans_on_a_broken_or_old_file(cap_count: list[int], body: str) -> None:
    cap.COUNT_FILE.parent.mkdir(parents=True)
    cap.COUNT_FILE.write_text(body)
    cap_count[0] = 5
    assert cap.current().count == 5


def test_refusal_names_the_new_packages_past_the_cap() -> None:
    assert cap.refusal(4999, ["a"], 5000, "pip") is None
    text = cap.refusal(4999, list("abcdefgh"), 5000, "yay")
    assert text is not None
    assert "adds 8 new (a, b, c, d, e, f and 2 more)" in text and "cap of 5000" in text
    assert "adds 1 new (z)," in (cap.refusal(5000, ["z"], 5000, "pip") or "")


def test_gate_counts_only_names_the_scan_has_not_seen() -> None:
    assert cap.gate(None, "pip") is None
    assert cap.gate(Want("pypi", ()), "pip") is None
    assert not cap.COUNT_FILE.exists()  # no scan for a call that fetches nothing
    seed(CAP, {"pypi": {"requests"}})
    assert cap.gate(Want("pypi", ("Requests",)), "pip") is None  # cached already: no new item
    assert cap.gate(Want("npm", ("requests",)), "npm") is not None  # another ecosystem's name is new
    seed(CAP - 2, {"pypi": {"requests"}})
    assert cap.gate(Want("pypi", ("a", "requests")), "pip") is None
    assert cap.gate(Want("pypi", ("a",)), "pip") is None  # counted by the call before
    assert cap.gate(Want("pypi", ("b", "c")), "pip") is not None
    saved = json.loads(cap.COUNT_FILE.read_text())
    assert saved["count"] == CAP - 1 and saved["known"]["pypi"] == ["a", "requests"] and saved["at"] == 1e12


def test_main_prints_and_exits_1_only_over_the_cap(
    cap_count: list[int], capsys: pytest.CaptureFixture[str]
) -> None:
    cap_count[0] = CAP
    assert cap.main([]) == 0
    cap_count[0] = CAP + 1
    assert cap.main([]) == 0  # the saved count is still fresh
    assert cap.main(["--fresh"]) == 1
    assert capsys.readouterr().out == f"{CAP}/{CAP}\n{CAP}/{CAP}\n{CAP + 1}/{CAP}\n"


def test_shim_refuses_only_new_names_past_the_cap(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    banned, log = make_banned(tmp_path), tmp_path / "approvals.log"
    seed(CAP, {"pypi": {"requests"}, "npm": {"left-pad"}})
    assert check.run_shim_check("pip3", ["install", "flask"], log, banned) == 1
    assert "adds 1 new (flask)" in capsys.readouterr().err
    assert check.run_shim_check("pip3", ["install", "requests"], log, banned) == 0
    assert check.run_shim_check("pip", ["install", "--dry-run", "flask"], log, banned) == 0
    assert check.run_shim_check("pacman", ["-Syu"], log, banned) == 0  # an upgrade names no package
    assert check.run_shim_check("npm", ["install", "left-pad@1"], log, banned) == 0  # no ban check for npm
    assert check.run_shim_check("cargo", ["install", "ripgrep"], log, banned) == 1


def test_shim_applies_the_cap_after_an_approval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    banned, log = make_banned(tmp_path), tmp_path / "approvals.log"
    monkeypatch.setattr(approvals, "prompt_approve", lambda pkg, path, _: approvals.record(pkg, path))
    seed(CAP, {})
    assert check.run_shim_check("pip", ["install", "nvidia-cufft"], log, banned) == 1
    seed(0, {})
    assert check.run_shim_check("pip", ["install", "nvidia-cufft"], log, banned) == 0


def test_cli_check_fails_closed_when_the_count_breaks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(at: float) -> cap.Snapshot:
        raise RuntimeError("scan broke")

    monkeypatch.setattr(cap, "scan_snapshot", boom)
    curated = write_curated(tmp_path / "c.json")
    argv = [
        "--curated",
        str(curated),
        "--approvals",
        str(tmp_path / "a.log"),
        "check",
        "pip",
        "--",
        "install",
        "x",
    ]
    assert cli.main(argv) == 3
    assert "RuntimeError: scan broke" in capsys.readouterr().err


def test_gate_resolves_only_new_names_and_counts_their_deps(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[list[str]] = []

    def deps(names: list[str], flags: tuple[str, ...]) -> list[str]:
        asked.append(names)
        return [*names, "Werkzeug", "click", "requests"]

    monkeypatch.setattr(cap_resolve, "RESOLVERS", {"pypi": deps})
    seed(CAP - 3, {"pypi": {"requests", "jinja2"}})
    assert cap.gate(Want("pypi", ("requests",)), "pip") is None
    assert asked == []  # nothing new: nothing to resolve
    assert cap.gate(Want("pypi", ("flask", "jinja2")), "pip") is None  # flask, werkzeug, click: 3 fit
    assert asked == [["flask"]]
    assert cap.gate(
        Want("pypi", ("Django", "lockpin"), {"django": "django>=5"}, locked=frozenset({"lockpin"})), "pip"
    )
    assert asked[-1] == ["django>=5"]  # the typed spec; a lockfile name is never resolved
    assert sorted(cap.load().known["pypi"]) == ["click", "flask", "jinja2", "requests", "werkzeug"]
    stop = cap.gate(Want("pypi", ("django",)), "pip")
    assert stop is not None and "adds 1 new (django)" in stop  # its deps are all known now


def test_hook_gates_the_transaction_on_the_saved_count_however_old(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cap.save(cap.Snapshot(CAP, 1.0, {"pacman": {"zsh"}}, "fp"))  # decades old but unchanged: no rescan
    monkeypatch.setattr(cap, "scan_snapshot", lambda at: pytest.fail("rescan inside pacman"))
    monkeypatch.setattr(
        cap, "ancestors", lambda pid: [["python3"], ["runuser"], ["/usr/bin/pacman", "-S", "x"]]
    )
    monkeypatch.setattr(sys, "stdin", io.StringIO("zsh\n\n"))
    assert cap.main(["hook"]) == 0
    monkeypatch.setattr(sys, "stdin", io.StringIO("zsh\nfish\n"))
    assert cap.main(["hook"]) == 1
    assert "this pacman call adds 1 new (fish)" in capsys.readouterr().err


def test_gate_refuses_what_it_cannot_resolve(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cap_resolve, "RESOLVERS", {"cargo": lambda specs, flags: None})
    seed(0, {"cargo": {"serde"}})
    stop = cap.gate(Want("cargo", tuple("abcdefgh")), "cargo")
    assert (
        stop is not None
        and "cannot tell what this cargo call pulls in with a, b, c, d, e, f and 2 more" in stop
    )
    assert cap.gate(Want("cargo", ("serde",)), "cargo") is None  # known: nothing to resolve
    assert cap.gate(Want("cargo", ("x",), locked=frozenset({"x"})), "cargo") is None  # pinned by a lockfile
    assert cap.load().count == 1


def test_upgrade_typed_reads_the_pacman_and_helper_argv() -> None:
    assert cap.upgrade_typed([["runuser"], ["/usr/bin/pacman.orig", "-S", "--asdeps", "dep"]]) is None
    assert cap.upgrade_typed([["pacman", "-Syu"]]) == []
    assert cap.upgrade_typed([["pacman", "-S", "--asdeps", "d"], ["sudo"], ["yay", "-Syu", "foo"]]) == [
        "d",
        "foo",
    ]
    assert cap.upgrade_typed([["paru", "--sync", "--sysupgrade", "x"]]) == ["x"]
    assert cap.upgrade_typed([[], ["bash", "-Syu"]]) is None  # only package managers count


def test_ancestors_walks_proc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    chain = cap.ancestors(os.getpid())
    assert chain and chain[0]  # pytest's parent: some shell or runner
    assert cap.ancestors(os.getpid(), depth=1) == chain[:1]
    assert cap.ancestors(10**9) == []  # no such process
    assert cap.ancestors(1) == []  # init's parent is no process


def test_hook_lets_a_system_upgrade_through_and_counts_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cap.save(cap.Snapshot(CAP - 1, 1.0, {"pacman": {"zsh"}}, "fp"))
    upgrade = [["python3"], ["/usr/bin/pacman", "-Syu", "fish"]]
    assert cap.hook(["zsh\n", "newdep\n"], upgrade) == 0  # one new dep fits
    assert cap.load().count == CAP
    assert cap.hook(["dep2\n", "dep3\n"], upgrade) == 0  # past the cap, yet an upgrade goes ahead
    assert cap.load().count == CAP + 2 and capsys.readouterr().err == ""  # counted, silently
    assert cap.hook(["fish\n", "dep4\n"], upgrade) == 1  # what was typed with -Syu still faces the cap
    assert "adds 1 new (fish)" in capsys.readouterr().err and cap.load().count == CAP + 2
    assert cap.hook(["zsh\n"], upgrade) == 0 and cap.load().count == CAP + 2

    def broken(at: float) -> cap.Snapshot:
        raise OSError("disk")

    cap.COUNT_FILE.unlink()
    monkeypatch.setattr(cap, "scan_snapshot", broken)
    assert cap.hook(["x\n"], upgrade) == 0 and "the cap check broke" in capsys.readouterr().err
    with pytest.raises(OSError, match="disk"):
        cap.hook(["x\n"], [["pacman", "-S", "x"]])  # a plain install fails closed (pacman aborts)


def test_a_shim_that_waited_for_the_scan_takes_its_count(
    cap_count: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """2026-12-20: 9 agents' shims found the count stale at once and each rescanned for 40 s."""
    cap_count[0] = 5058  # what a second scan would count

    def first_scan_lands(fd: object, op: int) -> None:  # the lock frees once the first shim saved
        cap.save(cap.Snapshot(6312, 1000.0, {}, "fp"))

    monkeypatch.setattr(cap.fcntl, "flock", first_scan_lands)
    assert cap.current(now=1001.0).count == 6312
    assert sorted(p.name for p in cap.COUNT_FILE.parent.iterdir()) == ["item-count.json", "item-count.lock"]


def test_a_waiter_takes_a_scan_begun_after_it_asked_though_the_fingerprint_moved_on(
    cap_count: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """2026-12-22: installs of 16 sessions moved the fingerprint during every scan, so 10 waiting
    shims scanned one after the other, two minutes each."""
    cap_count[0] = 5058  # what a scan of its own would count
    began = [1002.0]
    monkeypatch.setattr(
        cap.fcntl, "flock", lambda fd, op: cap.save(cap.Snapshot(6312, began[0], {}, "moved on"))
    )
    assert cap.current(now=1001.0).count == 6312
    began[0] = 1000.0  # begun before the call: it may lack what changed in between
    cap.COUNT_FILE.unlink()
    assert cap.current(now=1001.0).count == 5058


def test_a_scan_is_dated_by_its_start_not_by_the_wait_before_it(
    cap_count: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [1000.0]
    monkeypatch.setattr(cap.time, "time", lambda: clock[0])
    monkeypatch.setattr(cap.fcntl, "flock", lambda fd, op: clock.__setitem__(0, 1090.0))
    assert cap.current().at == 1090.0
