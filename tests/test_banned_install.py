"""The user-level shims, the hook shim and the settings.json entry (all under a fake home)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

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
    assert "MemoryHigh=240M" in service
    assert "OnUnitActiveSec=1h" in (tmp_path / ".config/systemd/user/foss-audit-cap.timer").read_text()


def test_shim_runs_the_real_binary_and_fails_closed(tmp_path: Path) -> None:
    install.run(REPO, base=tmp_path)
    shims = tmp_path / ".local/share/foss-audit/shims"
    real = tmp_path / "real"
    real.mkdir()
    (real / "pip").write_text('#!/bin/bash\necho REAL "$@"\n')
    (real / "pip").chmod(0o755)
    env = {**os.environ, "PATH": f"{shims}:{real}:/usr/bin:/bin"}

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
    for folder, body in ((pyenv_shims, "echo PYENV"), (real, 'echo REAL "$@"')):
        folder.mkdir(parents=True)
        (folder / "pip").write_text(f"#!/bin/bash\n{body}\n")
        (folder / "pip").chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{shims}:{pyenv_shims}:{real}:/usr/bin:/bin",
        "PYENV_ROOT": str(tmp_path / "pyenv"),
    }
    done = subprocess.run(
        [str(shims / "pip"), "install", "requests"],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        check=False,
    )
    assert (done.returncode, done.stdout) == (0, "REAL install requests\n")
