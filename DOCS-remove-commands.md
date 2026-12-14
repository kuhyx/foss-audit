# Remove commands for cached packages

This doc shows how the scan builds `Item.removeCommand` and `removeVia` for each `*-cache` source.
The UI shows them, and `POST /api/uninstall` can run them.

`maven-cache` `removeCommand` removes the artifact for good, because deleting only the cache lets
the next build download it again (`scan_cache_maven_decl/_catalog/_graph/_remove.py`). Declarations
are read from `build.gradle[.kts]`, `settings.gradle[.kts]`, every `gradle/*.versions.toml` (accessor
names from `create("x") { from(files(...)) }` in the settings file, `libs` by default) and `pom.xml`.
A project *reaches* an artifact when it declares it or declares anything whose cached POM graph
(POM runtime deps of every cached version, `<parent>` POMs, and the dependencies and `available-at`
links of cached Gradle `.module` files, which is what Gradle resolves for Kotlin Multiplatform
artifacts) pulls it in, so an empty `requiredBy` is not proof of staleness. For every reaching project the command first drops each reaching
declaration: `${EDITOR:-vi} +<line> <file>` for lines a sed cannot cut safely (spread over several
lines, opening a `{` block, sharing the line with another dependency, an assignment, any `pom.xml`
block), bottom-up per file; then `sed -i` with exact-content line deletes (`\#^<line>$#d`) for the
build-file line, the catalog entry and every accessor reference (`libs.a.b`, `libs.plugins.x`), and a
substitution dropping the alias from each single-line `[bundles]` array (the bundle stays). After all
projects comes one `rm -rf` of the artifact's dirs in the caches it was found in
(`~/.gradle/caches/modules-2/files-2.1/<group>/<artifact>`, `~/.m2/repository/<group path>/<artifact>`).
An artifact no project reaches is stale: the command is that `rm -rf` alone. Steps are joined by
`; ` so one failing step does not hide the others. `removeVia`: `~/src/a declares it; ~/src/b via
g:x → g:y → <artifact>` (one shortest chain per reaching declaration, at most five per project),
or `stale: no ~/src project reaches it`.

- Each `pip-cache`, `npm-cache`, `pub-cache` or `cargo-cache` item has a `removeCommand`.
- That command drops the package for good (`cache_remove.py` + `cache_remove_<eco>.py`).
- A wipe of the cache can not do that while a repo needs it.
- The next build would just get the package back.
- The scan reads lock files and build files up to five steps in `~/src`.
- It finds the parts of a work space three steps past its lock file.
- It skips what a build writes, and each dot folder.
- It skips the code that a repo keeps a copy of, too.
- So it skips each `.claude/worktrees/*` check-out too.

- a manifest that declares it gets the ecosystem's remove command, run in that manifest's own
  directory (`(cd ~/src/x/sub && cargo remove --dev foo)`);
- a manifest that reaches it through other dependencies gets every direct parent on such a chain
  removed. The graph is the nearest lockfile's (authoritative for what it lists), and the
  dependencies the cached copies declare fill in the rest, so an item with empty `requiredBy` is
  still transitive when a project reaches it. A manifest's own workspace members and path
  dependencies are never blamed (per manifest: a name linked locally in one repo is a registry
  package in another);
- a lockfile that lists it although nothing declared reaches it is re-locked once per lockfile
  (pub: pinned by the SDK instead, see below), unless it is
  that project's own package or one of its path dependencies' manifests already removes it
  (`~/src/app lockfile lists x through its local pkg`);
- several projects: every project's step, then the package's own cache entries deleted once. No
  project reaches it: it is stale and only its exact cache entries are deleted.

Steps are subshells joined with `; `, so a failed `cd` never runs a removal elsewhere and one failing
step never hides the others. Paths keep `~` expandable, and cache paths are always exact, never
globs (zsh aborts on a glob that matches nothing). `removeVia` explains the shape:
`~/src/app declares foo`, `~/src/sufler/tts via torch → nvidia-cudnn-cu13`, or `stale: …`, plus a
note on anything else the cache step deletes.

