# Per-source scanner notes: downloads

Sources for packages, model weights and browsers that tools download into the home directory. Same
contract as `DOCS-sources.md`, which these notes continue.

NuGet (`scan_cache_nuget.py`, source `nuget-cache`): one item per package id under
`~/.nuget/packages/<id>/<version>` (the lower-case folder name; dot-folders such as `.tools` are skipped). Each version's
license is its `.nuspec` `<license type="expression">`, else the `<license type="file">` it ships (Microsoft's
"MICROSOFT SOFTWARE LICENSE TERMS" read as `LicenseRef-Microsoft-EULA`, the Six Labors Split License as
`LicenseRef-SixLabors-Split`), else the `<licenseUrl>`: `licenses.nuget.org/<spdx>` and `opensource.org/licenses/<id>`
are mapped offline, so are Microsoft's fwlinks (`LinkId=329770` / `529443`: the .NET Library EULA the old `System.*`
4.x packages shipped under, non-free; `linkid=868514`: SkiaSharp's MIT; `aka.ms/WinSDKLicenseURL`: the Windows SDK EULA);
any other URL is answered by a LICENSE file in the package, else one `fetch_cached` GET (github blob URLs as raw;
an HTML page is no license). Dependencies of netstandard1.x/PCL-era groups are ignored for the `foss-partial` check.
`requiredBy` comes from `*.csproj`/`*.fsproj`/`*.vbproj` `PackageReference`, `Directory.Packages.props` and
`packages.lock.json` under `~/src`. `removeCommand` is `rm -rf ~/.nuget/packages/<id>/<version> …` (every cached
version; removeVia names the projects whose next restore fetches it again). Not memoized: reading all ~1000 nuspecs
takes well under a second.

Model weights (`scan_hf_models.py`, source `hf-models`): each `~/.cache/huggingface/hub/models--<org>--<name>`
is an item named `<org>/<name>` (`datasets--*` as `datasets/<org>/<name>`), `version` the first 12 characters of
`refs/main`, the note its size on disk (the `blobs/` files). The license is the model card's, from
`https://huggingface.co/api/{models,datasets}/<id>` through `fetch_cached` (eight lookups at a time): `cardData.license`,
its `license_name` when that is `other`, else the `license:` tags; a list is an `A OR B`. Only Hugging Face license
ids on the free list (Apache-2.0, MIT, BSD, CC0, CC-BY, CC-BY-SA, the GPL family, MPL, ODbL, OFL, …) are `foss`;
OpenRAIL (any flavour), Llama, Gemma, DeepFloyd, FAIPL, CC-BY-NC, FLUX.1-dev, Stability community and other
`non-commercial`/research licenses are `nonfree` (`use-restricted model license …`), anything else `unrecognised
model license`, no license `no license (all rights reserved)`. Offline the license is empty and the reason says
the fetch failed. Each file in `~/.cache/torch/hub/checkpoints` is an item `torch-hub/<file>`, `nonfree` with no
license (a checkpoint has no card). `removeCommand` is `rm -rf <repo dir>` / `rm -f <checkpoint>`.

Browser downloads (`scan_browser_cache.py`, source `browser-cache`): each build directory
`~/.cache/puppeteer/<browser>/<build>`, `~/.cache/ms-playwright/<browser>-<build>` and `~/.cache/chrome-devtools-mcp/<dir>`
is an item named by its path under `~/.cache`, `version` the build after the last dash. A tree containing
`WidevineCdm` / `libwidevinecdm.so` is `nonfree` (`LicenseRef-Widevine`, Google's closed DRM), so is one whose `ABOUT`
says "Google Chrome" unless it is the `chrome-headless-shell` (Chrome for Testing: `LicenseRef-Google-Chrome`). Otherwise
the file and folder names give the kind: headless shell, Chromium (`BSD-3-Clause`, bundled third-party parts in its
LICENSE file), Firefox (`MPL-2.0`), Playwright's FFmpeg (`LGPL-2.1-or-later`), WebKit; a tree with none of these (a bare
browser profile) is no item. Release zips in `~/.cache/electron` (hash dirs and the old flat URL-named files) are
grouped into one item per `<name> <platform>` (`electron linux-x64`), every version newest first, `MIT`, `nonfree` only
when the zip's file list holds Widevine; zips are never extracted. `removeCommand` is `rm -rf` of the build dir or of
every hash dir / flat zip.

Local installs (`scan_local_opt.py`, source `local-opt`): one item per directory in `~/.local/opt` (the per-user
`/opt`; unlike `/opt` no pacman package can own it), named by its path below `~/.local/opt`; a directory holding only
directories (`wiki-kb-tools/`) yields one item per child (`wiki-kb-tools/tweakdb_dump`). The license is a
LICENSE/COPYING file at the top of the install, read as `user-app` reads one; release archives rarely ship it, so the
item is otherwise `nonfree` until `data/curated/` names the upstream license. `removeCommand` is `rm -rf <dir>`.

AUR build dirs (`scan_aur_build.py`, source `aur-build`): `~/sdk/aur/<pkg>/` holds a PKGBUILD with its downloaded
sources and built `pkg/`. The license is the PKGBUILD's `license=(...)` array (or scalar), read as text with `shlex`
(quotes, comments, several lines; the PKGBUILD is never run) and classified like a pacman field. Only dirs whose
license is `nonfree` or unrecognised (`custom`, `unknown`, a `LicenseRef-*`, no `license=` line) become items: an
installed package is already listed with its license by the `aur` source, so a free build dir would repeat it.
Named by the dir name, so `data/curated/` settles a free `custom` (`zsh-git`, `python310`); the dir is in the note;
`version` is a literal `pkgver=`. `removeCommand` is `rm -rf <dir>`.

