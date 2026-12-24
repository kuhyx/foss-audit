"""What adb can do or prove on the phone's screen, so that scripts/phone_off_all.py need not ask kuhy."""

from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING

from scripts.phone_adb import until
from scripts.phone_off import say

if TYPE_CHECKING:
    from collections.abc import Callable

    from scripts.phone_adb import Phone

KEYS, CLOCK, CALENDAR = "helium314.keyboard", "com.kuhy.clock", "com.kuhy.google_calendar_client"
PEOPLE = "org.fossify.contacts"
GOOGLE = "com.google.android.googlequicksearchbox"
TIMER = (
    f"am start -a android.intent.action.SET_TIMER -p {CLOCK} --ei android.intent.extra.alarm.LENGTH 5"
    " --ez android.intent.extra.alarm.SKIP_UI true"
)
ASSISTANT_PAGE = (
    "am start -a android.intent.action.MANAGE_DEFAULT_APP"
    " --es android.intent.extra.ROLE_NAME android.app.role.ASSISTANT"
)


def tap(phone: Phone, label: str) -> bool:
    """Tap the thing on the screen with this label."""
    phone.sh("uiautomator dump /data/local/tmp/ui.xml")
    seen = phone.sh("cat /data/local/tmp/ui.xml; rm /data/local/tmp/ui.xml")
    for node in re.findall(r"<node [^>]*>", seen):
        if re.search(rf'(?:text|content-desc)="(?:{label})"', node):
            x1, y1, x2, y2 = map(int, re.findall(r"\d+", node.split('bounds="')[1])[:4])
            phone.sh(f"input tap {(x1 + x2) // 2} {(y1 + y2) // 2}")
            return True
    return False


def clock_rings(phone: Phone) -> bool:
    """A five second timer of kuhy's clock makes a sound, on the alarm channel. It is stopped by a tap:
    a force-stop would cancel his alarms.
    """

    def sound() -> bool:
        return "USAGE_ALARM" in phone.sh("dumpsys audio | grep state:started")

    if CLOCK not in phone.packages("-e"):
        return False
    phone.sh(TIMER)
    if not until(sound, 30):
        return False
    phone.sh("cmd statusbar expand-notifications")
    time.sleep(2)
    if not (tap(phone, "Stop|STOP") and until(lambda: not sound(), 10)):
        say("The test timer rings on the phone: tap Stop.")
    phone.sh("cmd statusbar collapse")
    return True


def keyboard_shows(phone: Phone) -> bool:
    """HeliBoard becomes the keyboard and opens at a text field; if not, the old keyboard comes back."""
    old = phone.sh("settings get secure default_input_method")
    phone.sh(f"ime enable {KEYS}/.latin.LatinIME; ime set {KEYS}/.latin.LatinIME")
    phone.sh("am start -a android.settings.APP_SEARCH_SETTINGS")
    shown = until(lambda: "mInputShown=true" in phone.sh("dumpsys input_method"), 15)
    phone.sh("input keyevent HOME")
    if shown and KEYS in phone.sh("settings get secure default_input_method"):
        return True
    phone.sh(f"ime set {old}")
    return False


def contacts_readable(phone: Phone) -> bool:
    """Fossify Contacts may read and change the contacts; without that it shows an empty list."""
    if PEOPLE not in phone.packages("-e"):
        return False
    for right in ("READ_CONTACTS", "WRITE_CONTACTS"):
        phone.sh(f"pm grant {PEOPLE} android.permission.{right}")
    return "READ_CONTACTS: granted=true" in phone.sh(f"dumpsys package {PEOPLE}")


PROOFS: dict[str, Callable[[Phone], bool]] = {
    "com.google.android.deskclock": clock_rings,
    "com.google.android.inputmethod.latin": keyboard_shows,
    "com.google.android.contacts": contacts_readable,
    "com.google.android.calendar": lambda phone: CALENDAR in phone.packages("-e"),
}


def free_assistant(phone: Phone) -> None:
    """adb may not take this job from Google, a tap on the screen may."""

    def held() -> bool:
        return GOOGLE in phone.sh("cmd role get-role-holders android.app.role.ASSISTANT")

    if held():
        phone.sh(ASSISTANT_PAGE)
        time.sleep(3)
        if not (tap(phone, "None|Brak") and until(lambda: not held(), 10)):
            say('On the phone, tap "None" (Brak) as the digital assistant.')
            until(lambda: not held(), 300)
        phone.sh("input keyevent HOME")
