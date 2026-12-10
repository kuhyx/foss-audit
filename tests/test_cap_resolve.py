"""What new package names pull in (cap_resolve): the real tools, faked at the subprocess/network seam."""

from __future__ import annotations

import io
import json
import platform
import subprocess
import tarfile
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from foss_audit import cap_resolve

Run = list[tuple[list[str], Any, str]]


@pytest.fixture
def ran(monkeypatch: pytest.MonkeyPatch) -> Run:
    """Every resolver call recorded; each tool found at /bin/<name>."""
    calls: Run = []
    monkeypatch.setattr(cap_resolve, "real_tool", lambda name: f"/bin/{name}")
    monkeypatch.setattr(cap_resolve, "TIMEOUT_S", 5)
    calls.clear()
    return calls


def answer(
    monkeypatch: pytest.MonkeyPatch, calls: Run, out: str | None, write: dict[str, str] | None = None
) -> None:
    def run(argv: list[str], cwd: str | Path | None = None, stdin: str = "") -> str | None:
        calls.append((argv, cwd, stdin))
        for name, text in (write or {}).items():
            Path(str(cwd), name).write_text(text)
        return out

    monkeypatch.setattr(cap_resolve, "run", run)


def test_real_tool_skips_the_shim_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shims, pyenv, real = tmp_path / "shims", tmp_path / "pyenv", tmp_path / "bin"
    for d in (shims, pyenv, real):
        d.mkdir()
        (d / "npm").write_text("#!/bin/sh\n")
        (d / "npm").chmod(0o755)
    monkeypatch.setattr(cap_resolve, "SHIM_DIR", shims)
    monkeypatch.setattr(cap_resolve, "PYENV_SHIMS", pyenv)
    monkeypatch.setenv("PATH", f"{shims}::{pyenv}:{real}")
    assert cap_resolve.real_tool("npm") == str(real / "npm")
    monkeypatch.setenv("PATH", f"{shims}:{pyenv}")
    assert cap_resolve.real_tool("npm") is None


def test_run_gives_stdout_only_on_success(monkeypatch: pytest.MonkeyPatch) -> None:
    assert cap_resolve.run(["sh", "-c", "cat; echo x"], stdin="in ") == "in x\n"
    assert cap_resolve.run(["sh", "-c", "echo x; exit 3"]) is None
    assert cap_resolve.run(["/nonexistent/tool"]) is None

    def slow(*_: object, **__: object) -> None:
        raise subprocess.TimeoutExpired("x", 1)

    monkeypatch.setattr(subprocess, "run", slow)
    assert cap_resolve.run(["true"]) is None


def test_pypi_reads_uv_pip_compile(monkeypatch: pytest.MonkeyPatch, ran: Run) -> None:
    answer(monkeypatch, ran, "flask==3.1.3\n# note\n\nwerkzeug==3.1.9 ; python_version > '3'\nclick==8\n")
    assert cap_resolve.pypi(["flask", "click"]) == ["flask", "werkzeug", "click"]
    assert ran == [
        (["/bin/uv", "pip", "compile", "-", "--no-header", "--no-annotate", "--quiet"], None, "flask\nclick")
    ]
    answer(monkeypatch, ran, "")
    assert cap_resolve.pypi(["x"]) is None
    answer(monkeypatch, ran, None)
    assert cap_resolve.pypi(["x"]) is None
    monkeypatch.setattr(cap_resolve, "real_tool", lambda name: None)
    assert cap_resolve.pypi(["x"]) is None


@pytest.mark.parametrize(
    ("wanted", "ok"),
    [(None, True), ([], True), (["linux"], True), (["darwin"], False), (["!win32"], True),
     (["!linux"], False), (["!win32", "darwin"], False)],
)  # fmt: skip
def test_fits_follows_npm_os_rules(wanted: list[str] | None, ok: bool) -> None:
    assert cap_resolve.fits(wanted, "linux") is ok


LOCK = {
    "packages": {
        "": {"name": "foss-audit-probe"},
        "node_modules/vite": {"version": "7"},
        "node_modules/@rolldown/binding-darwin-arm64": {"os": ["darwin"], "cpu": ["arm64"]},
        "node_modules/@rolldown/binding-linux-x64-gnu": {"os": ["linux"], "cpu": ["x64"], "libc": ["glibc"]},
        "node_modules/@rolldown/binding-linux-x64-musl": {"os": ["linux"], "cpu": ["x64"], "libc": ["musl"]},
        "node_modules/a/node_modules/b": {},
        "node_modules/alias": {"name": "real-name"},
        "node_modules/odd": "not a dict",
    }
}


def test_npm_lock_names_keep_what_this_machine_installs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(platform, "libc_ver", lambda: ("glibc", "2.40"))
    glibc = cap_resolve.npm_lock_names(LOCK)
    assert glibc == ["vite", "@rolldown/binding-linux-x64-gnu", "b", "real-name"]
    monkeypatch.setattr(platform, "libc_ver", lambda: ("", ""))
    assert "@rolldown/binding-linux-x64-musl" in cap_resolve.npm_lock_names(LOCK)
    assert cap_resolve.npm_lock_names({}) == []


