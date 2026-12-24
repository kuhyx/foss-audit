#!/usr/bin/env python3
"""Switch off all the Google apps of data/phone_off.json in one go: every question first, then hands off.

    scripts/phone_off_all.py            questions, backup, new Focuser, then phone_off.py for each app
    scripts/phone_off_all.py --watch    remind, wait for the phone on a USB lead, open the above in a terminal

Safe to run again: apps that are off are skipped, and a fresh backup is not made twice.
"""

from __future__ import annotations

import argparse
import fcntl
import getpass
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts import phone_off  # noqa: E402
from scripts.phone_adb import NoAnswerError, Phone, always_visible, until  # noqa: E402
from scripts.phone_off import say  # noqa: E402
from scripts.phone_proofs import CLOCK, GOOGLE, KEYS, PROOFS, free_assistant  # noqa: E402

SERIAL = "23181JEGR08034"
FOCUS = Path.home() / "src/phone-focus-mode"
LEASES = Path.home() / "src/testsAndMisc"
BACKUPS = Path.home() / "data/phone-backup"
STATE = Path.home() / ".local/state/foss-audit"  # phone_off_all.done there ends the reminders
DAY, UPDATE_SECONDS = 86400, 1500
BUSY, BUSY_TRIES = (3, 75), 18
QUEUED, QUEUE_TRIES = 75, 30  # other builds go first; the same command again keeps its place
YES = {"y", "yes", "t", "tak"}
# Reasons that this run removes by itself, or that he can not change.
NOT_HIS = re.compile("ASSISTANT|keyboard in use|every Focuser mode|part of Android")


def ask_code(phone: Phone) -> None:
    """The unlock code, tried on the phone at once. A pattern can not be typed, no lock needs none."""
    kind = re.search(r"CredentialType: (\w+)", phone.sh("dumpsys lock_settings"))  # the first one is his
    if kind and kind[1] in {"NONE", "PATTERN"}:
        return
    phone.sims = phone.sh("getprop gsm.sim.state")
    for _ in range(3):
        code = getpass.getpass("The phone's unlock code (only kept in memory; Enter = you unlock 26 times): ")
        if not code:
            return
        if phone.right_code(code):
            phone.code = code
            return
        say("That is not the code.")


def his_part(phone: Phone, apps: list[dict[str, str]]) -> None:
    """What only he can change on the phone: all of it now, not app by app in the next hour."""
    left = [
        f"  {app['name']}: {why}"
        for app in apps
        for why in phone_off.blockers(phone, app)
        if not NOT_HIS.search(why)
    ]
    if left:
        say("\n".join(["These stay on unless you change this on the phone now:", *left]))
        input("Press Enter when it is done, or to leave them on. ")


def questions(phone: Phone, apps: list[dict[str, str]]) -> set[str]:
    """All that only kuhy knows, in one go. Returns the packages he agreed to."""
    ask_code(phone)
    his_part(phone, apps)
    return {
        app["package"]
        for app in apps
        if app.get("ask")
        and app["package"] not in PROOFS
        and input(f"{app['name']}: {app['ask']} Is this true? [y/N] ").strip().lower() in YES
    }


def back_up(serial: str) -> bool:
    tool = FOCUS / "phone_backup.sh"
    fresh = [d for d in BACKUPS.glob(f"{serial}-*/") if time.time() - d.stat().st_mtime < DAY]
    if any(subprocess.run([tool, "--verify", d], check=False).returncode == 0 for d in fresh):
        return True
    return subprocess.run([tool], env={**os.environ, "ADB_SERIAL": serial}, check=False).returncode == 0


def focuser_ready(phone: Phone) -> bool:
    """The Focuser on the phone never hides HeliBoard and kuhy's clock."""
    rules = phone.policy()
    return all(always_visible(package, rules, set()) for package in (KEYS, CLOCK))


def update_focuser(phone: Phone) -> bool:
    if focuser_ready(phone):
        return True
    say("The new Focuser goes to the app store; the phone installs it by itself (up to 25 minutes).")
    for _ in range(QUEUE_TRIES):
        code = subprocess.run([FOCUS / "scripts/deploy_owner.sh"], check=False).returncode
        if code != QUEUED:
            break
    if code:
        return False

    def ready() -> bool:
        try:
            return focuser_ready(phone)
        except NoAnswerError, ValueError:  # it is being replaced right now
            return False

    return until(ready, UPDATE_SECONDS)


