# Per-source scanner notes

How each source finds, licenses and removes its items. Part of the API contract
(`DOCS-api-contract.md`): the `Item` fields these notes fill are defined there.

A checkout counts as kuhy's when its remote is under `github.com/kuhyx/`, or when it
has no remote at all and sits directly under `~/src` (local-only repos); a repo with
anyone else's remote is not own. Own code is licensed by its checkout: a LICENSE/COPYING file, else the
`pyproject.toml` / `package.json` license field. AUR packages and VCS pip installs
are mapped from their `github.com/kuhyx/<repo>` URL to the local checkout by git
remote; loose `~/.local/bin` copies and built binaries (symlink targets outside any
checkout) by a same-named tracked file in a kuhyx repo, ignoring `_`/`-` and the
extension (`book_guard_desktop` ← `book_guard_desktop.dart`), else by the name of the
directory a tracked file sits in, entry point first (`imageviewer` ← `C/imageViewer/main.c`). Outside a checkout,
only a named package root (package.json / pyproject.toml with a name) can supply a
license, so a stray `~/.local/share/COPYING` licenses nothing. No license is
ever hand-assigned for kuhy's code in `data/curated/`.

pnpm global shims in `~/.local/bin` (a non-ELF `sh` file whose `exec` line runs
`"$basedir…/…/node_modules/<pkg>/…"`) are traced to that package and licensed by its
`package.json` / LICENSE: `own=false`, `loose=false`, reason `pnpm shim -> <package dir>`.

Other `~/.local/bin` scripts whose `exec` line names a file (absolute, `~/` or `$HOME/`) inside a git
checkout are licensed by that checkout: `own` when it is kuhy's, `loose=false`, reason `wrapper, execs <file>`.

