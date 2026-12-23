"""The item cap starts no scan for a call that asks only for lockfile pins it counted."""

from __future__ import annotations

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
    cap.gate(Want("pypi", ("pytest",)), "uv")  # typed, no lockfile holds it: the count must be right
    cap.gate(Want("npm", ("pytest",), locked=pins), "npm")  # counted for another ecosystem only
    assert len(scans) == 3
    cap.COUNT_FILE.unlink()
    monkeypatch.setattr(cap, "current", lambda _age: cap.Snapshot(CAP, 1.0, {}, "fp"))
    assert cap.gate(Want("pypi", ("pytest",), locked=pins), "uv") is not None  # nothing saved: no shortcut
