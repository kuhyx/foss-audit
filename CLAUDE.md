## Commands

- run: `./run.sh` (API on 127.0.0.1:5191 + UI on 127.0.0.1:5190; `--build`, `--port`, `--api-port`, `--scan-file`, `--no-open`, `--install-launcher`)
- backend only: `python3 -m foss_audit.server --port 5191` (`--scan-file PATH` serves a saved scan, no live scan)
- build: `pnpm run build`
- deploy: `scripts/deploy.sh`
- lint: n/a: dropped (kuhy, 2026-11-27)
- test: `pnpm run test`
- nightly: `scripts/nightly.sh`
- test-changed: `scripts/test_changed.sh`
- coverage: `pnpm run coverage --coverage.reporter=lcov --coverage.reporter=text-summary`
- coverage-gaps: `coverage-gaps coverage/lcov.info`
- dependency freshness: `scripts/check_dependency_freshness.sh package.json`
- backend setup: `python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'`
- backend test: `.venv/bin/python -m pytest -q`
- backend lint: `.venv/bin/ruff check foss_audit tests && .venv/bin/mypy`
- one-shot scan: `.venv/bin/python -m foss_audit.scan --summary`
- load time: `scripts/e2e/load_time.py warm 'http://127.0.0.1:5190/?view=table'` (median of 5 fresh-browser loads, API on a saved scan) or `cold <ui-url> <shot-dir> 2 8`
- e2e: `scripts/e2e_selection.sh` (runs on the committed `fixtures/e2e_scan.json`, so it ignores what is installed; an explicit scan path works too; multi-select + full flow + no-visible-words guard `scripts/e2e/text_free.py`, headless Chromium, ~17 s; run `pnpm run build` first)
- switch off a Google app on the unrooted phone: `scripts/phone_off.py [off|on PACKAGE] [--done]` (one at a time, restarts the phone, undoes itself; `DOCS-phone-off.md`)
- switch off all 24 in one go: `scripts/phone_off_all.py` (kuhy runs it: needs a terminal, his unlock code and his y/n answers; a rehearsal on an emulator takes `--serial`; `phone_off_all.done` in `~/.local/state/foss-audit` marks a finished run)
- phone app test: `cd app && flutter analyze && flutter test --coverage` (kuhy asked for 100% here: no `DA:<line>,0` in `app/coverage/lcov.info`)
- phone app release: `~/src/app-store/scripts/store.sh release app --detach` (after the push; signs, builds, puts it on the AppStore shelf)
- phone app build time: 33 s on a busy PC (60 s is the board's limit), with R8 and `lintVital` on: the Dart code compiles beside them (`app/android/flutter_worker.gradle`), build cache on; `~/.gradle/gradle.properties` wins over the project's, so JVM and daemon flags there do nothing
- phone app licence index: `scripts/build_fdroid_index.py` (rewrites `app/assets/data/fdroid/NN.json`, 64 files, from F-Droid's and IzzyOnDroid's indexes)
- phone app, licences of kuhy's own apps: `scripts/build_own_apps.py` (rewrites `app/assets/data/own.json` from the LICENSE files in `~/src`; run it after a new app or a licence change; exit 1 names an app repo without a licence)

## Layout

- `foss_audit/`: stdlib-only Python scanner and HTTP API (`DOCS-api-contract.md`)
- `fixtures/e2e_scan.json`: small deterministic scan for the e2e (real rows + a 3-item npm @scope group + one unranked row)
- `data/curated/`: hand-verified verdicts and FOSS alternatives (fnmatch globs; `null` means no alternative), split into
  files of at most 15000 bytes (`10-verdicts-NN`, `20-alternatives-NN`, `3N-banned`, `40-ranking`). `foss_audit/curated_files.py`
  merges every `*.json` in filename order, so glob order (first match wins) runs across files; a full file gets a new
  `-NN` part rather than growing past the cap
- `packaging/7zip-norar/`: Arch's 7zip without the non-free unRAR files; `makepkg -si` in a copy of the folder. On a new
  7zip release bump `pkgver` and `b2sums`; its `check()` fails if RAR code is back in
- `src/`: Astro UI, custom elements (`DOCS-ui-contract.md`); `run.sh` starts both halves
- `app/`: Flutter app `com.kuhy.foss_audit`, the same audit for the apps on the phone, offline. `lib/audit/` is pure logic
  (`knowledge.dart` gives the verdict: own, then `verdicts.json`, then the F-Droid index, then "no licence found"),
  `lib/phone.dart` + `MainActivity.kt` are the Android channel, `lib/ui/` the screens (no visible words, as on the desktop).
  `assets/data/alternatives-NN.json`: first glob wins, in file order (a full file gets a new `-NN` part); `[name, package id]` links to the store page, a third field is another link.
  Apps that Focuser hides are listed too: `pm list packages -3 -u` shows them, without `-u` they are missing