def lease(serial: str, action: str) -> bool:
    """Keep Claude sessions off the phone while it restarts. Lasts 5 minutes, so each app takes it again."""
    call = [sys.executable, "-m", "python_pkg.phone_lease", action, serial, "--whole-phone"]
    call += ["--wait", "100", "--note", "phone_off_all.py"] if action == "acquire" else []
    env = {**os.environ, "PHONE_LEASE_OWNER": f"phone_off_all:{os.getpid()}"}
    for _ in range(BUSY_TRIES if LEASES.is_dir() else 0):
        if subprocess.run(call, cwd=LEASES, env=env, capture_output=True, check=False).returncode not in BUSY:
            return True
    return not LEASES.is_dir()


def one(phone: Phone, app: dict[str, str], agreed: set[str]) -> str:
    """Switch one app off. Returns why the whole run must stop, "" when it may go on."""
    package = app["package"]
    phone.now("input keyevent KEYCODE_WAKEUP; wm dismiss-keyguard")
    if package == GOOGLE and package in agreed:
        free_assistant(phone)
    proof = PROOFS.get(package)
    code = phone_off.try_off(phone, app, proof(phone) if proof else package in agreed)
    off = package in phone.packages("-d")
    if off and code == 0:
        if app.get("note"):
            say(f"  {app['note']}")
        return ""
    if off:
        return f"{app['name']} could not be switched on again"
    return "" if phone.fine else ", ".join(phone_off.ill(phone))


def work(phone: Phone, serial: str, apps: list[dict[str, str]], agreed: set[str]) -> int:
    real = serial == SERIAL  # an emulator has no Focuser and nothing to back up
    if real and not (back_up(serial) and update_focuser(phone)):
        say("Stopped before any app was touched: the backup or the Focuser update failed.")
        return 1
    if phone.locked() and not phone.unlock():
        say("Unlock the phone now.")
        until(lambda: not phone.locked(), 600)
    for app in apps:
        if app["package"] not in phone.packages("-e"):
            continue
        if not lease(serial, "acquire"):
            say("Stopped: a Claude session still uses the phone. Run this again later.")
            return 1
        if bad := one(phone, app, agreed):
            say(f"Stopped, the phone is not well: {bad}")
            return 1
    phone_off.show(phone, apps)
    on = phone.packages("-e")
    if left := [app["name"] for app in apps if app["package"] in on]:
        say(f"Still on, the reason is above: {', '.join(left)}")
    if real:
        (STATE / "phone_off_all.done").touch()
    return 0


def run(phone: Phone, serial: str, apps: list[dict[str, str]]) -> int:
    on, stay = phone.packages("-e"), phone.sh("settings get global stay_on_while_plugged_in")
    agreed = questions(phone, [app for app in apps if app["package"] in on])
    say("That was all. The rest runs by itself, about 1 minute for each app.")
    for end in (signal.SIGHUP, signal.SIGTERM):  # a closed window still gets to the "finally"
        signal.signal(end, lambda *_: sys.exit(1))
    phone.sh("svc power stayon true")  # a dark screen locks itself, and then no tap works
    try:
        return work(phone, serial, apps, agreed)
    finally:
        phone.now(f"settings put global stay_on_while_plugged_in {stay if stay.isdigit() else 0}")
        lease(serial, "release")


def watch() -> int:
    """Remind, and open the tool in a terminal once the phone hangs on a USB lead."""
    text = "Plug the phone into the PC with its USB lead. A window then opens and does the rest."
    note = ["notify-send", "-u", "critical", "26 Google apps off", text]
    while subprocess.run(note, check=False).returncode:  # right after the PC starts there is no desktop yet
        time.sleep(10)
    plugged = re.compile(rf"^{SERIAL}\s+device .*usb:", re.MULTILINE)
    look = ["adb", "devices", "-l"]
    while not plugged.search(subprocess.run(look, capture_output=True, text=True, check=False).stdout):
        time.sleep(10)
    keep = f"'{Path(__file__).resolve()}'; echo; read -p 'Enter closes this window. '"
    return subprocess.run(["terminator", "-u", "-x", "bash", "-c", keep], check=False).returncode


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--serial", default=SERIAL)
    args = parser.parse_args(argv)
    if args.watch:
        return watch()
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "phone_off_all.lock").open("w") as mine:
        try:
            fcntl.flock(mine, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            say("It already runs in another window.")
            return 2
        phone, apps = Phone(args.serial), json.loads(phone_off.LIST.read_text())["apps"]
        if phone.now("getprop sys.boot_completed") != "1":
            say("The phone does not answer. Plug it in and allow USB debugging.")
            return 2
        try:
            return run(phone, args.serial, apps)
        except NoAnswerError as lost:
            say(f"Stopped: the phone does not answer at: {lost}. Run this again, it goes on where it was.")
            return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
