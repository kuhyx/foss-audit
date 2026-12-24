"""scan_project_deps: ~/src venvs, node_modules (npm and pnpm layouts), pins, items and removal."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from foss_audit import scan, scan_cache_pip_net, scan_cache_pip_used, scan_project_deps_registry
from foss_audit import scan_project_deps as pd
from foss_audit.banned import walk
from foss_audit.scan_cache_pip_meta import Record


@pytest.fixture
def src(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(scan_cache_pip_used, "checkouts", dict)
    monkeypatch.setattr(scan_cache_pip_net, "resolve", lambda records, _checkouts: records)
    (tmp_path / "src").mkdir()
    return tmp_path / "src"


def dist(venv: Path, name: str, version: str, lic: str = "MIT", local: bool = False) -> None:
    (venv / "pyvenv.cfg").parent.mkdir(parents=True, exist_ok=True)
    (venv / "pyvenv.cfg").write_text("home = /usr/bin\n")
    folder = venv / "lib/python3.14/site-packages" / f"{name}-{version}.dist-info"
    folder.mkdir(parents=True)
    header = f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n"
    (folder / "METADATA").write_text(header + (f"License-Expression: {lic}\n" if lic else ""))
    if local:
        (folder / "direct_url.json").write_text('{"url": "file:///x", "dir_info": {"editable": true}}')


def pkg(folder: Path, name: str, version: str, lic: str = "MIT") -> Path:
    folder.mkdir(parents=True)
    (folder / "package.json").write_text(json.dumps({"name": name, "version": version, "license": lic}))
    return folder


def test_registered_and_banned_aware() -> None:
    assert scan.SCANNERS["project-deps"] is pd.scan_project_deps
    assert "project-deps" in walk.PACKAGE_SOURCES


def test_walk_finds_envs_and_locks_within_depth(src: Path) -> None:
    dist(src / "a/.venv", "x", "1")
    dist(src / "a/tools/sub/.venv", "y", "1")
    (src / "a/node_modules").mkdir()
    (src / "a/uv.lock").write_text("")
    (src / "a/web/requirements-dev.txt").parent.mkdir()
    (src / "a/web/requirements-dev.txt").write_text("")
    (src / "a/.git/uv.lock").parent.mkdir()
    (src / "a/.git/uv.lock").write_text("")
    (src / "a/README").write_text("")
    (src / "a/b/c/d/e/uv.lock").parent.mkdir(parents=True)
    (src / "a/b/c/d/e/uv.lock").write_text("")
    dist(src / "a/.claude/worktrees/agent-1/tts/.venv", "torch", "2.5.1")
    (src / "a/.claude/worktrees/agent-1/uv.lock").write_text("")
    (src / "a/.claude/worktrees/notes.md").write_text("")
    (src / "a/sub/.claude/worktrees/agent-2/.venv").mkdir(parents=True)
    (src / "a/sub/.claude/worktrees/agent-2/.venv/pyvenv.cfg").write_text("")
    (src / ".worktrees/a/uv.lock").parent.mkdir(parents=True)
    (src / ".worktrees/a/uv.lock").write_text("")
    (src / "node_modules").mkdir()
    (src / "uv.lock").write_text("")
    tree = pd.walk(src)
    assert tree.venvs == [
        src / "a/.claude/worktrees/agent-1/tts/.venv",
        src / "a/.venv",
        src / "a/tools/sub/.venv",
    ]
    assert tree.modules == [src / "a/node_modules"]
    assert tree.locks == [src / "a/uv.lock", src / "a/web/requirements-dev.txt"]


def test_node_dirs_npm_nesting_and_pnpm_store(src: Path) -> None:
    npm = src / "n/node_modules"
    pkg(npm / "a", "a", "1")
    pkg(npm / "a/node_modules/b", "b", "1")
    pkg(npm / "@s/c", "@s/c", "1")
    (npm / "linked").symlink_to(src)
    assert sorted(name for name, _ in pd.node_dirs(npm)) == ["@s/c", "a", "b"]
    deep = npm / "a/node_modules/b"
    for _ in range(pd.NPM_NESTING):
        deep = pkg(deep / "node_modules/z", "z", "1")
    assert sum(name == "z" for name, _ in pd.node_dirs(npm)) == pd.NPM_NESTING - 1
    pnpm = src / "p/node_modules"
    real = pkg(pnpm / ".pnpm/d@1.0.0/node_modules/d", "d", "1.0.0")
    pkg(pnpm / ".pnpm/@s+e@2.0.0/node_modules/@s/e", "@s/e", "2.0.0")
    (pnpm / ".pnpm/d@1.0.0/node_modules/@s").mkdir()
    (pnpm / ".pnpm/d@1.0.0/node_modules/@s/e").symlink_to(pnpm / ".pnpm/@s+e@2.0.0/node_modules/@s/e")
    (pnpm / ".pnpm/node_modules").mkdir()
    (pnpm / "d").symlink_to(real)
    assert sorted(name for name, _ in pd.node_dirs(pnpm)) == ["@s/e", "d"]


def test_scan_items_ecosystems_pins_and_removal(src: Path) -> None:
    dist(src / "a/.venv", "torch", "2.5.1", "BSD-3-Clause")
    dist(src / "a/.venv", "nvidia-cublas-cu12", "12.4", "")
    dist(src / "a/.venv", "a", "0.1", "", local=True)
    dist(src / "b/.venv", "torch", "2.5.1", "BSD-3-Clause")
    dist(src / "b/.venv", "six", "1.16")
    (src / "a/uv.lock").write_text('[[package]]\nname = "skipped"\nversion = "1"\n')
    pkg(src / "a/web/node_modules/six", "six", "1.0.0")
    (src / "c").mkdir()
    (src / "c/requirements.txt").write_text("torch==2.4.0\nflask==3.0\n")
    (src / "e").mkdir()
    (src / "e/requirements.txt").write_text("torch==2.5.1\n")
    (src / "b/sub").mkdir()
    (src / "b/sub/requirements.txt").write_text("torch==2.5.1\n")
    (src / "d").mkdir()
    (src / "d/package-lock.json").write_text(
        json.dumps({"packages": {"node_modules/six": {"version": "2.0.0", "license": "ISC"}}})
    )
    (src / "d/Cargo.lock").write_text('[[package]]\nname = "six"\nversion = "0.1"\nsource = "registry+x"\n')
    items = {i.name: i for i in pd.scan_project_deps()}
    assert sorted(items) == ["flask", "nvidia-cublas-cu12", "six", "six [cargo]", "six [npm]", "torch"]
    torch = items["torch"]
    assert torch.version == "2.5.1, 2.4.0" and torch.requiredBy == [
        "~/src/a",
        "~/src/b",
        "~/src/c",
        "~/src/e",
    ]
    assert torch.note.startswith("pypi package; ")
    assert "pinned but not installed: remove it from ~/src/c/requirements.txt" in torch.note
    assert torch.removeCommand == (
        "uv pip uninstall --python ~/src/a/.venv torch && uv pip uninstall --python ~/src/b/.venv torch"
    )
    assert items["nvidia-cublas-cu12"].verdict == "nonfree"
    flask = items["flask"]
    assert flask.removeCommand is None and "not installed in ~/src" in flask.reason
    npm = items["six [npm]"]
    assert npm.note.startswith("npm package; ") and npm.version == "2.0.0, 1.0.0"
    assert npm.removeCommand == "rm -rf ~/src/a/web/node_modules/six"
    assert "license field of ~/src/d/package-lock.json" in npm.note
    assert items["six [cargo]"].note.startswith("cargo package; ")
    assert "skipped" not in items


def test_pinned_only_pypi_versions_take_pypis_licence(src: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """ty 1.1.0 was pinned, installed nowhere and read as 'no license'; PyPI says MIT for it."""
    asked: list[tuple[str, str, str]] = []
    local = {"mine": [src / "mine"]}
    monkeypatch.setattr(scan_cache_pip_used, "checkouts", lambda: local)

    def fake(records: list[Record], checkouts: dict[str, list[Path]]) -> list[Record]:
        assert checkouts is local
        asked.extend((r.name, r.version, r.license_from) for r in records)
        return [
            replace(
                r, license="MIT License", license_from=f"PyPI JSON https://pypi.org/pypi/ty/{r.version}/json"
            )
            if r.name == "ty" and not r.license
            else r
            if r.license
            else replace(r, license_from=f"{r.license_from}; PyPI JSON (no license)")
            for r in records
        ]

    monkeypatch.setattr(scan_cache_pip_net, "resolve", fake)
    dist(src / "a/.venv", "ty", "1.2.0", "MIT")
    (src / "s").mkdir()
    (src / "s/requirements.txt").write_text("ty==1.1.0\ngone==2\n")
    (src / "d").mkdir()
    (src / "d/package-lock.json").write_text(json.dumps({"packages": {"node_modules/x": {"version": "1"}}}))
    items = {i.name: i for i in pd.scan_project_deps()}
    pinned = [(n, v) for n, v, w in asked if w.endswith(pd.NOT_INSTALLED)]
    assert pinned == [("ty", "1.1.0"), ("gone", "2")]  # the npm pin and the installed 1.2.0 are not looked up
    ty = items["ty"]
    assert ty.verdict == "foss" and "no license" not in ty.reason
    assert ty.license == "MIT" and ty.version == "1.2.0, 1.1.0"
    gone = items["gone"]
    assert gone.verdict == "nonfree" and "PyPI JSON (no license)" in gone.reason


def test_many_install_paths_are_summarised(src: Path) -> None:
    for repo in "abcde":
        dist(src / repo / ".venv", "six", "1.0")
    six = pd.scan_project_deps()[0]
    assert "+2 more" in six.note and six.removeCommand is not None
    assert six.removeCommand.count("uv pip uninstall") == 5


def test_is_local_unreadable(tmp_path: Path) -> None:
    assert not pd.is_local(tmp_path / "missing.dist-info")


def test_pinned_only_npm_and_cargo_versions_take_their_registrys_licence(
    src: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The 2026-12-16 archive clone: 1172 pins installed nowhere read as 'no license', MIT ones
    included (@babel/compat-data 7.23.5); the npm registry and crates.io state each version's."""
    answers = {
        "https://registry.npmjs.org/@babel/compat-data/7.23.5": {"license": "MIT"},
        "https://registry.npmjs.org/old/1.0.0": {"licenses": [{"type": "MIT"}, {"type": "Apache-2.0"}]},
        "https://registry.npmjs.org/bare/2.0.0": {"name": "bare", "homepage": "https://bare.example"},
        "https://crates.io/api/v1/crates/bevy/0.12.0": {"version": {"license": "MIT OR Apache-2.0"}},
    }
    asked: list[str] = []

    def fetch(url: str) -> bytes:
        asked.append(url)
        if url not in answers:
            raise OSError("HTTP Error 404: Not Found")
        return json.dumps(answers[url]).encode()

    monkeypatch.setattr(scan_project_deps_registry, "fetch", fetch)
    (src / "web").mkdir()
    packages = {
        f"node_modules/{n}": {"version": v}
        for n, v in (("@babel/compat-data", "7.23.5"), ("old", "1.0.0"), ("bare", "2.0.0"), ("gone", "3.0.0"))
    }
    packages["node_modules/licensed"] = {"version": "1.0.0", "license": "ISC"}
    (src / "web/package-lock.json").write_text(json.dumps({"packages": packages}))
    (src / "game").mkdir()
    (src / "game/Cargo.lock").write_text(
        '[[package]]\nname = "bevy"\nversion = "0.12.0"\nsource = "registry+https://github.com/rust-lang/crates.io-index"\n'
    )
    items = {i.name: i for i in pd.scan_project_deps()}
    assert sorted(asked) == sorted(
        [*answers, "https://registry.npmjs.org/gone/3.0.0"]
    )  # not the licensed pin
    assert (items["@babel/compat-data"].verdict, items["@babel/compat-data"].license) == ("foss", "MIT")
    assert items["old"].verdict == "foss" and items["old"].license == "(MIT OR Apache-2.0)"
    assert items["bevy"].verdict == "foss" and items["bevy"].license == "MIT OR Apache-2.0"
    assert "registry.npmjs.org/@babel/compat-data/7.23.5" in items["@babel/compat-data"].note
    assert items["bare"].verdict == "nonfree" and "bare/2.0.0 (no license)" in items["bare"].reason
    assert items["gone"].verdict == "nonfree" and "lookup failed: HTTP Error 404" in items["gone"].reason
    assert items["licensed"].verdict == "foss"
    assert {n: i.url for n, i in items.items()} == {
        "@babel/compat-data": "https://www.npmjs.com/package/@babel/compat-data",
        "old": "https://www.npmjs.com/package/old",
        "bare": "https://bare.example",
        "bevy": "https://crates.io/crates/bevy",
        "gone": None,
        "licensed": None,
    }