Vendored blobs (`scan_repo_blob.py`, source `repo-blob`): every file of every `~/src/<repo>`, tracked or not, with
`.git`, `node_modules`, any virtualenv (a dir holding `pyvenv.cfg`), `.claude/worktrees` and tool caches pruned (their
packages are other sources' items); symlinks are skipped. A library (`.so*`/`.dll`/`.dylib`/`.a`/`.lib`) named like a
closed SDK's (Oodle `liboodle*`/`oo2core*`, Widevine, CUDA/cuBLAS/NVRTC/cuDNN, MKL `libmkl_*`, FMOD, Steamworks
`steam_api*`, Bink) is one `nonfree` item named `<repo>/<path>`, with `requiredBy` its repo (the UI says "Used by");
so is any other `.so` over 1 MB whose `nm -D --defined-only` exports `mkl_serv_*` (memoized by path, size and mtime).
`removeCommand` is `rm -rf <file>`. The walk (about 275k files) takes 2 s warm, much longer with a cold page cache.

bun (`scan_cache_bun.py`, source `bun-cache`): one item per npm name in `~/.bun/install/cache`, where each version is an
unpacked `<name>@<version>@@@<n>/` (scoped ones under `@scope/`). The license is read like `npm-cache`'s (package.json
field, LICENSE file, README section, upstream; `scan_cache_npm_manifest` via the shared `scan_cache_js`), memoized by
the package.json's size and mtime; copies of one version merge. `requiredBy` lists `~/src` projects whose `yarn.lock`
or `bun.lock` names the package. `removeCommand` is `rm -rf` of the version dirs plus the `<name>/` dir of symlinks
beside them (named after the listed dir, never the untrusted package.json name). About 0.5 s warm for 700 dirs.

yarn (`scan_cache_yarn.py`, source `yarn-cache`): one item per npm name over yarn v1's `~/.cache/yarn/v*/npm-<name>-
<version>-<sha1>-integrity/node_modules/<name>/` (version from the dir name, gaps only) and yarn berry's
`~/.yarn/berry/cache/*.zip` (`<ident>-npm-<version>-<hash>-<cacheKey>.zip`; `patch`/git zips take the version from
package.json). A zip is opened for its central directory, the `node_modules/<name>/package.json` member and, only when
the license logic asks, a top-level LICENSE/README member; nothing is extracted. Licenses, memo (package.json or zip
size+mtime), merging, `requiredBy` and parallel reads are `bun-cache`'s (`scan_cache_js`). `removeCommand` is `rm -rf`
of every copy (v1 dir, `-10` and `-10c0` zips). About 6600 copies: 35 s cold under load, 2 s warm.

pre-commit (`scan_cache_precommit.py`, source `pre-commit-cache`): the packages pre-commit's hook envs installed under
`~/.cache/pre-commit/repo*/`. `db.db` (sqlite, opened read-only) maps each `repo*` dir to its hook repo URL, ref and
`additional_dependencies` (pre-commit appends `:<deps>` to the URL); a dir it lacks is labelled `(not in db.db)`.
`py_env-*/lib/python*/site-packages/*.dist-info` are read with `read_dist_dir` once per name-version (memoized by
METADATA size+mtime when the license is local), blanks filled from a `~/src` checkout or PyPI like `pip-cache`;
`node_env-*/lib/node_modules` like `bun-cache`. One item per name (an npm name clashing with a Python one gets
` [npm]`); the note names the hook repos. `requiredBy` lists `~/src` projects whose `.pre-commit-config.yaml` has a
`repo:` with that URL. The banned list applies (`banned/walk.PACKAGE_SOURCES`). `removeCommand` is `rm -rf` of the env
dirs (pre-commit reinstalls an env on its hook's next run; deleting a `repo*` dir would leave db.db pointing at it),
or `pre-commit clean` when more than 8 envs hold the package.

Repo dependencies (`scan_project_deps.py`, source `project-deps`): one bounded walk of `~/src` (5 levels; `.git`,
`.worktrees`, build output and caches pruned; `.claude/worktrees/<agent>` checkouts for envs only) finds every venv (`pyvenv.cfg`), `node_modules` dir and
lockfile. Venv dist-infos are read like `pre-commit-cache` (memoised by METADATA size+mtime; editable/local-dir
installs, the repo's own code, are skipped); `node_modules` like `npm-cache` (memoised by package.json), and a pnpm one
only through `.pnpm/<key>/node_modules/<name>`, so its symlinks never count twice. Pins
(`scan_project_deps_locks.py`: uv.lock, poetry.lock, `==` lines of requirements*.txt, package-lock.json, pnpm-lock.yaml,
Cargo.lock) count only for a project with no env beside its lockfile and a name its repo has not installed; entries
for another OS (npm `os`/`cpu`, optional ones, uv markers like `sys_platform == 'win32'`) are skipped. A pin's license is
package-lock.json's `license` field, else none ("not installed"; no registry lookup). One item per name (` [npm]` /
` [cargo]` only on a clash); the note starts with the ecosystem, `requiredBy` lists the repos, `removeCommand` is
`uv pip uninstall --python <venv> <name>` per venv or `rm -rf` of the package dirs, and a pin-only item names the
lockfile to edit. Banned names are flagged. `fold` (`fold.py`, in `run_scan` before curation) then drops every version
a cache already judges (PyPI: pip-user, pipx, uv-tool, pip-cache by PEP 503 name; npm: npm-global, npm-cache, bun-cache,
yarn-cache; cargo: cargo-cache), adds the repos to that item's `requiredBy`, drops items left with no version, and
judges the rest again from the "licenses differ by version" note when a dropped version set the verdict.
