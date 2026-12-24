"""scripts/phone_off_all.py: all questions first, then every app, and a stop when the phone suffers."""

import fcntl
import itertools

import pytest

from scripts import phone_adb, phone_off, phone_off_all
from tests.test_phone_off import MAPS, FakePhone

TIPS, GOOGLE = "com.google.android.apps.tips", "com.google.android.googlequicksearchbox"


class Typed(FakePhone):
    """Remembers what was typed over stdin; `sim` is the SIM state after a restart."""

    def __init__(self, on, sim="LOADED", **fault):
        super().__init__(on, geo=(MAPS, "other.maps"), **fault)
        self.sim, self.secrets = sim, []

    def sh(self, command, tries=4):
        if command == "getprop gsm.sim.state":
            return self.sim
        if command == "getprop sys.user.0.ce_available":
            return "true"
        return super().sh(command, tries)

    def secret(self, command):
        self.secrets.append(command)
        return "Lock credential verified successfully" if "2468" in command else ""


@pytest.fixture
def run(monkeypatch, tmp_path):
    monkeypatch.setattr(phone_adb.time, "sleep", lambda _: None)
    monkeypatch.setattr(phone_off_all, "STATE", tmp_path)
    monkeypatch.setattr(phone_off_all, "lease", lambda *_: True)

    def go(phone, answer="y", code="", serial="emulator"):
        monkeypatch.setattr(phone_off_all, "Phone", lambda _: phone)
        monkeypatch.setattr(phone_off_all.getpass, "getpass", lambda _: code)
        monkeypatch.setattr("builtins.input", lambda _: answer)
        return phone_off_all.main(["--serial", serial])

    return go


def test_every_app_goes_off_after_one_round_of_questions(run):
    phone = Typed([TIPS, MAPS, GOOGLE])
    assert run(phone) == 0
    assert (phone.off, phone.boots) == ({TIPS, MAPS, GOOGLE}, 3)


def test_a_no_leaves_that_app_and_its_assistant_job_alone(run):
    phone = Typed([TIPS, GOOGLE])
    assert run(phone, answer="n") == 0
    assert (phone.on, phone.off) == ({GOOGLE}, {TIPS})
    assert not [line for line in phone.log if "MANAGE_DEFAULT_APP" in line]


def test_a_phone_that_suffers_ends_the_run(run, capsys):
    phone = Typed([TIPS, MAPS], silent=("pidof",))
    assert run(phone) == 1
    assert phone.off == set()
    assert "Stopped" in capsys.readouterr().out


def test_without_a_backup_no_app_is_touched(run, monkeypatch):
    monkeypatch.setattr(phone_off_all, "back_up", lambda _: False)
    phone = Typed([TIPS])
    assert run(phone, serial=phone_off_all.SERIAL) == 1
    assert (phone.on, phone.boots) == ({TIPS}, 0)


@pytest.mark.parametrize(("codes", "ready"), [([75, 75, 0], True), ([75, 48], False)])
def test_the_focuser_build_waits_for_its_turn(monkeypatch, codes, ready):
    left, looks = iter(codes), iter([False, True])
    monkeypatch.setattr(phone_off_all, "focuser_ready", lambda _: next(looks))
    done = lambda call, **_: phone_off_all.subprocess.CompletedProcess(call, next(left))  # noqa: E731
    monkeypatch.setattr(phone_off_all.subprocess, "run", done)
    assert phone_off_all.update_focuser(Typed([])) == ready
    assert list(left) == []


@pytest.mark.parametrize(("code", "kept"), [("2468", "2468"), ("1111", "")])
def test_only_the_right_code_is_kept(run, code, kept):
    phone = Typed([])
    assert run(phone, code=code) == 0
    assert phone.code == kept


@pytest.mark.parametrize(
    ("before", "after", "typed"),
    [("LOADED", "LOADED", 1), ("LOADED", "PIN_REQUIRED", 0), ("PIN_REQUIRED", "PIN_REQUIRED", 0)],
)
def test_the_code_is_never_typed_where_the_sim_card_asks_for_its_pin(monkeypatch, before, after, typed):
    monkeypatch.setattr(phone_adb.time, "sleep", lambda _: None)
    phone = Typed([], sim=after)
    phone.code, phone.sims = "2468", before
    assert (phone.unlock(), len(phone.secrets)) == (bool(typed), typed)


def test_a_restart_types_the_code_once(monkeypatch):
    clock, tries = itertools.count(0, 30), []
    monkeypatch.setattr(phone_off.time, "sleep", lambda _: None)
    monkeypatch.setattr(phone_off.time, "monotonic", lambda: next(clock))
    phone = Typed([])
    phone.unlock = lambda: tries.append(1)
    still_locked = lambda command: "" if "svc" in command else "new\n1\nfalse"  # noqa: E731
    phone.now = still_locked
    assert (phone_off.restart(phone), len(tries)) == (False, 1)


def test_a_second_window_does_not_touch_the_phone(run, tmp_path, capsys):
    phone = Typed([TIPS])
    with (tmp_path / "phone_off_all.lock").open("w") as first:
        fcntl.flock(first, fcntl.LOCK_EX)
        assert run(phone) == 2
    assert (phone.log, phone.secrets) == ([], [])
    assert "another window" in capsys.readouterr().out


def test_the_watch_waits_for_the_usb_lead(monkeypatch):
    air = f"{phone_off_all.SERIAL}:5555 device product:x\n"
    seen, opened = iter([air, f"{phone_off_all.SERIAL}   device usb:1-2 product:x\n"]), []

    def fake(call, **_):
        opened.append(call[0])
        out = next(seen) if call[0] == "adb" else ""
        return phone_off_all.subprocess.CompletedProcess(call, 0, out, "")

    monkeypatch.setattr(phone_off_all.subprocess, "run", fake)
    monkeypatch.setattr(phone_off_all.time, "sleep", lambda _: None)
    assert phone_off_all.watch() == 0
    assert opened == ["notify-send", "adb", "adb", "terminator"]
