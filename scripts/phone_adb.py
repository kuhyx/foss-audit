"""adb commands for scripts/phone_off.py, and which apps Focuser hides."""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

FOCUSER = "com.kuhy.focus_owner"
END = "phone_off-end"
STATUS_BAR = "com.android.systemui/.SystemUIService"
LOCK_SCREEN_SECONDS = 40


def until(what: Callable[[], bool], seconds: float, pause: float = 3) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(pause)
    return False


class NoAnswerError(Exception):
    """A command that did not reach the phone or did not finish there."""


class Phone:
    """One device, reached with adb."""

    code = ""  # what unlocks it, when the owner typed it in
    sims = ""  # how its SIM cards looked while it was unlocked
    fine = False  # the last look found nothing broken, and no app was switched since

    def __init__(self, serial: str | None) -> None:
        self.adb = ["adb", *(["-s", serial] if serial else [])]

    def sh(self, command: str, tries: int = 4) -> str:
        """What a command prints. adb loses one now and then; that must not look like an empty answer."""
        for _ in range(tries):
            try:
                done = subprocess.run(
                    [*self.adb, "shell", f"{command}; echo {END}"],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                continue
            answer = done.stdout.replace("\r", "").strip()
            if answer.endswith(END):
                return answer.removesuffix(END).strip()
            time.sleep(2)
        raise NoAnswerError(command)

    def now(self, command: str) -> str:
        """The same for a phone that may be restarting: "" when there is no answer."""
        try:
            return self.sh(command, tries=1)
        except NoAnswerError:
            return ""

    def secret(self, command: str) -> str:
        """Run a command that holds the code: over stdin, so no process list on the PC shows it."""
        call = [*self.adb, "shell"]
        return subprocess.run(
            call, input=f"{command}\n", capture_output=True, text=True, timeout=60, check=False
        ).stdout

    def right_code(self, code: str) -> bool:
        return "verified successfully" in self.secret(f"locksettings verify --old {shlex.quote(code)}")

    def locked(self) -> bool:
        return "=true" in self.sh("dumpsys activity activities | grep mKeyguardShowing=")

    def unlock(self) -> bool:
        """Type the code, once: wrong tries lock the phone for longer and longer. A SIM card that waits for
        its PIN shows its own screen first, and three wrong codes there block the card, so it must look as
        it did when the phone was unlocked.
        """
        if not self.code or not self.sims or re.search("PIN|PUK", self.sims):
            return False
        if not until(lambda: self.now("getprop gsm.sim.state") == self.sims, 60, 1):
            return False
        until(self.wants_code, LOCK_SCREEN_SECONDS, 1)
        time.sleep(1)  # it slides in
        self.secret(f"input text {shlex.quote(self.code.replace(' ', '%s'))}; input keyevent ENTER")
        return until(lambda: self.now("getprop sys.user.0.ce_available") == "true", 20, 1)

    def wants_code(self) -> bool:
        """Call up the field for the code. The lock screen can come later than sys.boot_completed."""
        self.now("input keyevent KEYCODE_WAKEUP; wm dismiss-keyguard")
        return "=true" in self.now(f"dumpsys activity service {STATUS_BAR} | grep mBouncerShowing=")

    def packages(self, flag: str = "") -> set[str]:
        return {
            line[8:]
            for line in self.sh(f"pm list packages {flag}").splitlines()
            if line.startswith("package:")
        }

    def answering(self, intent: str) -> set[str]:
        """The visible, enabled apps that can do a job. A hidden app is not among them."""
        found = self.sh(f"cmd package query-activities --brief {intent}").splitlines()
        return {line.strip().split("/")[0] for line in found if "/" in line and " " not in line.strip()}

    def keyboards(self) -> set[str]:
        """Keyboards that are turned on; the voice input of Google's speech app is no keyboard."""
        return {
            line.split("/")[0]
            for line in self.sh("ime list -s").splitlines()
            if "/" in line and "Voice" not in line
        }

    def policy(self) -> dict[str, list[str]] | None:
        """The rules inside the installed Focuser, None without Focuser."""
        apk = self.sh(f"pm path {FOCUSER}").removeprefix("package:").splitlines()
        if not apk:
            return None
        rules: dict[str, list[str]] = json.loads(
            self.sh(f"unzip -p {apk[0]} assets/flutter_assets/assets/policy.json")
        )
        return rules


def always_visible(package: str, rules: dict[str, list[str]] | None, system: set[str]) -> bool:
    """Whether Focuser leaves an app alone by day, at night and in a lockdown (its FocusPolicy.isAllowed)."""
    if rules is None or (package in system and package not in rules["blockable_system_packages"]):
        return True

    def named(names: str, prefixes: str = "") -> bool:
        starts = tuple(f"{p}." for p in rules.get(prefixes, []))
        return package in rules.get(names, []) or f"{package}.".startswith(starts)

    if named("", "never_disable_prefixes"):
        return True
    return (
        named("allowed_packages", "allowed_prefixes")
        and named("night_allowed_packages", "night_allowed_prefixes")
        and named("lockdown_allowed_packages")
        and not named("night_blocked_packages")
        and not named("always_blocked_packages")
    )
