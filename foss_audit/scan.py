"""Run every scanner, apply curated verdicts, return one JSON-able result.

The scanners run concurrently in worker processes (`scan_runner`), so a cold
scan takes as long as the slowest one (npm-cache, ~30 s), not their sum (~70 s).
CLI: `python -m foss_audit.scan [--summary] [--progress] [--full]` prints the JSON (or
just counts); --progress reports sources done and inner counts on stderr; --full
ignores the license memo (memo.py); --strict exits 2 when `banned_present` is not empty
(the JSON is printed either way).
"""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

from foss_audit import (
    cap,
    cap_fingerprint,
    drop_safety,
    scan_aur_build,
    scan_browser_cache,
    scan_cache_bun,
    scan_cache_cargo,
    scan_cache_maven,
    scan_cache_npm,
    scan_cache_nuget,
    scan_cache_pip,
    scan_cache_precommit,
    scan_cache_pub,
    scan_cache_yarn,
    scan_desktop,
    scan_docker,
    scan_games,
    scan_hf_models,
    scan_local_opt,
    scan_misc,
    scan_pacman,
    scan_project_deps,
    scan_python,
    scan_repo_blob,
    scan_steam,
    scan_tool_deps,
    scan_toolchain,
    scan_unowned,
    scan_userapp,
)
from foss_audit.banned import walk as banned_walk
from foss_audit.banned.rules import Banned, BannedConfigError
from foss_audit.curated import Curated, apply
from foss_audit.fold import fold
from foss_audit.model import Item, ScanError
from foss_audit.progress import ScanProgress
from foss_audit.scan_runner import MAX_WORKERS, run_sources

PROGRESS_INTERVAL_S = 0.5
HOME = Path.home()  # where banned.walk looks for venvs, manifests and wheel caches
SCANNERS: dict[str, Callable[[], list[Item]]] = {
    "pacman": scan_pacman.scan,
    "pip-user": scan_python.scan_pip_user,
    "pipx": scan_tool_deps.scan_pipx,
    "uv-tool": scan_tool_deps.scan_uv_tools,
    "conda": scan_python.scan_conda,
    "npm-global": scan_misc.scan_npm_global,
    "cargo": scan_misc.scan_cargo,
    "flatpak": scan_misc.scan_flatpak,
    "appimage": scan_misc.scan_appimages,
    "opt": scan_misc.scan_opt,
    "local-bin": scan_misc.scan_local_bin,
    "steam": scan_steam.scan_steam,
    "wine": scan_games.scan_wine,
    "waydroid": scan_games.scan_waydroid,
    "unowned": scan_unowned.scan_unowned_bins,
    "npm-system": scan_unowned.scan_system_npm,
    "app-home": scan_unowned.scan_app_home,
    "toolchain": scan_toolchain.scan_toolchains,
    "desktop": scan_desktop.scan_desktop,
    "docker": scan_docker.scan_docker,
    "user-app": scan_userapp.scan_user_apps,
    "maven-cache": scan_cache_maven.scan_maven_cache,
    "pub-cache": scan_cache_pub.scan_pub_cache,
    "npm-cache": scan_cache_npm.scan_npm_cache,
    "cargo-cache": scan_cache_cargo.scan_cargo_cache,
    "pip-cache": scan_cache_pip.scan_pip_cache,
    "nuget-cache": scan_cache_nuget.scan_nuget_cache,
    "hf-models": scan_hf_models.scan_hf_models,
    "browser-cache": scan_browser_cache.scan_browser_cache,
    "local-opt": scan_local_opt.scan_local_opt,
    "aur-build": scan_aur_build.scan_aur_build,
    "repo-blob": scan_repo_blob.scan_repo_blob,
    "bun-cache": scan_cache_bun.scan_bun_cache,
    "yarn-cache": scan_cache_yarn.scan_yarn_cache,
    "pre-commit-cache": scan_cache_precommit.scan_precommit_cache,
    "project-deps": scan_project_deps.scan_project_deps,
}