def test_npm_locks_an_empty_probe(monkeypatch: pytest.MonkeyPatch, ran: Run) -> None:
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(platform, "libc_ver", lambda: ("glibc", "2.40"))
    seen: dict[str, Any] = {}

    def run(argv: list[str], cwd: str | Path | None = None, stdin: str = "") -> str:
        seen.update(json.loads(Path(str(cwd), "package.json").read_text()), argv=argv)
        Path(str(cwd), "package-lock.json").write_text(json.dumps(LOCK))
        return ""

    monkeypatch.setattr(cap_resolve, "run", run)
    assert cap_resolve.npm(["vite"]) == ["vite", "@rolldown/binding-linux-x64-gnu", "b", "real-name"]
    assert seen["dependencies"] == {"vite": "latest"} and "--package-lock-only" in seen["argv"]
    assert "--ignore-scripts" in seen["argv"] and seen["argv"][:2] == ["/bin/npm", "install"]
    answer(monkeypatch, ran, "")  # succeeds but writes no lock
    assert cap_resolve.npm(["vite"]) is None
    answer(monkeypatch, ran, None)
    assert cap_resolve.npm(["vite"]) is None
    monkeypatch.setattr(cap_resolve, "real_tool", lambda name: None)
    assert cap_resolve.npm(["vite"]) is None


def crate(name: str, version: str) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        body = b'[package]\nname = "x"\n'
        info = tarfile.TarInfo(f"{name}-{version}/Cargo.toml")
        info.size = len(body)
        tar.addfile(info, io.BytesIO(body))
    return buf.getvalue()


def test_fetch_sends_a_user_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[Any] = []

    class Reply(io.BytesIO):
        def __enter__(self) -> Reply:
            return self

    def urlopen(req: Any, timeout: float) -> Reply:
        sent.append((req.full_url, req.get_header("User-agent"), timeout))
        return Reply(b"ok")

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert cap_resolve.fetch("https://x/y") == b"ok"
    assert sent == [("https://x/y", cap_resolve.AGENT["User-Agent"], cap_resolve.TIMEOUT_S)]


def serve_crates(monkeypatch: pytest.MonkeyPatch, crates: dict[str, tuple[str, str | None, bytes]]) -> None:
    def fetch(url: str) -> bytes:
        for name, (stable, newest, data) in crates.items():
            if url == f"{cap_resolve.CRATES}/{name}":
                return json.dumps(
                    {"crate": {"name": name, "max_stable_version": newest, "max_version": stable}}
                ).encode()
            if url.startswith(f"{cap_resolve.CRATE_FILES}/{name}/"):
                return data
        raise OSError(url)

    monkeypatch.setattr(cap_resolve, "fetch", fetch)


def test_cargo_trees_each_crates_newest_source(monkeypatch: pytest.MonkeyPatch, ran: Run) -> None:
    serve_crates(monkeypatch, {"ripgrep": ("15.0.0", "16.0.0", crate("ripgrep", "16.0.0")),
                               "pre": ("0.1.0-rc", None, crate("pre", "0.1.0-rc"))})  # fmt: skip
    roots: list[bool] = []

    def run(argv: list[str], cwd: str | Path | None = None, stdin: str = "") -> str:
        roots.append(Path(str(cwd), "Cargo.toml").is_file())
        ran.append((argv, Path(str(cwd)).name, stdin))
        return "ripgrep v16.0.0 (/tmp/x)\nmemchr v2.7.4\n\n"

    monkeypatch.setattr(cap_resolve, "run", run)
    assert cap_resolve.cargo(["ripgrep", "pre"]) == ["ripgrep", "memchr", "ripgrep", "memchr"]
    assert [r[1] for r in ran] == ["ripgrep-16.0.0", "pre-0.1.0-rc"] and roots == [True, True]
    assert ran[0][0] == [
        "/bin/cargo",
        "tree",
        "-e",
        "normal,build",
        "--prefix",
        "none",
        "-f",
        "{p}",
        "--quiet",
    ]


def test_cargo_fails_whole_on_any_crate(monkeypatch: pytest.MonkeyPatch, ran: Run) -> None:
    serve_crates(
        monkeypatch, {"ok": ("1.0.0", "1.0.0", crate("ok", "1.0.0")), "bad": ("1.0.0", "1.0.0", b"junk")}
    )
    answer(monkeypatch, ran, "ok v1.0.0\n")
    assert cap_resolve.cargo(["ok", "missing"]) is None  # 404 from crates.io
    assert cap_resolve.cargo(["bad"]) is None  # not a tarball
    answer(monkeypatch, ran, None)
    assert cap_resolve.cargo(["ok"]) is None  # cargo tree failed
    monkeypatch.setattr(cap_resolve, "real_tool", lambda name: None)
    assert cap_resolve.cargo(["ok"]) is None


def test_closure_adds_the_deps_or_keeps_the_names(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        cap_resolve, "RESOLVERS", {"pypi": lambda names: [*names, "dep", "flask"], "npm": lambda _: None}
    )
    assert cap_resolve.closure("pypi", ["flask"]) == ["flask", "dep"]
    assert cap_resolve.closure("npm", ["vite"]) == ["vite"]  # resolver failed
    assert cap_resolve.closure("pacman", ["zsh"]) == ["zsh"]  # pacman's names are widened already
