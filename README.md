# foss-audit

Scans every program installed on this PC and sorts each one into FOSS / partly
FOSS / non-free (anything with no license grant, firmware blobs included); kuhy's
own code and untracked `~/.local/bin` files are flagged separately. It covers pacman and AUR,
pip, pipx, uv tools, conda, npm, cargo, flatpak, AppImages, `/opt`,
`~/.local/bin`, Steam, Wine and Waydroid. Non-free items get a curated FOSS
alternative, a fit rating, and the effort it would take to build one ourselves.

```bash
./run.sh            # scanner API on 127.0.0.1:5191 + UI on 127.0.0.1:5190, opens the browser
./run.sh --install-launcher   # adds "FOSS audit" to dmenu/rofi
scripts/deploy.sh   # always-on: systemd --user unit foss-audit.service, launcher opens it
```

Everything binds to localhost. The scan is live (about 15 s with warm
per-source memos on an idle machine, over a minute under heavy load or with a
cold memo, since it reads ~17k packages across 30+ sources; the **Rescan**
button reruns it).

- **Verdicts:** the packager's license metadata decides first. Anything
  ambiguous is settled by hand in `data/curated/` (small JSON files merged in
  filename order).
- **Easy wins view:** lists non-free items whose FOSS replacement is already
  installed, with a copy-to-clipboard removal command. The UI never runs
  commands itself.

API: `DOCS-api-contract.md` (per-source notes: `DOCS-sources.md`). Dev commands: `CLAUDE.md`.

## Banned packages

`data/curated/30-banned.json` `banned` is the one list (patterns, exempt names, the torch-free alternative shown on refusal). Pip/uv/pipx/poetry/pacman
shims, the Claude Bash hook, the pacman hook and the scan all read it. `python -m foss_audit.banned --help` shows
`check`, `approve` (typed name, real terminal, one package, one hour), `ban`, `install` and `print-pacman-hook`.
`python -m foss_audit.scan --strict` prints the same JSON and exits 2 while `banned_present` is not empty.
Project syncs count too: `uv sync`/`run`/`add`, `poetry install`/`add` and `pip install .`/`-e .` are checked
against every package the project's pyproject declares (all extras and groups) and its `uv.lock`/`poetry.lock`
pins, so a project needing torch must name the CPU index in `[tool.uv.index]` (uv) or on the command line (pip).
Nothing is enforced until `install` has run (and the pacman hook was copied to /etc). The scan also walks `~/vendor`.
