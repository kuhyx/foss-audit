"""run.sh while the background service is up: open it, never stop it or fail on its ports."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


def stub(bin_dir: Path, name: str, body: str) -> None:
    path = bin_dir / name
    path.write_text(f"#!/bin/bash\n{body}\n")
    path.chmod(0o755)


def run(
    tmp_path: Path, state: str, *args: str, curl: str = "exit 0"
) -> tuple[subprocess.CompletedProcess[str], Path]:
    """run.sh with systemctl reporting `state`; the log lists every URL the browser got."""
    opened = tmp_path / "opened"
    stub(tmp_path, "systemctl", f"echo {state}")
    stub(tmp_path, "curl", curl)
    stub(tmp_path, "xdg-open", f'echo "$1" >>"{opened}"')
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"}
    done = subprocess.run(
        [str(REPO / "run.sh"), *args], env=env, capture_output=True, text=True, timeout=30, check=False
    )
    return done, opened


def wait_opened(opened: Path) -> str:
    """The browser is started in the background, so its log can trail run.sh's exit."""
    for _ in range(50):
        if opened.exists() and opened.read_text():
            break
        time.sleep(0.05)
    return opened.read_text()


def test_opens_the_running_service(tmp_path: Path) -> None:
    done, opened = run(tmp_path, "active")
    assert done.returncode == 0, done.stderr
    assert wait_opened(opened) == "http://127.0.0.1:5190/\n"
    assert "Installing dependencies" not in done.stdout


def test_waits_for_a_service_that_is_still_starting(tmp_path: Path) -> None:
    tries = tmp_path / "tries"
    curl = f'echo x >>"{tries}"; (( $(wc -l <"{tries}") >= 3 ))'
    done, opened = run(tmp_path, "activating", curl=curl)
    assert done.returncode == 0, done.stderr
    assert len(tries.read_text().splitlines()) == 3
    assert wait_opened(opened) == "http://127.0.0.1:5190/\n"


def test_no_open_leaves_the_browser_alone(tmp_path: Path) -> None:
    done, opened = run(tmp_path, "active", "--no-open")
    assert done.returncode == 0, done.stderr
    time.sleep(0.2)
    assert not opened.exists()


@pytest.mark.parametrize(
    "args", [("--scan-file", "fixtures/e2e_scan.json"), ("--port", "5999"), ("--api-port", "5999")]
)
def test_a_request_the_service_cannot_meet_says_what_to_do(tmp_path: Path, args: tuple[str, str]) -> None:
    value = str(REPO / args[1]) if args[0] == "--scan-file" else args[1]
    done, opened = run(tmp_path, "active", args[0], value)
    assert done.returncode == 1
    assert "systemctl --user stop foss-audit.service" in done.stderr
    assert not opened.exists()


@pytest.mark.parametrize(
    ("state", "settings"),
    [
        ("inactive", ""),
        ("failed", ""),
        ("active", "PORT=5999 API_PORT=5998"),
        ("active", "BUILD_MODE=prebuilt"),
    ],
)
def test_otherwise_run_sh_starts_as_usual(tmp_path: Path, state: str, settings: str) -> None:
    stub(tmp_path, "systemctl", f"echo {state}")
    script = (
        "PORT=5190 API_PORT=5191 BUILD_MODE=serve SCAN_FILE=''; die() { exit 9; }; wait_for() { :; }; "
        f". '{REPO}/scripts/lib/running.sh'; {settings or ':'}; service_running"
    )
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"}
    done = subprocess.run(
        ["bash", "-c", script], env=env, capture_output=True, text=True, timeout=10, check=False
    )
    assert (done.returncode, done.stdout) == (1, "")
