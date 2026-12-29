"""scripts/phone_off.py: one Google app off at a time, and on again when the phone suffers."""

import json

import pytest

from scripts import phone_adb, phone_off

GBOARD = "com.google.android.inputmethod.latin"
MAPS = "com.google.android.apps.maps"
RULES = {
    "blockable_system_packages": [],
    "never_disable_prefixes": ["com.kuhy.focus_owner"],
    "allowed_prefixes": ["com.kuhy"],
    "night_allowed_prefixes": ["com.kuhy"],
    "night_blocked_packages": ["com.kuhy.no_night"],
    "always_blocked_packages": [],
    "allowed_packages": ["day.only", "every.mode"],
    "night_allowed_packages": ["every.mode"],
    "lockdown_allowed_packages": ["every.mode", "com.kuhy.in_lockdown", "com.kuhy.no_night"],
}


class FakePhone(phone_off.Phone):
    """A phone in memory: `loses` forgets the state at the reboot, `breaks` crashes with that app off,
    `silent` never answers these commands, `deaf` misses that many restart commands.
    """

    def __init__(self, on, keyboards=(GBOARD,), geo=(MAPS,), **fault):
        self.on, self.off, self.boots, self.log = set(on), set(), 0, []
        self.keys, self.geo = keyboards, geo
        self.loses, self.breaks = fault.get("loses"), fault.get("breaks")
        self.about = fault.get("about", "privateFlags=[ PARTIALLY_DIRECT_BOOT_AWARE ]")
        self.silent, self.deaf = fault.get("silent", ()), fault.get("deaf", 0)

    def sh(self, command, tries=4):  # noqa: PLR0911, PLR0912 - one branch per adb command
        self.log.append(command)
        if any(part in command for part in self.silent):
            raise phone_adb.NoAnswerError(command)
        word = command.split()
        if command.startswith("pm disable-user"):
            self.on.discard(word[-1])
            self.off.add(word[-1])
        elif command.startswith("pm enable"):
            self.off.discard(word[-1])
            self.on.add(word[-1])
            return f"Package {word[-1]} new state: enabled"
        elif command == "svc power reboot" and self.deaf:
            self.deaf -= 1
        elif command == "svc power reboot":
            self.boots += 1
            if self.loses:
                self.on |= self.off
                self.off = set()
        elif command.startswith("pm list packages"):
            there = {"-d": self.off, "-e": self.on, "-s": set()}.get(word[-1], self.on | self.off)
            return "\n".join(f"package:{name}" for name in there)
        elif command.startswith("cat /proc"):
            return f"boot{self.boots}\n1\ntrue" if "getprop" in command else f"boot{self.boots}"
        elif command.startswith("pidof"):
            return "10" if self.breaks in self.off and self.boots else "10\n20"
        elif command.startswith("dumpsys package"):
            return self.about
        elif command == "ime list -s":
            return "\n".join(f"{k}/.Ime" for k in self.keys if k not in self.off)
        elif command.endswith("default_input_method"):
            return f"{self.keys[-1]}/.Ime"
        elif "query-activities" in command:
            return "\n".join(
                f"  {p}/.Main" for p in (self.geo if "geo:" in command else ("a.b",)) if p not in self.off
            )
        elif command.startswith("pm path"):
            return "package:/data/app/f.apk"
        elif command.startswith("unzip"):
            return json.dumps(RULES)
        elif command == "getprop sys.boot_completed":
            return "1"
        return ""


@pytest.fixture
def run(monkeypatch):
    monkeypatch.setattr(phone_off.time, "sleep", lambda _: None)

    def go(phone, *argv):
        monkeypatch.setattr(phone_off, "Phone", lambda _: phone)
        return phone_off.main(list(argv))

    return go


def test_an_app_goes_off_and_stays_off_over_a_reboot(run):
    phone = FakePhone([MAPS], geo=(MAPS, "other.maps"))
    assert run(phone, "off", MAPS) == 0
    assert (phone.off, phone.boots) == ({MAPS}, 1)


@pytest.mark.parametrize("core", ["com.android.systemui", "com.android.settings", "com.google.android.gms"])
def test_a_part_of_android_is_never_touched(run, core):
    phone = FakePhone([core])
    assert run(phone, "off", core) == 2
    assert phone.on == {core}


def test_without_another_app_for_the_job_it_stays_on(run, capsys):
    phone = FakePhone([MAPS])
    assert run(phone, "off", MAPS) == 1
    assert "no other app does its job" in capsys.readouterr().out
    assert MAPS in phone.on


