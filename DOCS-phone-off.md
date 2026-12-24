# `phone_off.py` turns off Google apps on a phone with no root

kuhy has a Pixel phone with Android 17 and no root.
He wants 26 of the Google apps on it gone.
An old script once broke his phone, and he had to wipe it.
So this tool takes one app at a time.
It checks the phone each time.

```sh
scripts/phone_off.py
scripts/phone_off.py off PACKAGE
scripts/phone_off.py off PACKAGE --done
scripts/phone_off.py on PACKAGE
```

- The first line lists the 26 apps and puts the safe ones first.
- `off` checks the phone, turns off the app and checks the phone again.
- `--done` tells the tool that you did what it asked for.
- `on` turns the app on again.

## With no root, you can just turn an app off

- Android 17 lets just root wipe an app that came with the phone.
- So `pm uninstall --user 0` fails, and so do `pm hide` and `pm disable`.
- `pm disable-user` works, and it does the same as the switch in the settings.
- The app does not run, and the phone does not show it.
- The phone keeps the files of the app, so you win no space.
- The phone keeps its data too, so `on` brings all of it back.

## The tool takes these steps for each app

1. It turns down each app that `data/phone_off.json` does not list.
   So it can not turn off a part that Android needs.
2. It leaves the app on when one line of this list fits:
   - The app still takes your calls or your texts, or it is your assistant.
   - You still use it as your keyboard.
   - No other app can do its job.
   - The phone runs it as a part of Android.
   - The lock screen can not show the other keyboard.
   - Focuser hides the other app at times.
3. It asks you what it can not know, like "Did a call work?".
4. It turns off the app and waits 20 seconds.
5. It starts the phone again, and you type your code.
6. It checks the home screen, calls, texts, the `SOS` screen and the keyboard.
7. A failed check makes the tool turn the app on again.

## Focuser can hide the app you need

- Focuser keeps three lists: one for day, one for night and one for lockdown.
- Focuser starts a lockdown when kuhy sleeps too long on a work day.
- All three lists hold the Fossify apps for calls and texts.
- They hold HeliBoard and kuhy's own clock too, since 2026-12-24.
- An old Focuser on the phone still hides HeliBoard, so you have no keyboard.
- So you put the new Focuser on the phone first.
  `~/src/phone-focus-mode/scripts/deploy_owner.sh` does this.
- The lockdown list does not hold kuhy's own phone app.
- So the tool wants an app that all three lists hold.
- It wants this for calls, texts, names, the clock and the keyboard.
- It reads the lists from the phone.

## Tests on an emulator gave these facts

kuhy's phone took no part in the tests on 2026-12-24.

- `adb reboot` right after the switch lost the state 4 times out of 4.
- A wait of 20 seconds kept it 9 times out of 9.
- The emulator has 14 of the 26 apps.
  The tool turned off all 14, and the phone still did its job.
- The emulator does not have the other 12, so no test shows what they do.
- Then the Fossify apps still made calls, took calls and got texts.
- The `SOS` screen could still make a call.
- A restart locks the phone, and HeliBoard still let us type the password.
- `pm enable` can turn an app on when the phone has its lock on.
- The Fossify clock still made a loud sound with the Google clock off.
- `on` brought back all 14 apps, and Google's apps took calls and texts again.
- The `uad_lists.json` list of the `UAD-ng` tool gives no app here its worst mark.
  It does not know `Now Playing`.
- `pm enable` brought back the phone with its top bar and settings off.
- One app takes 2 minutes with its restart.
- `adb` can lose a command when a program on the PC stops its server.
  So the tool sends it again when it gets no end mark.
- The Google calendar app gets your dates for the other apps.
  With it off, Etar shows no new dates from Google.
- `com.google.android.gms` gets the name and phone code of each friend.
  You keep that one.
- `K-9 Mail` just takes a mail link when you add your mail to it.
- `adb` can not take the assistant job from Google.
  You set it to "None" in the settings, on the page for default apps.

## You can get the phone back

- You can use `adb` when the top bar or the home screen fails.
- `adb shell pm enable PACKAGE` turns the app on again.
- With no PC, you find the app in the settings and turn it on.
- `adb shell pm list packages -d` lists each app that is off.
