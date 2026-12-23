"""POST /api/selection keeps the ids of a big selection in a file."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from server_helpers import Serve

from foss_audit import selection_file, server

PAGE = {"Content-Type": "application/json", "Origin": "http://127.0.0.1:5190"}


def post(base: str, ids: object, headers: dict[str, str] = PAGE) -> tuple[int, dict[str, str]]:
    body = json.dumps({"ids": ids}).encode()
    request = urllib.request.Request(f"{base}/api/selection", data=body, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(request) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "selections"
    monkeypatch.setattr(selection_file, "SELECTIONS", path)
    return path


@pytest.fixture
def base(folder: Path, serve: Serve) -> str:
    return serve(server.ScanCache())


def test_keeps_the_ids_in_order_and_the_same_ids_once(base: str, folder: Path) -> None:
    status, reply = post(base, ["steam:Some Game", "pacman:ą"])
    assert status == 200
    assert Path(reply["path"]).read_text() == "steam:Some Game\npacman:ą\n"
    assert post(base, ["steam:Some Game", "pacman:ą"]) == (200, reply)
    assert post(base, ["pacman:ą"])[1] != reply
    assert len(list(folder.iterdir())) == 2


def test_only_a_localhost_page_may_write(base: str, folder: Path) -> None:
    assert post(base, ["pacman:a"], {**PAGE, "Origin": "https://evil.example"})[0] == 403
    assert not folder.exists()


def test_refuses_an_id_that_would_shift_the_lines(base: str, folder: Path) -> None:
    assert post(base, ["pacman:a\nb"]) == (400, {"error": "an id holds a line break"})
    assert not folder.exists()


def test_says_so_when_the_file_can_not_be_written(base: str, folder: Path) -> None:
    folder.write_text("in the way")
    status, reply = post(base, ["pacman:a"])
    assert status == 500 and "could not save the selection" in reply["error"]
