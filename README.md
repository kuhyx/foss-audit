# `foss-audit` sorts each program on this PC by its license

The tool scans each program that you have installed on this PC.
It puts each one in one of three groups.
The three groups hold FOSS, part FOSS, and not free items.
The not free group holds each item with no license grant.
That group holds firmware blobs too.
The tool flags the code that kuhy wrote in a group of its own.
It also flags the files in `~/.local/bin` that no source tracks.

The tool reads these sources:

- It reads `pacman` and the AUR.
- It reads `pip`, `pipx`, and the `uv` tools.
- It reads `conda`, `npm`, and `cargo`.
- It reads `flatpak` and the AppImage files.
- It reads the `/opt` and `~/.local/bin` folders.
- It reads Steam, Wine, and Waydroid.

Each item that is not free gets three more facts:

- The tool names a FOSS app that can take its place, picked by hand.
- It gives a score for how well that app fits.
- It shows the work that we would need to build one on our own.

## These commands start the tool

```bash
# this starts the scan API on 127.0.0.1:5191 and the UI on 127.0.0.1:5190
# then it starts the browser
# if the user service is up, it just shows that one in the browser
./run.sh
# this adds the "FOSS audit" app to the dmenu and rofi lists
./run.sh --install-launcher
# this keeps the tool up all the time through a systemd user service
# the service file has the name foss-audit.service
# the launcher shows that service
scripts/deploy.sh
```

Each part of the tool takes a port on `localhost` and no other host.
The tool runs a live scan each time.
With a warm cache for each source, the scan takes about 15 seconds.
That time needs a PC with no load.
The scan takes more than a minute on a PC with a high load.
A cold cache makes it take that long too.
The scan reads about 17000 packages from more than 30 sources.
The `Rescan` button runs the scan once more.

## The tool sorts each item in two steps

- The license data in each package makes the first call.
- For each case with doubt, we make the call by hand in `data/curated/`.
- That folder holds small JSON files.
- The tool joins these files in the sort of their file names.

## The quick wins view finds fast cuts

- This view lists each item that is not free.
- It shows such an item when you have its FOSS twin installed.
- Each row holds a command that drops that item.
- You can copy that command with one click.
- The UI runs no command from this view.
- In the table, you can tick rows and run their commands with 🗑 ▶ ✓.

## The phone app sorts the apps on your phone

The `app` folder holds the same tool for Android.
It reads the apps on the phone and no item on this PC.
You first see the list of apps.
Each row shows if the app is FOSS, part FOSS, or not free.
Each row names the free apps that can take its place.
One bar shows how well a free app fits.
The next bar shows how hard our own would be.
A tap on a row shows the proof.
It also shows a link to each free app.
A long press lets you tick rows.
You can then copy one prompt for Claude.
You can also drop those apps.
Android asks you before it drops an app.
The app reads its facts from `app/assets/data` and needs no net.

## Three more docs hold the rest

- `DOCS-api-contract.md` lays out the API.
- `DOCS-sources.md` holds the notes for each source.
- `CLAUDE.md` lists the commands for work on the code.

## The tool bans some packages

The `banned` key in `data/curated/30-banned.json` and `31-banned.json` holds the one ban list.
The list holds rules for names and the names that skip the ban.
For a blocked install, it names a path that needs no `torch`.
The shims for `pip`, `uv`, `pipx`, `poetry`, and `pacman` read that list.
The Claude `Bash` hook, the `pacman` hook, and the scan read it too.

The `python -m foss_audit.banned --help` command shows five modes.
The five modes have the names `check`, `approve`, `ban`, `install`, and `print-pacman-hook`.
The `approve` mode needs a typed name and a real terminal.
It lets one package in for one hour.

The `python -m foss_audit.scan --strict` command prints the same JSON data.
It gives exit code 2 while the `banned_present` list holds an item.

The ban checks the sync steps of each repo too.
It checks the `uv sync`, `uv run`, and `uv add` steps.
It checks `poetry install` and `poetry add`.
It checks `pip install .` and `pip install -e .` as well.
For these, it checks each package that the `pyproject.toml` file names.
It counts each optional set and each group in that file.
It also checks the pins in `uv.lock` and `poetry.lock`.
So a repo that needs `torch` must name the CPU `index`.
With `uv`, the repo puts it in `[tool.uv.index]`.
With `pip`, you pass it on the command line.

The ban does nothing until the `install` mode has run.
The `pacman` hook also needs a copy in `/etc`.

## The tool caps the item count

The file `data/cap.json` sets the cap at 6100 items.
The cap counts the same items that the scan shows.
So it counts caches and the packages that tools need.
The tool puts shims on `pip`, `uv`, `pipx`, `poetry` and `pacman`.
It puts shims on `yay`, `paru`, `npm`, `npx`, `pnpm`, `yarn`, `bun` and `cargo`.
Each shim finds the names that a call would get.
A dry run gets no names, so the shim lets it run.
The shim skips each name that the scan has seen.
So the shim lets you add a package you have at the cap.
The scan has seen each name in a lock file in `~/src` too.
For `uv sync`, `uv run` and `npm ci`, the shim reads the whole repo.
For `pacman`, the shim asks `pacman` for each name the call would add.
For a new `pip`, `npm` or `cargo` name, it asks the real tool too.
So the count takes in each package that the name pulls in.
The shim gives the tool each name as you typed it, with its version.
So `fastapi[standard]` counts the parts that `[standard]` adds too.
And `ripgrep@14` counts that version, not the last one out.
The shim gives the tool flags such as `--python` and `--features` too.
If the tool fails on the net, the shim asks its cache.
If that fails too, the shim stops the call and says why.
Such a call could not get the package from the net at all.
The shim lets a call run while its new names fit in the cap.
The shims keep the last count while the things in it stay the same.
A new or gone package, cache entry or lock file makes them scan again.
A count that is two hours old makes them scan again too.
A call for lock file pins that the count holds needs no scan.
Each call that gets through adds its new names to that count.
Each full scan, from the UI too, saves its count for the shims.
If the count fails, the shim runs nothing.

The `python -m foss_audit.cap` command prints the count and the cap.
Past the cap, it gives exit code 1.
The `install` mode writes a `systemd` user job that runs it each hour.
This job keeps the count fresh for the shims and the hook.
Caches grow with no install, so this job finds what the shims miss.
The scan for the count reads one source at a time.
So it needs a tenth of the RAM it used to need.
A plain `sudo pacman -S` skips the shims, so a `pacman` hook checks it.
The `print-pacman-hook --cap` mode prints the text of that hook.
The hook runs as you, and it checks each new package in the call.
The hook lets each `pacman -Syu` run past the cap.
It adds the new packages of that run to the count.
The cap stops a name you type with it, as in `pacman -Syu foo`.
If the check breaks in a `pacman -Syu` run, the hook lets it run.
In a plain `pacman -S`, the hook stops the call if its check breaks.
No part of the tool sends desktop notes.
When it stops a call, the tool prints the cause in that shell.
The scan also walks the `~/vendor` folder.
