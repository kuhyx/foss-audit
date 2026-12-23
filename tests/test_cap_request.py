"""What a call fetches (cap_request, cap_npm_cargo) and which names the scan already counts (cap_known)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from foss_audit import cap_known, cap_npm_cargo, cap_request
from foss_audit.cap_request import Want
from foss_audit.cap_request import pacman_closure as real_pacman_closure
from foss_audit.model import Item


def test_keys_match_spellings_within_an_ecosystem() -> None:
    assert cap_known.key("pypi", "Foo_Bar.baz") == "foo-bar-baz"
    assert cap_known.key("cargo", "serde_json") == "serde-json"
    assert cap_known.key("npm", "left-pad [npm]") == "left-pad"
    assert cap_known.key("pacman", "Zsh") == "zsh"


def test_known_groups_counted_names_by_ecosystem() -> None:
    items = [
        Item(name="zsh", source="pacman", verdict="foss"),
        Item(name="yay-git", source="aur", verdict="foss"),
        Item(name="Requests", source="pip-cache", verdict="foss"),
        Item(name="serde [cargo]", source="project-deps", verdict="foss", note="cargo package; x"),
        Item(name="lone", source="project-deps", verdict="foss"),
        Item(name="alpine", source="docker", verdict="foss"),
    ]
    assert cap_known.known(items) == {"cargo": ["serde"], "pacman": ["yay-git", "zsh"], "pypi": ["requests"]}


@pytest.mark.parametrize(
    ("spec", "name"),
    [
        ("left-pad", "left-pad"),
        ("left-pad@^1.2", "left-pad"),
        ("@types/node@20", "@types/node"),
        ("@types/node", "@types/node"),
        ("@bad", None),
        ("./local", None),
        ("git+https://x/y.git", None),
        ("file:../x", None),
        ("pkg.tgz", None),
        ("@", None),
    ],
)
def test_npm_name(spec: str, name: str | None) -> None:
    assert cap_npm_cargo.npm_name(spec) == name


def node_project(root: Path) -> Path:
    root.mkdir(parents=True)
    (root / "package.json").write_text(
        json.dumps({"dependencies": {"a": "1"}, "devDependencies": {"b": "1"}})
    )
    lock = {"lockfileVersion": 3, "packages": {"": {}, "node_modules/c": {"version": "1.0.0"}}}
    (root / "package-lock.json").write_text(json.dumps(lock))
    (root / "src").mkdir()
    return root


def names(want: Want | None) -> list[str] | None:
    return None if want is None else sorted(want.names)


def test_npm_like_calls(tmp_path: Path) -> None:
    root = str(node_project(tmp_path / "app") / "src")
    wants = cap_npm_cargo.npm_wants
    typed = wants("npm", ["install", "x@1", "@s/y@^2", "./z"], root)
    assert typed == Want("npm", ("x", "@s/y")) and typed is not None
    assert typed.specs == {"x": "x@1", "@s/y": "@s/y@^2"} and not typed.locked
    assert names(wants("npm", ["--prefix", "p", "i", "x"], root)) == ["x"]
    ci = wants("npm", ["ci"], root)
    assert (
        names(ci) == ["a", "b", "c"] and ci is not None and ci.locked == {"a", "b", "c"}
    )  # a lockfile pins all
    assert names(wants("yarn", ["--frozen-lockfile"], root)) == ["a", "b", "c"]
    (Path(root).parent / "package-lock.json").unlink()
    loose = wants("npm", ["install"], root)
    assert names(loose) == ["a", "b"] and loose is not None and not loose.locked  # no lock: resolve them
    assert wants("npm", ["install"], str(tmp_path)) is None  # no package.json above: nothing known
    assert names(wants("npx", ["prettier", "--write", "."], root)) == ["prettier"]
    assert names(wants("npx", ["-p", "typescript", "tsc"], root)) == ["typescript"]
    assert names(wants("npm", ["exec", "--package=cowsay", "cowsay", "hi"], root)) == ["cowsay"]
    assert names(wants("pnpm", ["dlx", "create-vite"], root)) == ["create-vite"]
    assert wants("bunx", [], root) is None
    assert wants("npm", ["run", "build"], root) is None
    assert wants("pnpm", [], root) is None


def test_manifest_keys_tolerates_broken_files(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text("{")
    assert cap_npm_cargo.manifest_keys(tmp_path / "package.json", cap_npm_cargo.NPM_DEPS) == []
    assert cap_npm_cargo.manifest_keys(tmp_path / "none.toml", cap_npm_cargo.CARGO_DEPS) == []


def test_cargo_calls(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    crate = ws / "crates/app"
    crate.mkdir(parents=True)
    (crate / "Cargo.toml").write_text(
        '[dependencies]\nserde = "1"\n[target.x86_64-unknown-linux-gnu.dependencies]\nlibc = "0.2"\n'
    )
    (ws / "Cargo.toml").write_text('[workspace]\nmembers = ["crates/app"]\n')
    (ws / "Cargo.lock").write_text(
        'version = 3\n[[package]]\nname = "itoa"\nversion = "1.0.0"\n'
        'source = "registry+https://github.com/rust-lang/crates.io-index"\n'
    )
    wants = cap_npm_cargo.cargo_wants
    build = wants(["+nightly", "build", "--release"], str(crate))
    assert names(build) == ["itoa", "libc", "serde"] and build is not None and "serde" in build.locked
    manifest = ["run", "--manifest-path", "crates/app/Cargo.toml"]
    assert names(wants(manifest, str(ws))) == ["itoa", "libc", "serde"]
    install = wants(
        ["install", "ripgrep@14", "fd-find", "-F", "pcre2", "--no-default-features"], str(tmp_path)
    )
    assert install == Want("cargo", ("ripgrep", "fd-find")) and install is not None
    assert install.specs == {"ripgrep": "ripgrep@14", "fd-find": "fd-find"}
    assert install.flags == ("--features=pcre2", "--no-default-features")
    exact = wants(["install", "--version", "14.1.0", "ripgrep"], str(tmp_path))
    assert exact is not None and exact.specs == {"ripgrep": "ripgrep@=14.1.0"}  # install: exactly that one
    added = wants(["add", "serde@1.0.2", "serde_json"], str(tmp_path))
    assert added is not None and added.specs == {"serde": "serde@1.0.2", "serde-json": "serde_json"}  # add: ^
    assert wants(["install", "--git", "https://x/y"], str(tmp_path)) is None
    unlocked = wants(["build"], str(tmp_path))
    assert unlocked == Want("cargo", ()) and unlocked is not None and not unlocked.locked
    assert wants(["clean"], str(tmp_path)) is None
    assert wants(["--version"], str(tmp_path)) is None


def fake_pacman(tmp_path: Path, script: str) -> str:
    path = tmp_path / "pacman"
    path.write_text(f"#!/bin/sh\n{script}\n")
    path.chmod(0o755)
    return str(path)


def test_pacman_closure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cap_request, "PACMAN", fake_pacman(tmp_path, 'echo "dep1\nfirefox"'))
    assert real_pacman_closure(["firefox"]) == ["dep1", "firefox"]
    monkeypatch.setattr(cap_request, "PACMAN", fake_pacman(tmp_path, "exit 1"))
    assert real_pacman_closure(["aur-only"]) == ["aur-only"]
    monkeypatch.setattr(cap_request, "PACMAN", str(tmp_path / "missing"))
    assert real_pacman_closure(["x"]) == ["x"]

    def slow(*_: object, **__: object) -> None:
        raise subprocess.TimeoutExpired("pacman", 60)

    monkeypatch.setattr(cap_request.subprocess, "run", slow)
    assert real_pacman_closure(["x"]) == ["x"]


def test_wanted_dispatches_by_manager(tmp_path: Path) -> None:
    cwd = os.getcwd()
    assert cap_request.wanted("pip", ["install", "--dry-run", "flask"], cwd) is None
    assert cap_request.wanted("npm", ["i", "--dry-run=true", "x"], cwd) is None
    assert cap_request.wanted("pip", ["install", "Flask"], cwd) == Want("pypi", ("Flask",))
    assert cap_request.wanted("pip", ["list"], cwd) is None
    assert cap_request.wanted("yay", ["-S", "foo"], cwd) == Want("pacman", ("foo",))  # pacman absent in tests
    assert cap_request.wanted("pacman", ["-Qi", "foo"], cwd) is None
    assert cap_request.wanted("npm", ["i", "x"], cwd) == Want("npm", ("x",))
    assert cap_request.wanted("npm", ["test"], cwd) is None
    assert cap_request.wanted("cargo", ["add", "serde"], cwd) == Want("cargo", ("serde",))
    assert cap_request.wanted("cargo", ["clean"], cwd) is None
    assert cap_request.wanted("go", ["get", "x"], cwd) is None


def test_pypi_want_keeps_specs_python_indexes_and_lock_pins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PIP_INDEX_URL", raising=False)
    monkeypatch.delenv("PIP_EXTRA_INDEX_URL", raising=False)
    cwd = str(tmp_path)
    (tmp_path / "req.txt").write_text("Django>=5  # web\n-r more.txt\n")
    (tmp_path / "more.txt").write_text("flask[async]==3.1\n")
    pip = cap_request.wanted(
        "pip", ["install", "'requests[socks]>=2'", "-r", "req.txt", "-i", "https://idx"], cwd
    )
    assert pip is not None and pip.names == ("requests", "Django", "flask")
    assert pip.specs == {
        "requests": "requests[socks]>=2",
        "django": "Django>=5",
        "flask": "flask[async]==3.1",
    }
    assert pip.flags == ("--extra-index-url", "https://idx") and not pip.locked
    monkeypatch.setenv("PIP_INDEX_URL", "https://main")
    monkeypatch.setenv("PIP_EXTRA_INDEX_URL", "https://a https://b")
    env = cap_request.wanted("pip", ["install", "x"], cwd)
    assert env is not None
    assert env.flags == (
        "--index-url",
        "https://main",
        "--extra-index-url",
        "https://a",
        "--extra-index-url",
        "https://b",
    )
    uvx = cap_request.wanted("uvx", ["-p", "3.12", "ruff"], cwd)
    assert uvx is not None and uvx.flags == ("--python", "3.12")
    pipx = cap_request.wanted("pipx", ["install", "--python=python3.11", "black", "--python"], cwd)
    assert pipx is not None and pipx.flags == ("--python", "python3.11", "--python", "")
    torch = cap_request.wanted("uv", ["pip", "install", "--torch-backend", "cpu", "torch"], cwd)
    assert torch is not None and torch.flags == ("--torch-backend", "cpu")
    (tmp_path / "pyproject.toml").write_text('[project]\nname="p"\ndependencies=["httpx"]\n')
    (tmp_path / "uv.lock").write_text(
        'version = 1\n[[package]]\nname = "anyio"\n[[package]]\nname = "httpx"\n'
    )
    sync = cap_request.wanted("uv", ["sync"], cwd)
    assert (
        sync is not None and sync.names == ("httpx", "anyio", "httpx") and sync.locked == {"anyio", "httpx"}
    )
    (tmp_path / "uv.lock").write_text("not toml [")
    assert cap_request.wanted("uv", ["sync"], cwd) == Want("pypi", ("httpx",))


def test_a_project_call_leaves_out_lock_names_the_scan_never_counts(tmp_path: Path) -> None:
    """2026-12-23: the project itself and its Windows pins looked new to each `uv run`, so each one scanned."""
    (tmp_path / "pyproject.toml").write_text(
        """[project]\nname="app"\ndependencies=["mcp", "side-lib", "pywin32; sys_platform == 'win32'"]\n"""
    )
    (tmp_path / "uv.lock").write_text(
        """version = 1
[[package]]
name = "app"
source = { virtual = "." }
dependencies = [{ name = "mcp" }, { name = "side-lib" }]
[[package]]
name = "mcp"
version = "1.0"
source = { registry = "https://pypi.org/simple" }
dependencies = [{ name = "pywin32", marker = "sys_platform == 'win32'" }]
[[package]]
name = "pywin32"
version = "311"
source = { registry = "https://pypi.org/simple" }
[[package]]
name = "side_lib"
source = { editable = "../side" }
"""
    )
    run = cap_request.wanted("uv", ["run", "--with", "pywin32", "python"], str(tmp_path))
    assert run is not None
    assert run.names == ("pywin32", "mcp", "mcp")  # typed: it counts whatever the lock says
    run = cap_request.wanted("uv", ["run", "python"], str(tmp_path))
    assert run is not None
    assert run.names == ("mcp", "mcp")
