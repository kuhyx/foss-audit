"""The fingerprint the cap's saved count is trusted by: it moves with what is counted, not with edits."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from foss_audit import cap_fingerprint, scan_project_deps
from foss_audit.cap_fingerprint import fingerprint as real_fingerprint


@pytest.fixture
def roots(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """One package root (a cache two levels deep) and ~/src (conftest points project-deps there)."""
    cache = tmp_path / "cache"
    (cache / "pkg-a/1.0").mkdir(parents=True)
    monkeypatch.setattr(cap_fingerprint, "ROOTS", ((cache, 1), (tmp_path / "missing", 0)))
    (tmp_path / "steamapps").mkdir()
    monkeypatch.setattr(cap_fingerprint, "NAME_ROOTS", ((tmp_path / "steamapps", "appmanifest_*.acf"),))
    assert tmp_path / "src" == scan_project_deps.SRC
    (tmp_path / "src/app").mkdir(parents=True)
    return tmp_path


def bump(path: Path) -> None:
    """A new mtime, as a write a second later would leave."""
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))


def test_stable_while_nothing_changes(roots: Path) -> None:
    assert real_fingerprint() == real_fingerprint()


def test_a_package_added_to_a_root_changes_it(roots: Path) -> None:
    before = real_fingerprint()
    (roots / "cache/pkg-b").mkdir()
    assert real_fingerprint() != before
    before = real_fingerprint()
    (roots / "cache/pkg-a/2.0").mkdir()  # one level down: inside the root's depth
    assert real_fingerprint() != before
    before = real_fingerprint()
    (roots / "cache/pkg-a/2.0/deeper").mkdir()  # past the depth: not looked at
    assert real_fingerprint() == before


def test_a_cloned_or_trimmed_repo_changes_it(roots: Path) -> None:
    """The 2026-12-16 archive clone: new lockfiles under ~/src."""
    before = real_fingerprint()
    (roots / "src/archive/ARAI/arai-frontend").mkdir(parents=True)
    lock = roots / "src/archive/ARAI/arai-frontend/pnpm-lock.yaml"
    lock.write_text("lockfileVersion: '9.0'\n")
    with_clone = real_fingerprint()
    assert with_clone != before
    bump(lock)  # a lockfile edited in place
    assert real_fingerprint() != with_clone
    lock.unlink()  # trimmed again
    assert real_fingerprint() == before


def test_installs_into_envs_change_it_but_source_edits_do_not(roots: Path) -> None:
    app = roots / "src/app"
    site = app / ".venv/lib/python3.14/site-packages"
    site.mkdir(parents=True)
    (app / ".venv/pyvenv.cfg").write_text("home = /usr/bin\n")
    (app / "node_modules/.pnpm").mkdir(parents=True)
    before = real_fingerprint()
    (app / "main.py").write_text("print(1)\n")  # an editor's save
    bump(app)
    assert real_fingerprint() == before
    (site / "requests-2.0.dist-info").mkdir()
    assert real_fingerprint() != before
    before = real_fingerprint()
    (app / "node_modules/.pnpm/left-pad@1.3.0").mkdir()
    assert real_fingerprint() != before


def test_a_game_installed_changes_it_but_steam_rewriting_a_manifest_does_not(roots: Path) -> None:
    """2026-12-19: CS2 rewrote appmanifest_730.acf by a rename at every start, steamapps' mtime moved
    and every uv call rescanned for 35-60 s."""
    apps = roots / "steamapps"
    (apps / "appmanifest_730.acf").write_text("a")
    before = real_fingerprint()
    (apps / "appmanifest_730.acf.tmp").write_text("b")
    (apps / "appmanifest_730.acf.tmp").replace(apps / "appmanifest_730.acf")
    bump(apps)
    assert real_fingerprint() == before
    (apps / "appmanifest_570.acf").write_text("c")  # a game installed
    assert real_fingerprint() != before