A `~/.local/bin` symlink into a `.../versions/<ver>` path (claude's native install) takes `<ver>` as its `version` when the scanner found none.

Native `~/.local/bin` binaries that name their own terms (claude: "Anthropic's
Commercial Terms") get that as a `LicenseRef-*` license, reason `-> <target>; binary cites …`.

Remove commands of these sources (`remove_cmd.py`, `local_bin_remove.py`; paths are
shell-quoted, a leading `~/` stays outside the quotes; `sudo ` only when someone else owns
the path):

- `local-bin`: a pip --user entry point removes its distribution
  (`pip uninstall --break-system-packages <dist>`, removeVia `entry point of pip-user package <dist>`); a pnpm
  shim `pnpm remove -g <pkg>`; a link into `<prefix>/lib/node_modules/<pkg>`
  `npm uninstall -g --prefix <prefix> <pkg> && rm <link>`; claude's native install (a
  cited-terms binary in a `versions/` dir) `rm <link> && rm -rf <…/versions>`. Any other
  symlink loses only the link (removeVia `symlink only; <target> stays`: the target can be a
  checkout or an install dir holding data); loose files `rm <path>` (`rm -r` for a directory).
- `pipx` / `uv-tool` (`scan_python.py`, `scan_tool_deps.py`): the tool is the dist named like its
  venv, removed with `pipx uninstall <tool>` / `uv tool uninstall <tool>`. Every other dist-info in
  a tool venv is an item of the same source (read like project-deps reads a ~/src venv;
  editable/local installs skipped): one per name, versions merged across venvs, `requiredBy` the
  tools holding it, removeCommand uninstalling each of them (`&&`), removeVia `dependency of
  <tools>: it goes with the tool's venv`. A dependency named like a tool of the same source only
  adds the holders to that tool's `requiredBy`. Curated verdicts (torch nonfree) and banned flags
  match these by name; `fold` adds ~/src repos holding the same version to `requiredBy`.
- `conda`: `<root>/bin/conda remove -n <env> <pkg>`; a root without its own conda binary
  gets `micromamba remove -p <env prefix> <pkg>`.
- `appimage`: `rm <file>`; `opt`: `rm -rf <dir>`; `wine`: `rm -rf <product dir>` (removeVia:
  the uninstall registry entry stays); `waydroid`: `sudo systemctl stop waydroid-container &&
  sudo rm -rf /var/lib/waydroid [~/.local/share/waydroid]` (`scan_games.py`).

Software no package manager tracks (`scan_unowned.py`):

- `unowned`: real executables (not symlinks, 0-byte stubs, `*.so*`, `*.debug`, …) in
  `/usr/bin` and `/usr/local/bin` that `pacman -Qqo` does not own. Own copies are traced
  to the tracked file they came from like `~/.local/bin` (`built from` / `copy of`);
  hand-placed scripts are `own`, native binaries are not; all are `loose`.
  `removeCommand` is `sudo rm <path>`.
- Backups `<x>.orig`, `<x>.bak[-N]`, `<x>.broken-<tag>.bak` are skipped while `<x>` still
  exists in either root. Once it is gone the backup is reported under the base name
  `<x>`, and the real location stays visible in the reason tail through `Item.note`
  (`<path>: backup left after <x> was removed`), which survives a curated reason.
- `npm-global` also covers `sudo npm -g` packages in `/usr/lib/node_modules` that
  pacman does not own (reason `… (system npm)`, `sudo npm uninstall -g <pkg>`).
- `app-home`: self-updating installs that keep themselves in
  `~/.config/<name>/app-<version>/` (Discord's Squirrel updater); the highest version
  wins; `removeCommand` is `rm -rf ~/.config/<name>`.
- `user-app` (`scan_userapp.py`): one item per `~/.local/share/<app>/` that holds an executable ELF
  (not `.so`) within three levels; node_modules/.git/cache trees are pruned and only the
  4-byte magic is read. The license is the directory's LICENSE/COPYING file, else `nonfree`
  until `data/curated/` says otherwise. Skipped: Steam, flatpak, pipx, uv, Wine/lutris
  prefixes, apps a `~/.local/bin` symlink points into, and kuhy's own code. Special items:
  `gh-copilot`, `android-sdk` (`~/sdk/Android/Sdk`, nonfree "Android SDK License"),
  `android system image <api>/<tag>/<abi> [<sdk>]` (each `system-images/android-*/<tag>/<abi>` under
  `~/sdk/*`, `~/sdk/*/Sdk`, `~/Android/Sdk`: `default`/`aosp_atd` foss, `google*`/wear/tv/automotive nonfree (GMS)),
  `PrismLauncher java runtimes` (foss when OpenJDK), `godot export templates`,
  `github actions-runner` and `llama.cpp (llama-server)` (mangatl's vendored copy). Every one
  is `rm -rf <dir>`; the runner first runs `(cd <runner> && sudo ./svc.sh uninstall)` for each
  runner installed as a service, and its removeVia says to deregister it on GitHub.

- `toolchain` (`scan_toolchain.py`): one item per toolchain family with every installed
  version in `version` (`~/.rustup/toolchains` -> `rust (rustup)`, `~/.pyenv/versions` ->
  `python (pyenv)` minus virtualenvs, `~/.nvm/versions/node` -> `node (nvm)`,
  `~/sdk/fvm/versions` -> `flutter (fvm)`, `~/sdk/go` -> `go` only when `bin/go` exists);
  the license is the family constant, judged against the LICENSE file the toolchain ships
  when there is one; `removeCommand` is `rustup toolchain uninstall <toolchain…>`,
  `pyenv uninstall -f <version…>`, else `rm -rf <version dir…>` (nvm, fvm, `~/sdk/go`). Global tools are one item each: `.dotnet/tools`
  (LICENSE or nuspec in `.store`), `~/.pub-cache/bin` (LICENSE of the hosted package),
  user gems (`s.licenses` of the gemspec), and `go install`ed tools in ~/sdk/go/bin or
  ~/go/bin, one item per module (`go version -m`, LICENSE from the module cache); anything without a license is `nonfree`.
`docker` (`scan_docker.py`): local Docker images, one item per repository (tags merged
into `version`, `docker rmi <repo>:<tag> ...`). The license is the
`org.opencontainers.image.licenses` label (read with ONE batched `docker image inspect`),
else a built-in table for Docker Hub official images, else `data/curated/`. Skipped: tag
`local`, repositories ending `-mcp`, `kuhyx/` namespaces, `<none>`, and bare names that are
neither official images nor carry a source/url label pointing outside kuhyx. No docker or
unreachable daemon gives no items.

Steam apps (offline; the store site is blocked) are licensed
`LicenseRef-Steam-Subscriber-Agreement`, plus `LicenseRef-EULA-<appid>` when Steam's
local `appcache/appinfo.vdf` lists an app-specific EULA, plus the recognised ids of the
install root's LICENSE/COPYING files (Proton: `BSD OFL-1.1`). The reason ends with
`EULA: <name> <url>` and `bundled components: <id>: a, b; …` from a `licenses/` folder;
that tail survives a curated reason. `removeCommand` is `steam steam://uninstall/<appid>` while the
`steam` client is on PATH, else `rm -rf` of what that uninstall deletes, where present: the manifest
(and its `.bak`), `common/<installdir>`, `compatdata/<appid>` (the Proton prefix, local saves
included), `shadercache/<appid>`, `workshop/content/<appid>` and `workshop/appworkshop_<appid>.acf`.
An `appmanifest_<appid>.acf.bak` whose `.acf` is gone (an update or uninstall cut short) is read the same way, noted
`manifest only as .acf.bak`. A `steam` item (curated `steam` verdict, `rm -rf` of the trees) stands for the client
when `~/.local/share/Steam` or `~/.steam` exists, and each `workshop/content/<appid>` folder with no manifest left is a
`workshop content <appid>` item (`nonfree`, Subscriber Agreement, `rm -rf` of it and its `appworkshop_<appid>.acf`).
Each folder in `~/.local/share/Steam/compatibilitytools.d`
(GE-Proton, proton-cachyos) is a `steam` item too, id `steam:<folder name>`: no Subscriber
Agreement (Steam does not ship it), the root LICENSE ids (`foss` when any, else `nonfree`
until curated), the last field of its `version` file, `rm -rf <folder>`. A curated verdict entry may carry a third element,
a license appended to the scanned one (`LicenseRef-Microsoft-Redistributable`), and, as the last element, an object `{"homepage": url, "license": text, "version": text}` (all keys optional) that fills gaps:
`homepage` fills an item `url` that is empty or `unknown`, `license` fills a licence that is empty or `none found`, `version` fills a version that is empty or `unknown`;
neither ever replaces a scanned value (the third-element license is appended first, so it counts as scanned).

`.desktop` launchers (`scan_desktop.py`, source `desktop`): the `Exec` target of every
launcher in `~/.local/share/applications`, `/usr/share/applications`,
`/usr/local/share/applications` and the Flatpak export dirs (an earlier directory shadows a
later file of the same name). `env`/`exec`/`VAR=x`, `sh -c '…'` and interpreter prefixes
(`python3 /opt/x/main.py`) are skipped to reach the program. Targets another scanner already
lists are dropped: pacman-owned files, `/usr/bin`, `/usr/local/bin`, `/opt`,
`~/.local/bin`, `~/.local/share/*`, AppImages up to three levels below `$HOME`, Steam,
Flatpak, Wine and Waydroid launchers, URL handlers, and kuhy's own checkouts. What is left is
named by `Name=` (Discord's `Game <id>` stubs by the target's file name), licensed by a LICENSE
beside or above the target, else unknown (curated). A launcher whose target does not exist
is `dangling: true`, reason `launcher without target: <exec path>`, `removeCommand`
`rm '<desktop file>'`; dead launchers owned by a pacman package are left to the pacman item.
A live target's `removeCommand` is `rm '<target>' '<desktop file>'` (removeVia: files beside
the program stay).

Package caches (`cache_common.py` + `scan_cache_<eco>.py`; sources `maven-cache`
(`~/.gradle/caches/modules-2` + `~/.m2`), `pub-cache`, `npm-cache` (pnpm stores + `~/.npm/_cacache`),
`cargo-cache`, `pip-cache`): one item per package (`group:artifact` for Maven), `version` lists every
cached version newest first. The license is read from the package itself (POM and its parents,
Cargo.toml, package.json, METADATA, else its LICENSE file), with a cached registry lookup only when
the cache holds none; a failed lookup stays in the reason. The verdict is the worst over all cached
versions (the note says when versions are licensed differently); a free package whose newest version
has a runtime dependency on a non-free package of the same cache is `foss-partial`
(`depends on non-free <name>`). `requiredBy` is filled from `~/src` lockfiles/build files at most
four levels deep; empty means no project names it (transitive or stale), and the note says so.
`scripts/check_cache_licenses.py` runs them on the real caches and fails while any package's
license is unknown. Raw per-artifact license readings (never items, verdicts, `requiredBy` or remove
commands) are memoized per source in `~/.cache/foss-audit/memo/`, keyed on content ids or path, size
and mtime plus `MEMO_VERSION`; a damaged memo reads as empty and `?refresh=full` rebuilds it. An
unchanged rescan then takes about 4 s, plus any upstream lookup that failed outright (network down), which is retried each scan; a tag that cannot be fetched is answered from the default branch and cached for 30 days.

NuGet packages (`nuget-cache`), bun's, yarn's and pre-commit's caches (`bun-cache`, `yarn-cache`,
`pre-commit-cache`), model weights (`hf-models`), browser downloads (`browser-cache`),
`~/.local/opt` installs (`local-opt`), AUR build dirs (`aur-build`), blobs vendored in `~/src`
(`repo-blob`) and the packages `~/src` repos install or pin (`project-deps`, folded into the caches):
see `DOCS-sources-downloads.md`.

Every other `*-cache` `removeCommand` removes the package for good, from each `~/src` project that
reaches it and then from the cache; see `DOCS-remove-commands.md`.
