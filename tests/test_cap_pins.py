"""The item cap starts no scan for a call that asks only for names it counted."""

from __future__ import annotations

import time

import pytest

from foss_audit import cap, cap_resolve
from foss_audit.cap_request import Want

CAP = 5500  # data/cap.json


def test_gate_never_scans_for_lockfile_pins_it_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    """2026-12-23: with a dozen agents at work each `uv run` in a synced project waited 40 s for a scan."""
    cap.save(cap.Snapshot(CAP, 1.0, {"pypi": {"pytest", "typing-extensions"}}, "an old fingerprint"))
    scans: list[float] = []

    def current(max_age: float) -> cap.Snapshot:
        scans.append(max_age)
        return cap.load()

    monkeypatch.setattr(cap, "current", current)
    monkeypatch.setattr(cap_resolve, "closure", lambda *_args: [])
    pins = frozenset({"pytest", "typing-extensions"})
    assert cap.gate(Want("pypi", ("pytest", "typing_extensions"), locked=pins), "uv") is None
    assert not scans
    refused = cap.gate(Want("pypi", ("pytest", "new"), locked=pins | {"new"}), "uv")  # a pin not counted yet
    assert refused is not None
    assert "new" in refused
    cap.gate(Want("pypi", ("pytest",)), "uv")  # typed, and the count is too old to tell
    cap.gate(Want("npm", ("pytest",), locked=pins), "npm")  # counted for another ecosystem only
    assert len(scans) == 3
    cap.COUNT_FILE.unlink()
    monkeypatch.setattr(cap, "current", lambda _age: cap.Snapshot(CAP, 1.0, {}, "fp"))
    assert cap.gate(Want("pypi", ("pytest",), locked=pins), "uv") is not None  # nothing saved: no shortcut


def test_gate_never_scans_for_a_typed_name_a_recent_count_saw(monkeypatch: pytest.MonkeyPatch) -> None:
    """2026-12-23: each `uv run --with pykeepass` rescanned, over 60 s on a busy PC, only to pass."""
    scans: list[float] = []

    def current(max_age: float) -> cap.Snapshot:
        scans.append(max_age)
        return cap.load()

    monkeypatch.setattr(cap, "current", current)
    monkeypatch.setattr(cap_resolve, "closure", lambda _eco, names, *_args: names)
    cap.save(cap.Snapshot(CAP, time.time() - 60, {"pypi": {"pykeepass"}}, "an old fingerprint"))
    assert cap.gate(Want("pypi", ("PyKeePass",)), "uv") is None
    assert not scans
    assert cap.gate(Want("pypi", ("pykeepass", "new")), "uv") is not None  # one name the count did not see
    cap.save(
        cap.Snapshot(CAP, time.time() - cap.MAX_AGE_S - 1, {"pypi": {"pykeepass"}}, "an old fingerprint")
    )
    assert cap.gate(Want("pypi", ("pykeepass",)), "uv") is None
    assert len(scans) == 2  # the new name, then the old count
