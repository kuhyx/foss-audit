# API contract: backend scanner ⇄ web UI

The Python backend (`foss_audit/server.py`) binds `127.0.0.1:5191`. The Vite
dev/preview server proxies `/api` to it, so the UI always fetches same-origin.

## `GET /api/scan[?refresh=1|full]`

- The server sends the last list at once and does not wait.
- It keeps that list in `~/.cache/foss-audit/scan.json`.
- It starts a new scan when it starts.
- `refresh=1` starts a new scan too.
- `refresh=full` also drops what the server knows of each package.
- A plain call starts one when the last scan is 5 minutes old.
- So the page soon shows what you took out in a shell.
- The server counts the 5 minutes from the end of that scan.
- It runs one scan at a time.
- A full scan takes `~30 s`.

- `200`: the last complete result (body below) plus `"scanning": bool`. Encoded once per result and gzipped when `Accept-Encoding` allows (items leave out `removeCommand` and `removeVia`, see `POST /api/remove`; 28 MB -> 5.5 MB, 2.3 MB -> 0.43 MB gzipped, ~2 ms per request); `index.html` starts this request before the bundle loads.
- `202` `{"scanning": true}`: no result yet (first run, no `scan.json`).

## `GET /api/scan/progress`

```jsonc
{
  "scanning": true,
  "generatedAt": "2026-10-11T14:02:11Z", // of the result /api/scan serves; null before the first
  "sourcesDone": 14, "sourcesTotal": 26, "itemsFound": 9120,
  "running": [{ "source": "npm-cache", "done": 3400, "total": 12000 }], // total may be null
  "error": null // message of a rescan that crashed, else null
}
```

The UI polls it every 250 ms while `scanning`, and refetches `/api/scan` when
`generatedAt` changes.

## `POST /api/remove`

Body `{"ids": ["pacman:bash", ...]}`; reply `200 {"<id>": {"removeCommand": string | null, "removeVia": string}, ...}`
for the result `/api/scan` serves now (also with `--scan-file`). Unknown ids are left out; before the first
result the reply is `{}`. A body that is not JSON of that shape, or is over 16 MiB, is `400 {"error": "..."}`.
The UI asks only for the item it shows or the items a copy button acts on, and drops its cache when
`generatedAt` changes.

## `POST /api/selection`

- A prompt fits in `15 KB`, and it names each item.
- The page sends `{"ids": [...]}` when the names do not fit.
- The server writes one `id` on each line of a file.
- `~/.local/share/foss-audit/selections/<hash>.txt` holds the list.
- It sends back `200 {"path": string}`, and the prompt names that file.
- The same list gets the same file.
- The page must send it from a `localhost` `Origin`.
- Else the server sends `403`.
- The browser version has no disk and sends back `{"path": null}`.

## `POST /api/uninstall`, `GET /api/uninstall`

- `POST` with `{"ids": [...]}` runs the `removeCommand` of each `id`.
- The server reads each command from its own scan, not from the page.
- It sends back `202 {"job": Job}` at once, and the job runs on its own.
- The page must send `Content-Type: application/json` from a `localhost` `Origin`.
- Else the server sends `403`, so no web site can start a run.
- A run in flight, or the `--scan-file` mode, gets `409`.
- `bash -c` runs each step in `$HOME`, with no `stdin`.
- Tools that ask first get their yes flag, like `--noconfirm` or `-y`.
- The server skips a step that needs a hand, like `${EDITOR}` or `steam://`.
- All `pacman -Rns` names share one `pacman` call.
- If that call fails, each name gets its own call, in rounds.
- One failed step does not stop the rest.
- When the run ends, the server starts a fresh scan.
- `GET` sends back `{"job": Job | null}` for the last run.
- `Job` holds `running`, `total`, `done`, `current`, `startedAt`, `finishedAt` and `results`.
- Each of the `results` holds `id`, `ok`, `command` and `output`.

Started with `--scan-file PATH` (`python3 -m foss_audit.server --scan-file
/tmp/fa_scan.json`, or `./run.sh --scan-file PATH`), the backend never scans:
it serves that saved `python -m foss_audit.scan` output, loaded once at startup
(a missing file, bad JSON or an object without `items` exits with a usage
error), `refresh=1` re-reads the same file from disk, `scanning` is always
`false` and nothing is written to `~/.cache`. The E2E flow
(`scripts/e2e_selection.sh`) relies on this to start in about a second.
`./run.sh --scan-file` only applies to a fresh start: an instance already
running is reused as it is.

Response body:

```jsonc
{
  "generatedAt": "2026-10-11T14:02:11Z", // ISO-8601 UTC
  "durationMs": 2310,
  "host": "kuhy-pc",
  "items": [Item, ...],
  "errors": [{ "source": "flatpak", "message": "flatpak not installed" }]
}
```

### `Item`

