#!/usr/bin/env python3
"""Switch off one Google app on an unrooted Android phone, prove the phone is fine, undo it if not.

    scripts/phone_off.py                    list the apps, least risky first
    scripts/phone_off.py off PACKAGE        checks, switch off, reboot, checks; a failure switches it on again
    scripts/phone_off.py on PACKAGE         switch it on again (its data was kept)

Android 17 lets only root delete a system app, so this uses `pm disable-user`, the same state as the
"Disable" button in Settings. Only the apps in data/phone_off.json can be switched off, so a part of
Android itself (Settings, SystemUI, Google Play services) never can. DOCS-phone-off.md has the measurements.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import TextIO

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.phone_adb import NoAnswerError, Phone, always_visible  # noqa: E402

LIST = ROOT / "data/phone_off.json"
ROLES = ("DIALER", "SMS", "ASSISTANT", "BROWSER", "HOME", "CALL_SCREENING", "CALL_REDIRECTION")
SAVE_SECONDS = 20  # Android saves the switched-off state late: a reboot straight away lost it 4 times of 4
BOOT_SECONDS = 420
OWNER_SECONDS = 7200  # a phone that started fine is not broken because nobody has typed the code yet
ASK_AGAIN = 60.0
# What com.android.phone and SystemUI have and none of the 14 apps rehearsed on the emulator has.
CORE = re.compile(r"flags=\[[^\]]* PERSISTENT |SharedUserSetting\{\S+ android\.")
VITAL = {
    "home screen": "-a android.intent.action.MAIN -c android.intent.category.HOME",
    "phone app": "-a android.intent.action.DIAL -d tel:1",
    "SMS app": "-a android.intent.action.SENDTO -d smsto:1",
    "emergency screen": "-a com.android.systemui.action.LAUNCH_EMERGENCY",
    "settings": "-a android.settings.SETTINGS",
}


def say(text: str, to: TextIO | None = None) -> None:
    """At once, also into a pipe: "Unlock it now" is no use after the end."""
    out = to or sys.stdout
    out.write(f"{text}\n")
    out.flush()


def blockers(phone: Phone, app: dict[str, str]) -> list[str]:
    """Why this app must stay on for now."""
    package, why = app["package"], []
    for role in ROLES:
        if package in phone.sh(f"cmd role get-role-holders android.app.role.{role}").split():
            why.append(
                f"it is still the default app for {role}: pick another one in Settings > Apps > Default apps"
            )
    if CORE.search(phone.sh(f"dumpsys package {package}")):
        why.append("on this phone it is a part of Android itself")
    if package in phone.sh("settings get secure default_input_method"):
        why.append("it is still the keyboard in use")
    if package in phone.sh("settings get secure enabled_accessibility_services"):
        why.append("its accessibility service is on: turn it off in Settings > Accessibility")
    if package == "com.google.android.deskclock" and package in phone.sh(
        "dumpsys alarm | grep -A3 'Next alarm clock'"
    ):
        why.append("the next alarm belongs to it: delete its alarms first")
    others = (
        phone.keyboards()
        if "inputmethod" in package
        else phone.answering(app["job"])
        if app.get("job")
        else None
    )
    if others is not None:
        others -= {package}
        if "inputmethod" in package:  # else no keys for the password after a restart
            others = {o for o in others if "DIRECT_BOOT_AWARE" in phone.sh(f"dumpsys package {o}")}
        if app.get("always"):
            rules, system = phone.policy(), phone.packages("-s")
            others = {other for other in others if always_visible(other, rules, system)}
        if not others:
            why.append("no other app does its job" + (" in every Focuser mode" if app.get("always") else ""))
    return why


def ill(phone: Phone) -> list[str]:
    """What is broken on a started, unlocked phone. The two looks catch a part that keeps crashing."""
    looks = []
    for pause in (15, 0):
        looks.append(phone.sh("pidof system_server; pidof com.android.systemui").splitlines())
        time.sleep(pause)
    bad = [] if len(looks[0]) == 2 and looks[0] == looks[1] else ["Android or its status bar keeps crashing"]
    bad += [f"no {name}" for name, intent in VITAL.items() if not phone.answering(intent)]
    if phone.sh("settings get secure default_input_method").split("/")[0] not in phone.keyboards():
        bad.append("no keyboard")
    phone.fine = not bad
    return bad


def restart(phone: Phone) -> bool:
    """Whether the phone started again and was unlocked in time. It gets OWNER_SECONDS for that while Android
    and its lock screen run, but not when they keep crashing.
    """
    old, asked, told = phone.sh("cat /proc/sys/kernel/random/boot_id"), -ASK_AGAIN, False
    begin, limit, seen = time.monotonic(), BOOT_SECONDS, set()
    while (waited := time.monotonic() - begin) < limit:
        state = phone.now(
            "cat /proc/sys/kernel/random/boot_id; getprop sys.boot_completed; "
            "getprop sys.user.0.ce_available; pidof system_server com.android.systemui"
        )
        boot, done, unlocked, core = (*state.splitlines(), "", "", "", "")[:4]
        if boot == old and waited - asked >= ASK_AGAIN:
            phone.now("svc power reboot")
            asked = waited
        elif boot and boot != old and done == "1":
            if unlocked == "true":
                return True
            seen.add(core)
            limit = OWNER_SECONDS if len(core.split()) == 2 and len(seen) <= 3 else BOOT_SECONDS
            if not told and not phone.unlock():
                say("The phone is up. Unlock it now.")
            told = True
        time.sleep(1)
    return False


def switch_on(phone: Phone, package: str) -> bool:
    """Keeps trying: a phone in a crash loop answers only now and then."""
    phone.fine = False
    for _ in range(100):
        if "new state: enabled" in phone.now(f"pm enable {package}"):
            return True
        time.sleep(3)
    return False


def trouble(phone: Phone, package: str) -> list[str]:
    """Switch it off, restart, look: what went wrong."""
    phone.fine = False
    phone.sh(f"pm disable-user --user 0 {package}")
    begin = time.monotonic()
    if package not in phone.packages("-d"):
        return ["Android refused to switch it off"]
    if bad := ill(phone):
        return bad
    time.sleep(max(0, SAVE_SECONDS - (time.monotonic() - begin)))
    if not restart(phone):
        return ["the phone did not come back, or nobody unlocked it"]
    return ill(phone) or ([] if package in phone.packages("-d") else ["it was on again after the restart"])


def switch_off(phone: Phone, app: dict[str, str]) -> list[str]:
    """What went wrong, in which case the app is on again."""
    package = app["package"]
    try:
        bad = trouble(phone, package)
    except NoAnswerError as lost:
        bad = [f"the phone stopped answering at: {lost}"]
    if bad and not switch_on(phone, package):
        bad.append(
            f"it is STILL OFF: `adb shell pm enable {package}`, or Settings > Apps > {app['name']} > Enable"
        )
    return bad


def show(phone: Phone, apps: list[dict[str, str]]) -> None:
    there, off = phone.packages(), phone.packages("-d")
    for app in apps:
        state = "off" if app["package"] in off else "on" if app["package"] in there else "not there"
        say(f"{state:9}  {app['name']:22} {app['package']}")


def try_off(phone: Phone, app: dict[str, str], owner_agrees: bool) -> int:
    """The checks first, then the switch; the exit code."""
    if app["package"] not in phone.packages("-e"):
        say("It is already off, or not on this phone.")
        return 0
    try:
        why = blockers(phone, app)
        why += [] if phone.fine else [f"before this app: {bad}" for bad in ill(phone)]
    except NoAnswerError as lost:
        say(f"Nothing was changed: the phone stopped answering at: {lost}", sys.stderr)
        return 2
    if app.get("ask") and not owner_agrees:
        why.append(f"is this true? {app['ask']} Then add --done.")
    bad = [] if why else switch_off(phone, app)
    say(
        "\n".join([f"{app['name']} stays on:", *why, *bad])
        if why or bad
        else f"{app['name']} is off, the phone is fine."
    )
    return 1 if why or bad else 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("action", nargs="?", choices=("list", "off", "on"), default="list")
    parser.add_argument("package", nargs="?")
    parser.add_argument("--serial", help="the device, when adb sees more than one")
    parser.add_argument("--done", action="store_true", help="you did what the tool asked for")
    args = parser.parse_args(argv)
    phone, apps = Phone(args.serial), json.loads(LIST.read_text())["apps"]
    if phone.now("getprop sys.boot_completed") != "1":
        say("No phone answers, or more than one does (then pass --serial).", sys.stderr)
        return 2
    if args.action == "list":
        show(phone, apps)
        return 0
    app = next((app for app in apps if app["package"] == args.package), None)
    if app is None:
        say(f"Not in the list, so it stays as it is: {args.package}", sys.stderr)
        return 2
    if args.action == "on":
        return 0 if switch_on(phone, app["package"]) else 1
    return try_off(phone, app, args.done)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
