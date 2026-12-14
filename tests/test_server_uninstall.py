"""POST /api/uninstall runs the served scan's commands by id; GET shows the run."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest
from server_helpers import FakeScan, Serve, get, wait_until

from foss_audit import server

ITEMS = [
    {"id": "pacman:a", "name": "a", "removeCommand": "sudo pacman -Rns a", "removeVia": ""},
    {"id": "pipx:m", "name": "m", "removeCommand": "pipx uninstall m", "removeVia": ""},
]
RESULT = {"generatedAt": "2026-01-01T00:00:00Z", "items": ITEMS, "errors": []}
PAGE = {"Content-Type": "application/json", "Origin": "http://127.0.0.1:5190"}


def post(base: str, ids: object, headers: dict[str, str] = PAGE) -> tuple[int, dict[str, object]]:
    request = urllib.request.Request(
        f"{base}/api/uninstall", data=json.dumps({"ids": ids}).encode(), method="POST", headers=headers
    )
    try:
        with urllib.request.urlopen(request) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


@pytest.fixture(autouse=True)
def release_the_scan(fake: FakeScan) -> Iterator[None]:
    yield
    fake.release.set()


@pytest.fixture
def base(store: Path, serve: Serve) -> str:
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(json.dumps(RESULT))
    cache = server.ScanCache(store=store)
    cache.start()
    return serve(cache)


def finished(base: str) -> dict[str, object]:
    wait_until(lambda: (get(f"{base}/api/uninstall")[1]["job"] or {}).get("running") is False)  # type: ignore[union-attr]
    job = get(f"{base}/api/uninstall")[1]["job"]
    assert isinstance(job, dict)
    return job


def test_no_run_yet_is_a_null_job(base: str) -> None:
    assert get(f"{base}/api/uninstall") == (200, {"job": None})


def test_runs_the_served_commands_by_id_only(base: str, no_real_removal: list[str]) -> None:
    status, body = post(base, ["pipx:m", "pacman:a", "nope:x"])
    assert status == 202
    assert body["job"]["total"] == 2  # type: ignore[index]
    job = finished(base)
    assert no_real_removal == ["sudo pacman -Rns --noconfirm a", "pipx uninstall m"]
    assert [r["id"] for r in job["results"]] == ["pacman:a", "pipx:m"]  # type: ignore[union-attr]


def test_a_finished_run_rescans(fake: FakeScan, base: str) -> None:
    fake.release.set()
    wait_until(lambda: fake.calls == 1 and not get(f"{base}/api/scan/progress")[1]["scanning"])
    post(base, ["pipx:m"])
    finished(base)
    wait_until(lambda: fake.calls == 2)


@pytest.mark.parametrize(
    "headers",
    [
        {"Content-Type": "text/plain", "Origin": "http://127.0.0.1:5190"},
        {"Content-Type": "application/x-www-form-urlencoded", "Origin": "http://localhost:5190"},
        {"Content-Type": "application/json"},
        {"Content-Type": "application/json", "Origin": "https://evil.example"},
        {"Content-Type": "application/json", "Origin": "http://127.0.0.1.evil.example:5190"},
        {"Content-Type": "application/json", "Origin": "null"},
        {"Content-Type": "application/json", "Origin": "http://localhost:5190", "Host": "evil.example:5191"},
    ],
)
def test_only_json_from_a_localhost_page_may_run(
    base: str, headers: dict[str, str], no_real_removal: list[str]
) -> None:
    status, body = post(base, ["pipx:m"], headers)
    assert status == 403 and isinstance(body["error"], str)
    assert get(f"{base}/api/uninstall")[1] == {"job": None}
    assert no_real_removal == []


def test_localhost_and_ipv6_pages_are_local() -> None:
    assert server.is_local("http://localhost:4321")
    assert server.is_local("http://[::1]:5190")
    assert server.is_local("127.0.0.1:5191")
    assert not server.is_local("")
    assert not server.is_local(None)


def test_a_second_run_waits_for_the_first(base: str, monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    gate = threading.Event()

    def slow(command: str) -> tuple[int, str]:
        assert gate.wait(5)
        return 0, command

    monkeypatch.setattr(server.REMOVAL, "_runner", slow)
    assert post(base, ["pipx:m"])[0] == 202
    assert post(base, ["pacman:a"]) == (409, {"error": "a removal is still running"})
    gate.set()
    finished(base)


def test_a_saved_scan_file_never_runs_anything(
    tmp_path: Path, serve: Serve, no_real_removal: list[str]
) -> None:
    path = tmp_path / "scan.json"
    path.write_text(json.dumps(RESULT))
    cache = server.ScanCache(scan_file=path)
    cache.start()
    status, body = post(serve(cache), ["pipx:m"])
    assert status == 409 and "saved scan file" in str(body["error"])
    assert no_real_removal == []


def test_a_bad_body_is_a_400(base: str) -> None:
    assert post(base, "pipx:m")[0] == 400
