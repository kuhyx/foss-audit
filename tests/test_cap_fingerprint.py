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
    (tmp_path / "uv/archive-v0").mkdir(parents=True)
    (tmp_path / "uv/CACHEDIR.TAG").write_text("x")
    (tmp_path / "pre-commit/repoabc").mkdir(parents=True)
    monkeypatch.setattr(
        cap_fingerprint,
        "NAME_ROOTS",
        (
            (tmp_path / "steamapps", "appmanifest_*.acf"),
            (tmp_path / "uv", "archive-v*"),
            (tmp_path / "pre-commit", "repo*"),
        ),
    )
    monkeypatch.setattr(
        cap_fingerprint, "CHILD_ROOTS", ((tmp_path / "uv", "archive-v*"), (tmp_path / "pre-commit", "repo*"))
    )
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


def test_uv_unpacking_through_a_temp_dir_changes_it_only_once_the_bucket_grows(roots: Path) -> None:
    """2026-12-20: uv makes a .tmpXXXX dir in its cache root for every unpack, the root's mtime moved
    with nearly every `uv run` and each shim call after it rescanned for 40 s."""
    uv = roots / "uv"
    before = real_fingerprint()
    (uv / ".tmpAbc").mkdir()
    bump(uv)
    assert real_fingerprint() == before
    (uv / ".tmpAbc").rename(uv / "archive-v0/pkg")  # the unpacked package lands in its bucket
    assert real_fingerprint() != before
    grown = real_fingerprint()
    (uv / "builds-v0").mkdir()  # `uv run --with X` makes its environment here and deletes it (2026-12-23)
    assert real_fingerprint() == grown
    (uv / "builds-v0/.tmpX").mkdir()
    bump(uv / "builds-v0")
    assert real_fingerprint() == grown
    (uv / "archive-v1").mkdir()  # a new uv's bucket for the packages
    assert real_fingerprint() != grown


def test_a_pre_commit_run_changes_it_only_when_a_hook_environment_is_installed(roots: Path) -> None:
    """2026-12-22: every commit through pre-commit wrote db.db and a patch file next to the `repo*` dirs, the
    root's mtime moved and the next uv call rescanned for 35-98 s while all the others waited."""
    cache = roots / "pre-commit"
    before = real_fingerprint()
    (cache / "patch1-2").write_text("x")
    (cache / "db.db").write_text("x")
    bump(cache)
    assert real_fingerprint() == before
    (cache / "repodef").mkdir()  # a new hook repo
    assert real_fingerprint() != before
    before = real_fingerprint()
    (cache / "repoabc/py_env-python3.15").mkdir()  # a new environment in one it has
    assert real_fingerprint() != before


def test_every_hook_and_uv_cache_is_stamped() -> None:
    """The real tables: a cache whose root is only named must have its children stamped."""
    for root in (cap_fingerprint.UV_CACHE, cap_fingerprint.PRE_COMMIT):
        assert root in [r for r, _ in cap_fingerprint.NAME_ROOTS]
        assert root in [r for r, _ in cap_fingerprint.CHILD_ROOTS]