@pytest.mark.parametrize(
    ("other", "code"),
    [
        ("day.only", 1),
        ("not.listed", 1),
        ("com.kuhy.keys", 1),  # kuhy's own apps are hidden in a lockdown unless its list names them
        ("com.kuhy.no_night", 1),
        ("com.kuhy.in_lockdown", 0),
        ("every.mode", 0),
    ],
)
def test_gboard_needs_a_keyboard_that_focuser_never_hides(run, other, code):
    phone = FakePhone([GBOARD], keyboards=(GBOARD, other))
    assert run(phone, "off", GBOARD, "--done") == code
    assert (GBOARD in phone.off) == (code == 0)


def test_gboard_needs_a_keyboard_that_works_before_the_first_unlock(run, capsys):
    phone = FakePhone([GBOARD, "every.mode"], keyboards=(GBOARD, "every.mode"), about="flags=[ HAS_CODE ]")
    assert run(phone, "off", GBOARD, "--done") == 1
    assert "no other app does its job" in capsys.readouterr().out
    assert phone.off == set()


@pytest.mark.parametrize(
    "about",
    ["flags=[ SYSTEM HAS_CODE PERSISTENT ]", "sharedUser=SharedUserSetting{1a2b android.uid.phone/1001}"],
)
def test_an_app_that_is_part_of_android_on_this_phone_stays_on(run, capsys, about):
    phone = FakePhone([MAPS], geo=(MAPS, "other.maps"), about=about)
    assert run(phone, "off", MAPS) == 1
    assert "part of Android itself" in capsys.readouterr().out
    assert phone.off == set()


def test_the_app_asks_first_what_only_the_owner_can_know(run, capsys):
    phone = FakePhone([GBOARD], keyboards=(GBOARD, "every.mode"))
    assert run(phone, "off", GBOARD) == 1
    assert "--done" in capsys.readouterr().out


@pytest.mark.parametrize("fault", [{"breaks": MAPS}, {"loses": True}])
def test_a_phone_that_suffers_gets_the_app_back(run, fault):
    phone = FakePhone([MAPS], geo=(MAPS, "other.maps"), **fault)
    assert run(phone, "off", MAPS) == 1
    assert (phone.on, phone.off) == ({MAPS}, set())


def test_a_lost_restart_command_is_sent_again(run, monkeypatch):
    clock = iter(range(0, 10**6, 30))
    monkeypatch.setattr(phone_off.time, "monotonic", lambda: next(clock))
    phone = FakePhone([MAPS], geo=(MAPS, "other.maps"), deaf=1)
    assert run(phone, "off", MAPS) == 0
    assert phone.log.count("svc power reboot") == 2


def test_a_check_without_an_answer_changes_nothing(run):
    phone = FakePhone([MAPS], geo=(MAPS, "other.maps"), silent=("get-role-holders",))
    assert run(phone, "off", MAPS) == 2
    assert not [line for line in phone.log if line.startswith("pm disable")]


def test_a_phone_that_goes_silent_gets_the_app_back(run):
    phone = FakePhone([MAPS], geo=(MAPS, "other.maps"), silent=("svc", "pm list packages -d"))
    assert run(phone, "off", MAPS) == 1
    assert phone.on == {MAPS}


@pytest.mark.parametrize(("printed", "answer"), [("42\r\nphone_off-end\n", "42"), ("phone_off-end", "")])
def test_an_answer_ends_with_the_marker(monkeypatch, printed, answer):
    done = phone_adb.subprocess.CompletedProcess([], 0, printed, "")
    monkeypatch.setattr(phone_adb.subprocess, "run", lambda *_, **__: done)
    assert phone_adb.Phone(None).sh("x") == answer


def test_a_command_that_adb_lost_is_no_empty_answer(monkeypatch):
    lost, asked = phone_adb.subprocess.CompletedProcess([], 1, "", "error: closed"), []
    monkeypatch.setattr(phone_adb.subprocess, "run", lambda *_, **__: asked.append(1) or lost)
    monkeypatch.setattr(phone_adb.time, "sleep", lambda _: None)
    with pytest.raises(phone_adb.NoAnswerError):
        phone_adb.Phone("s").sh("x")
    assert (len(asked), phone_adb.Phone("s").now("x")) == (4, "")


def test_on_brings_an_app_back(run):
    phone = FakePhone([])
    phone.off = {MAPS}
    assert run(phone, "on", MAPS) == 0
    assert phone.on == {MAPS}


def test_the_list_holds_the_24_apps_once_each():
    names = [app["package"] for app in json.loads(phone_off.LIST.read_text())["apps"]]
    assert len(names) == len(set(names)) == 24


def test_google_phone_can_not_be_turned_off():
    """Android moves every emergency call to its call screen, whatever the default phone app is."""
    names = {app["package"] for app in json.loads(phone_off.LIST.read_text())["apps"]}
    assert "com.google.android.dialer" not in names


def test_google_messages_can_not_be_turned_off():
    """It sends the RCS chats of kuhy's own phone app, which is linked to it."""
    names = {app["package"] for app in json.loads(phone_off.LIST.read_text())["apps"]}
    assert "com.google.android.apps.messaging" not in names
