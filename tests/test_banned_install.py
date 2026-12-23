"""The user-level shims, the hook shim and the settings.json entry (all under a fake home)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from foss_audit.banned import install

REPO = Path(__file__).resolve().parents[1]


def test_refuses_a_checkout_without_the_module(tmp_path: Path) -> None:
    assert "refusing" in install.run(tmp_path, base=tmp_path)[0]


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    assert install.run(REPO, dry=True, base=tmp_path)[0].startswith("dry run")
    assert list(tmp_path.iterdir()) == []


def test_install_writes_only_under_home_and_is_idempotent(tmp_path: Path) -> None:
    (tmp_path / ".claude").mkdir()
    settings = tmp_path / ".claude/settings.json"
    settings.write_text(json.dumps({"hooks": {"PreToolUse": [{"matcher": "X", "hooks": []}]}, "keep": 1}))
    install.run(REPO, base=tmp_path)
    install.run(REPO, base=tmp_path)
    data = json.loads(settings.read_text())
    entries = [e for e in data["hooks"]["PreToolUse"] if e["matcher"] == install.MATCHER]
    assert len(entries) == 1 and data["keep"] == 1
    assert (tmp_path / ".claude/hooks/banned_pretool.sh").stat().st_mode & 0o111
    for name in install.SHIMS:
        assert (tmp_path / ".local/share/foss-audit/shims" / name).stat().st_mode & 0o111
    assert (tmp_path / ".zshenv").read_text().count(install.PATH_LINE) == 1
    assert (tmp_path / ".zshrc").read_text().count(install.PATH_LINE) == 1
    service = (tmp_path / ".config/systemd/user/foss-audit-cap.service").read_text()
    assert f"PYTHONPATH={REPO}" in service and "foss_audit.cap --fresh" in service
    assert "MemoryHigh=700M" in service and "Slice=capped.slice" in service
    assert "OnUnitActiveSec=1h" in (tmp_path / ".config/systemd/user/foss-audit-cap.timer").read_text()


def script(path: Path, body: str) -> None:
    """An executable bash script at `path`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/bash\n{body}\n")
    path.chmod(0o755)


def shim_env(home: Path, *dirs: Path) -> dict[str, str]:
    """The shims first on PATH, then `dirs`, then a `uv` that knows what `requests` pulls in.

    The item cap asks uv that before pip may run. A stub answers, so no test needs uv (CI has none)
    or the network; HOME is `home`, so the count is not taken from (or saved to) this PC's own."""
    tools = home / "tools"
    script(tools / "uv", "echo requests==2.32.5; echo idna==3.11")
    path = [home / ".local/share/foss-audit/shims", *dirs, tools, "/usr/bin", "/bin"]
    return {
        **os.environ,
        "HOME": str(home),
        "PATH": os.pathsep.join(map(str, path)),
        "PYENV_ROOT": str(home / "pyenv"),
    }


def test_shim_runs_the_real_binary_and_fails_closed(tmp_path: Path) -> None:
    install.run(REPO, base=tmp_path)
    shims = tmp_path / ".local/share/foss-audit/shims"
    real = tmp_path / "real"
    script(real / "pip", 'echo REAL "$@"')
    env = shim_env(tmp_path, real)

    def pip(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(shims / "pip"), *args],
            env=env,
            cwd=tmp_path,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            check=False,
        )

    ok = pip("install", "requests")
    assert (ok.returncode, ok.stdout, ok.stderr) == (0, "REAL install requests\n", "")
    counted = json.loads((tmp_path / ".cache/foss-audit/item-count.json").read_text())
    assert {"requests", "idna"} <= set(counted["known"]["pypi"])  # the cap took the stub's answer
    refused = pip("install", "nvidia-cublas-cu12")
    assert refused.returncode == 1 and "REAL" not in refused.stdout
    assert "BANNED PACKAGE REFUSED" in refused.stderr and "onnxruntime" in refused.stderr
    fake = tmp_path / "fake-repo"
    shutil.copytree(REPO / "foss_audit", fake / "foss_audit", ignore=shutil.ignore_patterns("__pycache__"))
    (fake / "data/curated").mkdir(parents=True)
    (fake / "data/curated/30-banned.json").write_text("{ corrupt")
    install.run(fake, base=tmp_path)
    broken = pip("install", "requests")
    assert broken.returncode == 3 and "REAL" not in broken.stdout
    assert "failing closed" in broken.stderr


def test_shim_skips_pyenv_shims(tmp_path: Path) -> None:
    """pyenv's shim resolves pip back to ours: taking it as real loops forever."""
    install.run(REPO, base=tmp_path)
    shims = tmp_path / ".local/share/foss-audit/shims"
    pyenv_shims = tmp_path / "pyenv/shims"
    real = tmp_path / "real"
    script(pyenv_shims / "pip", "echo PYENV")
    script(real / "pip", 'echo REAL "$@"')
    done = subprocess.run(
        [str(shims / "pip"), "install", "requests"],
        env=shim_env(tmp_path, pyenv_shims, real),
        cwd=tmp_path,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        check=False,
    )
    assert (done.returncode, done.stdout) == (0, "REAL install requests\n")


@pytest.mark.parametrize("queue_first", [True, False])
def test_shim_and_another_wrapper_never_exec_each_other_forever(tmp_path: Path, queue_first: bool) -> None:
    """The board's build queue execs the first other pip on PATH, ours, and ours took the queue's as real."""
    install.run(REPO, base=tmp_path)
    shims, queue, real = tmp_path / ".local/share/foss-audit/shims", tmp_path / "queue", tmp_path / "real"
    script(queue / "pip", f'echo QUEUE >&2; exec {shims / "pip"} "$@"')
    script(real / "pip", 'echo REAL "$@"')
    env = shim_env(tmp_path, queue, real)

    def pip(package: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str((queue if queue_first else shims) / "pip"), "install", package],
            env=env,
            cwd=tmp_path,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            check=False,
            timeout=30,
        )

    done = pip("requests")
    assert (done.returncode, done.stdout) == (0, "REAL install requests\n")
    refused = pip("nvidia-cublas-cu12")
    assert refused.returncode == 1 and "REAL" not in refused.stdout
