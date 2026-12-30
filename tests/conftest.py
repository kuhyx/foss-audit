"""Keep own_license away from the real ~/src (every test gets an empty fake home),
and upstream_license away from the network and the real cache."""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
from server_helpers import FakeScan, Serve

from foss_audit import memo, own_license, progress, remove_run, server, upstream_git, upstream_license

MIT = "MIT License\n\nPermission is hereby granted, free of charge, to any person...\n"


def make_repo(
    path: Path, remote: str | None = "https://github.com/kuhyx/x.git", license_text: str | None = MIT
) -> Path:
    """A fake checkout: .git/config with an origin remote (none when `remote` is
    None, a local-only repo), plus a LICENSE."""
    (path / ".git").mkdir(parents=True)
    config = "[core]\n\tbare = false\n" if remote is None else f'[remote "origin"]\n\turl = {remote}\n'
    (path / ".git/config").write_text(config)
    if license_text is not None:
        (path / "LICENSE").write_text(license_text)
    return path


@pytest.fixture(autouse=True)
def fake_repo_roots(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    # pre-commit exports GIT_DIR/GIT_INDEX_FILE; left in place, the tests' git
    # calls hit the real repo (in a worktree this once set core.bare=true).
    for var in [v for v in os.environ if v.startswith("GIT_")]:
        monkeypatch.delenv(var)
    monkeypatch.setattr(own_license, "HOME", tmp_path)
    monkeypatch.setattr(own_license, "REPO_ROOTS", (tmp_path / "src",))
    monkeypatch.setattr(own_license, "EXTRA_REPOS", (tmp_path / ".claude",))
    own_license.kuhy_repos.cache_clear()
    own_license.tracked_by_name.cache_clear()
    own_license.tracked_by_size.cache_clear()
    yield tmp_path
    own_license.kuhy_repos.cache_clear()
    own_license.tracked_by_name.cache_clear()
    own_license.tracked_by_size.cache_clear()


@pytest.fixture(autouse=True)
def upstream_offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No test reads the real upstream-license cache or reaches a real git remote:
    git may only fetch file:// repos, so a stray network lookup fails at once."""
    monkeypatch.setattr(upstream_license, "CACHE_FILE", tmp_path / "upstream-cache/upstream-license.json")
    monkeypatch.setitem(upstream_git.ENV, "GIT_ALLOW_PROTOCOL", "file")


@pytest.fixture(autouse=True)
def no_real_projects(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove commands are planned from ~/src projects: every cache scanner (and
    repo-blob) looks under the test's own (empty unless the test fills it) src dir instead."""
    from foss_audit import (
        scan_cache_cargo,
        scan_cache_js,
        scan_cache_npm,
        scan_cache_pip,
        scan_cache_pub,
        scan_project_deps,
        scan_repo_blob,
    )

    for module in (
        scan_cache_cargo,
        scan_cache_js,
        scan_cache_npm,
        scan_cache_pip,
        scan_cache_pub,
        scan_project_deps,
    ):
        monkeypatch.setattr(module, "SRC", tmp_path / "src")
    monkeypatch.setattr(scan_project_deps, "HOME", tmp_path)
    monkeypatch.setattr(scan_repo_blob, "HOME", tmp_path)


def _no_pub_dev(url: str) -> bytes:
    raise OSError(f"offline in tests: {url}")


@pytest.fixture(autouse=True)
def pub_dev_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """The pub global scanner never reaches pub.dev or the real HTTP cache; a test
    that wants a lookup patches scan_toolchain_pub.fetch itself."""
    from foss_audit import scan_toolchain_pub

    monkeypatch.setattr(scan_toolchain_pub, "fetch", _no_pub_dev)


@pytest.fixture(autouse=True)
def registries_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pinned-only npm/cargo versions never reach the npm registry or crates.io; a test that
    wants an answer patches scan_project_deps_registry.fetch itself."""
    from foss_audit import scan_project_deps_registry

    monkeypatch.setattr(scan_project_deps_registry, "fetch", _no_pub_dev)


@pytest.fixture(autouse=True)
def memo_off_the_machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No test reads or writes the real ~/.cache/foss-audit/memo (workers inherit the env)."""
    monkeypatch.setenv(memo.ENV_DIR, str(tmp_path / "memo-dir"))


@pytest.fixture(autouse=True)
def scan_home_off_the_machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The banned-package walk of a scan looks under an empty fake home, never the real ~/src."""
    from foss_audit import scan

    monkeypatch.setattr(scan, "HOME", tmp_path / "scan-home")


def _no_live_scan(progress: object = None) -> dict[str, object]:
    raise AssertionError("a test reached the real run_scan: stub server.run_scan")


@pytest.fixture(autouse=True)
def server_off_the_machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The API never scans this machine or writes the real ~/.cache in a test."""
    monkeypatch.setattr(server, "DEFAULT_STORE", tmp_path / "default-store/scan.json")
    monkeypatch.setattr(server, "run_scan", _no_live_scan)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeScan]:
    """A removal's rescan ends with its test: a queued one would start later and call the next test's fake.

    The rescan that runs is not waited for: on a busy disk its save takes over 10 s.
    """
    scan = FakeScan()
    monkeypatch.setattr(server, "run_scan", scan)
    yield scan
    for thread in threading.enumerate():
        if thread.name == "removal":
            thread.join(10)
    server.CACHE._again = False
    scan.release.set()


@pytest.fixture
def store(tmp_path: Path) -> Path:
    return tmp_path / "cache" / "scan.json"


@pytest.fixture
def serve(monkeypatch: pytest.MonkeyPatch) -> Iterator[Serve]:
    servers: list[ThreadingHTTPServer] = []

    def start(cache: server.ScanCache) -> str:
        monkeypatch.setattr(server, "CACHE", cache)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        servers.append(httpd)
        return f"http://127.0.0.1:{httpd.server_address[1]}"

    yield start
    for httpd in servers:
        httpd.shutdown()


@pytest.fixture(autouse=True)
def no_real_removal(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """No test ever runs a remove command: run_shell records it and fails, and the
    server's removal is a fresh one per test."""
    ran: list[str] = []

    def refuse(command: str) -> tuple[int, str]:
        ran.append(command)
        return 1, "not run in tests"

    monkeypatch.setattr(remove_run, "run_shell", refuse)
    monkeypatch.setattr(server, "REMOVAL", remove_run.Removal(on_done=server.rescan_after_removal))
    return ran


@pytest.fixture
def ticks() -> Iterator[dict[str, tuple[int, int | None]]]:
    """The last (done, total) each source's counter reported."""
    last: dict[str, tuple[int, int | None]] = {}
    progress.reset()
    progress.set_sink(lambda source, done, total: last.__setitem__(source, (done, total)))
    yield last
    progress.set_sink(None)
    progress.reset()


@pytest.fixture(autouse=True)
def cap_count(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The shims' item cap never scans this machine: a rescan counts counts[0] items and knows no
    names, the saved snapshot lives in the test's tmp dir, and pacman is never asked. The
    fingerprint of what the count is made of is the constant "fp" (test_cap_fingerprint tests it)."""
    from foss_audit import cap, cap_fingerprint, cap_request, cap_resolve

    counts = [0]
    monkeypatch.setattr(cap_fingerprint, "fingerprint", lambda: "fp")
    monkeypatch.setattr(cap, "COUNT_FILE", tmp_path / "cap-cache/item-count.json")
    monkeypatch.setattr(cap, "scan_snapshot", lambda at, fresh=False: cap.Snapshot(counts[0], at, {}))
    monkeypatch.setattr(cap_request, "pacman_closure", lambda names: names)
    monkeypatch.setattr(cap_resolve, "RESOLVERS", {})
    return counts