- cargo: `cargo remove <manifest key>` (a renamed dependency's key, not its `package =`) with
  `--dev`, `--build` and `--target <cfg>`; re-lock `cargo update --workspace`; cache step
  `rm -rf` of `~/.cargo/registry/cache/<index>/<name>-<ver>.crate`, `registry/src/<index>/<name>-<ver>`
  and `git/checkouts/<db>/<rev>`.
- pub: `flutter pub remove` when the pubspec depends on the Flutter SDK, else `dart pub remove`, in
  the declaring pubspec's directory (a workspace member's own); pubspec.lock has no edges, so the
  graph is the cached pubspecs'. A locked package nothing cached reaches comes from the pubspec's
  `sdk:` dependencies (`flutter`, `flutter_test`), whose pubspecs are not in the cache. An SDK
  package is never removed: that project gets no step, only the cache entry goes, and `removeVia`
  says `pinned by the Flutter SDK; only removable with the app (<projects>)`. Projects that reach
  it through a real parent keep their steps. Re-lock `dart|flutter pub get`. Cache step `rm -rf`
  of `hosted/<server>/<name>-<ver>`, `hosted-hashes/<server>/<name>-<ver>.sha256` and whole
  `git/<repo>-<sha>` checkouts (the note names the other packages a checkout holds).
- `pip` has two sides: the repo and the cache.
  - A `pyproject.toml` or a `requirements*.txt` marks a repo.
  - In a `poetry` repo, `poetry remove [--group g]` drops the name.
  - Else `uv remove` drops it, with `--optional <extra>` or `--group <group>`.
  - With no `uv.lock`, it adds `--frozen`, so `uv` only edits `pyproject.toml`.
  - A list file and `[build-system] requires` have no such tool.
  - There, a `sed -i -E` drops the line or the string.
  - The match is exact, but it skips case and `-` / `_` / `.`.
  - `uv.lock` or `poetry.lock` gives the graph, then each saved `Requires-Dist`.
  - Then `uv lock` or `poetry lock` locks the repo again.
  - The cache step first runs this: `uv cache clean --force --cache-dir ~/.cache/uv <name>`.
  - A long `uv run` holds the cache lock.
  - A plain clean then waits up to 5 min for it.
  - So `--force` skips the lock.
  - It only clears one `wheels-v*` set: the one of the first `uv` on `PATH`.
  - So 0.13.7 clears `wheels-v7`, and 0.13.12 clears `wheels-v8`.
  - So `rm -rf` also drops the exact `uv` files: each `archive-v0/<id>` the scan read.
  - It drops each `wheels-v*` / `sdists-v*` link: `pypi/<name>` and `index/<hash>/<name>`.
  - The scan finds the name form `uv` keeps for these.
  - It drops the exact `pip` files too: each `http-v2` pair and old `http` files.
  - It drops built `wheels/` as well; `pip cache remove` would only touch `wheels/`.
  - It drops an `archive-v0/<id>` that holds a whole `venv` too.
  - `uv` builds it again on its next run.
- npm: a pnpm-lock.yaml's `importers` give each workspace project's declarations, removed with
  `pnpm remove` in that project's directory; `packageManagerDependencies` (pnpm fetching itself)
  with `npm pkg delete packageManager`. A package-lock.json's `packages[""]` and workspace entries
  use `npm uninstall` (`-w <path>` from the root); a lockfileVersion 1 lock takes the root's
  declarations from package.json. Graph: snapshots / `node_modules/*` entries, then the cached
  package.json dependencies; re-lock `pnpm install --lockfile-only` / `npm install
  --package-lock-only`. Cache step, `_cacache`: `npm cache clean --cache ~/.npm <key>`, one call per
  tarball key (npm 11 deletes the entry and its content but stops at the first key it cannot
  find); further keys of the same tarball (`pacote:tarball:<spec>` beside the
  `make-fetch-happen:request-cache:<url>` key) lose their `index-v5/<sha256(key)>` bucket instead,
  or they would dangle. pnpm has no per-package store command (`pnpm store prune` is store-wide),
  so: the v3/v10 index JSON (or a git package's `<url-dir>/`), the exact v11 `package_index` rows
  (`sqlite3 <store>/v11/index.db 'DELETE … WHERE key IN (…)'`) and `v11/links/<name>`. Shared
  content blobs stay for `pnpm store prune`; pnpm refetches a package whose index entry is gone.