def banned_present(
    items: list[Item], errors: list[ScanError], home: Path | None = None
) -> list[dict[str, str]]:
    """Banned packages found anywhere (banned.walk); flags scanned items. A broken list is an error."""
    try:
        banned = Banned.load()
    except BannedConfigError as err:
        errors.append(ScanError("banned", str(err)))
        return []
    present = banned_walk.find_present(banned, home or HOME, items)
    flagged = {e["itemId"]: e for e in present if "itemId" in e}
    for item in items:
        if item.id in flagged:
            item.note = f"BANNED ({flagged[item.id]['rule']}): reinstalled, see data/curated/30-banned.json"
    return present


def run_scan(
    scanners: dict[str, Callable[[], list[Item]]] = SCANNERS,
    progress: ScanProgress | None = None,
    full: bool = False,
    workers: int = MAX_WORKERS,
) -> dict[str, Any]:
    """Scan everything; one failing source becomes an error entry, not a crash.

    `full` re-reads every artifact instead of trusting the license memo; `workers` below
    MAX_WORKERS trades speed for memory (scan_runner.run_sources)."""
    start = time.monotonic()
    # A scan of every source is the true item count: the cap gate's snapshot gets it too,
    # fingerprinted before any source is read (cap_fingerprint).
    whole = scanners is SCANNERS
    begun, fp = time.time(), cap_fingerprint.fingerprint() if whole else ""
    state = progress or ScanProgress()
    state.begin(len(scanners))
    items, errors = run_sources(scanners, state, full, workers)
    items = fold(items)
    if whole:
        try:
            cap.save(cap.snapshot_of(items, begun, fp))
        except OSError as err:
            errors.append(ScanError("cap", f"could not save the item count: {err}"))
    apply(items, Curated.load())
    present = banned_present(items, errors)
    try:
        drop_safety.apply(items)
    except OSError as err:
        errors.append(ScanError("drop-safety", str(err)))
    return {
        "generatedAt": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "durationMs": round((time.monotonic() - start) * 1000),
        "host": socket.gethostname(),
        "items": [i.to_json() for i in items],
        "errors": [vars(e) for e in errors],
        "banned_present": present,
    }


def summary(result: dict[str, Any]) -> str:
    """Human-readable counts per verdict and per source."""
    items = result["items"]
    by_verdict = Counter(i["verdict"] for i in items)
    by_source = Counter(i["source"] for i in items)
    lines = [
        f"{len(items)} items in {result['durationMs']} ms",
        f"verdicts: {dict(by_verdict)}",
    ]
    lines.append(f"sources: {dict(by_source)}")
    lines.append(f"banned present: {len(result.get('banned_present', []))}")
    lines += [f"error {e['source']}: {e['message']}" for e in result["errors"]]
    return "\n".join(lines)


def progress_line(snapshot: dict[str, Any]) -> str:
    running = ", ".join(
        f"{r['source']} {r['done']}/{'?' if r['total'] is None else r['total']}" for r in snapshot["running"]
    )
    head = f"[{snapshot['sourcesDone']}/{snapshot['sourcesTotal']}] {snapshot['itemsFound']} items"
    return f"{head}; {running}" if running else head


def report_progress(state: ScanProgress, stop: threading.Event, stream: TextIO) -> None:
    last = ""
    while not stop.wait(PROGRESS_INTERVAL_S):
        line = progress_line(state.snapshot())
        if line != last:
            stream.write(line + "\n")
            last = line
    stream.write(progress_line(state.snapshot()) + "\n")


def main(argv: list[str]) -> int:
    """Print the scan as JSON, or a summary with --summary; --progress reports on stderr.

    Returns 2 with --strict while banned packages are present, else 0."""
    state = ScanProgress()
    stop = threading.Event()
    reporter = threading.Thread(target=report_progress, args=(state, stop, sys.stderr))
    if "--progress" in argv:
        reporter.start()
    try:
        result = run_scan(progress=state, full="--full" in argv)
    finally:
        stop.set()
        if reporter.is_alive():
            reporter.join()
    sys.stdout.write((summary(result) if "--summary" in argv else json.dumps(result)) + "\n")
    return 2 if "--strict" in argv and result["banned_present"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