| field | type | notes |
|---|---|---|
| `id` | string | `"<source>:<name>"`, unique |
| `name` | string | package / program name |
| `version` | string \| null | |
| `source` | `Source` | where it was found (see below) |
| `explicit` | boolean | pacman: installed explicitly (not as a dep). Other sources: `true` |
| `orphan` | boolean | pacman dependency nothing requires any more |
| `own` | boolean | kuhy's own code: his AUR packages, pip installs of his repos, scripts in `~/.local/bin` (verdict comes from his LICENSE files) |
| `loose` | boolean | a `~/.local/bin` file no package, pip distribution, symlink target or kuhyx repo accounts for |
| `dangling` | boolean | `desktop` only: a `.desktop` launcher whose `Exec` target no longer exists (default `false`; the UI schema tolerates its absence) |
| `license` | string | raw license string from metadata, `""` when absent |
| `verdict` | `Verdict` | |
| `reason` | string | one-line evidence, may be `""` |
| `url` | string \| null | upstream homepage |
| `requiredBy` | string[] | what needs it: a package, a pip dist or a `~/src` repo |
| `alternative` | `Alternative` \| null | only set for non-FOSS items with a curated entry |
| `fitRank` | int \| null | 1-based place in `ranking.fit` of `data/curated/` among the to-replace items (below) this scan contains; 1 = worst fit, N = best. Ids the scan lacks are skipped, so the numbers run 1..N without gaps. `null` for FOSS and own items and for an item missing from the list |
| `effortRank` | int \| null | same for `ranking.effort`; 1 = most effort, N = least |
| `rankReason` | string \| null | `ranking.reasons[id]`; the UI never paints it (aria and Claude prompt only) |
| `unranked` | boolean | to-replace item that lacks `fitRank` or `effortRank`, or has a blank column: `version` empty or `unknown`, `license` empty, `url` empty or `unknown`, or no curated alternative entry matched (an explicit curated `null` counts as filled: researched, none). `false` for every other item. The UI tolerates a scan file without these four fields (`null`/`false`) |
| `dropSafety` | int \| null | 0-100 guess of how safe a drop is (`drop_safety.py`). `null`: pacman lacks it |
| `dropReason` | string | the evidence behind `dropSafety`, e.g. `last used 2026-03-02 (zsh history); named in ~/.config/i3/config`; `""` when none (UI tolerates its absence) |
| `removeCommand` | string \| null | in the saved scan and `POST /api/remove`, not in `GET /api/scan`; a `null` is a bug |
| `removeVia` | string | same as `removeCommand`; why the command has its shape, e.g. `~/src/sufler via torch → nvidia-cudnn-cu13`; `""` when plain (UI schema tolerates its absence) |

`Source` = `"pacman" | "aur" | "pip-user" | "pipx" | "uv-tool" | "npm-global" | "cargo" | "flatpak" | "appimage" | "opt" | "local-bin" | "conda" | "steam" | "wine" | "waydroid" | "unowned" | "app-home" | "toolchain" | "desktop" | "docker" | "user-app" | "maven-cache" | "pub-cache" | "npm-cache" | "cargo-cache" | "pip-cache" | "nuget-cache" | "hf-models" | "browser-cache"`

`Verdict` = `"foss" | "foss-partial" | "nonfree"`

- `foss` — OSI/FSF license on the shipped thing
- `foss-partial` — free code with a non-free part (assets, weights, unRAR code)
- `nonfree` — proprietary, freeware, EULA, source-available (BSL, NPSL), firmware
  blobs (reason starts `firmware blob:`), and anything with no license grant at all
  (reason `no license (all rights reserved)` or `unrecognised license: …`)

To-replace items (the ranked set) are `nonfree` and `foss-partial` items that are not `own`.
`data/curated/40-ranking.json` holds `"ranking": {"fit": [id, ...], "effort": [id, ...], "reasons": {id: "one line"}}`,
ids (`<source>:<name>`) ordered heaviest first; a repeated id counts once. The ranks are applied when the scan
runs (`curated.apply`), so a saved scan keeps the old ranks until the next rescan. A new to-replace item
appears in no list, so it is `unranked` until a Claude session researches it and inserts its id.

Per-source details (own code, `~/.local/bin`, unowned files, toolchains, Docker, Steam,
`.desktop` launchers, package caches) and the curated verdict entry format: `DOCS-sources.md`.

### `Alternative`

| field | type | notes |
|---|---|---|
| `names` | string[] | FOSS alternatives, best first |
| `fit` | `"drop-in" \| "good" \| "partial" \| "none" | "local-opt" | "aur-build" | "repo-blob" | "bun-cache" | "yarn-cache" | "pre-commit-cache" | "project-deps"` | |
| `effort` | `"S" \| "M" \| "L" \| "XL" \| null` | build-it-ourselves effort; S <1 wk, M 1–4 wk, L 1–6 mo, XL infeasible |
| `effortReason` | string | |
| `lockIn` | string | hardware / network-service note, may be `""` |
| `installed` | string[] | which of the alternatives are installed **right now** (computed live) |

"Easy win" (UI view) = `verdict ∈ {nonfree, foss-partial}`, `alternative.fit ∈ {drop-in, good}`
and `alternative.installed.length > 0`. Show `requiredBy` next to it: a package
other packages still need is not a one-click removal.
