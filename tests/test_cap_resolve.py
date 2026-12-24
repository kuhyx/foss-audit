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


def test_real_tool_skips_the_build_queue_shims(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its npm wrapper execs our shim, which checks again: 1450 stacked checkers on 2026-12-24."""
    queue, real = tmp_path / "board/shims", tmp_path / "bin"
    for d in (queue, real):
        d.mkdir(parents=True)
        (d / "npm").write_text("#!/bin/sh\n")
        (d / "npm").chmod(0o755)
    (tmp_path / "board/buildlock.sh").write_text("")
    monkeypatch.setenv("PATH", f"{queue}:{real}")
    assert cap_resolve.real_tool("npm") == str(real / "npm")


def test_a_resolver_inside_a_resolver_run_gives_up(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(cap_resolve.NESTED, raising=False)
    assert cap_resolve.run(["sh", "-c", f"echo ${cap_resolve.NESTED}"]) == "1\n"
    monkeypatch.setenv(cap_resolve.NESTED, "1")
    assert cap_resolve.run(["echo", "x"]) is None


def test_run_gives_stdout_only_on_success(monkeypatch: pytest.MonkeyPatch) -> None:
    assert cap_resolve.run(["sh", "-c", "cat; echo x"], stdin="in ") == "in x\n"
    assert cap_resolve.run(["sh", "-c", "echo x; exit 3"]) is None
    assert cap_resolve.run(["/nonexistent/tool"]) is None

    def slow(*_: object, **__: object) -> None:
        raise subprocess.TimeoutExpired("x", 1)

    monkeypatch.setattr(subprocess, "run", slow)
    assert cap_resolve.run(["true"]) is None


def test_pypi_reads_uv_pip_compile_online_then_from_its_cache(
    monkeypatch: pytest.MonkeyPatch, ran: Run
) -> None:
    answer(monkeypatch, ran, "flask==3.1.3\n# note\n\nwerkzeug==3.1.9 ; python_version > '3'\nclick==8\n")
    assert cap_resolve.pypi(["flask[async]>=3", "click"], ("--python", "3.12")) == [
        "flask",
        "werkzeug",
        "click",
    ]
    base = ["/bin/uv", "pip", "compile", "-", "--no-header", "--no-annotate", "--quiet", "--python", "3.12"]
    assert ran == [(base, None, "flask[async]>=3\nclick")]
    outs = iter([None, "six==1\n"])

    def offline_only(argv: list[str], cwd: str | Path | None = None, stdin: str = "") -> str | None:
        ran.append((argv, cwd, stdin))
        return next(outs)

    monkeypatch.setattr(cap_resolve, "run", offline_only)
    assert cap_resolve.pypi(["six"], ()) == ["six"] and ran[-1][0][-1] == "--offline"
    answer(monkeypatch, ran, "")
    assert cap_resolve.pypi(["x"], ()) is None
    answer(monkeypatch, ran, None)
    assert cap_resolve.pypi(["x"], ()) is None and ran[-1][0][-1] == "--offline"
    monkeypatch.setattr(cap_resolve, "real_tool", lambda name: None)
    assert cap_resolve.pypi(["x"], ()) is None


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
    seen: list[Any] = []

    def run(argv: list[str], cwd: str | Path | None = None, stdin: str = "") -> str | None:
        seen.append((json.loads(Path(str(cwd), "package.json").read_text())["dependencies"], argv))
        if "--offline" not in argv:
            return None  # no network
        Path(str(cwd), "package-lock.json").write_text(json.dumps(LOCK))
        return ""

    monkeypatch.setattr(cap_resolve, "run", run)
    assert cap_resolve.npm(["vite@^7", "@s/x"], ()) == [
        "vite",
        "@rolldown/binding-linux-x64-gnu",
        "b",
        "real-name",
    ]
    assert seen[0][0] == {"vite": "^7", "@s/x": "latest"} and "--package-lock-only" in seen[0][1]
    assert "--ignore-scripts" in seen[0][1] and seen[0][1][:2] == ["/bin/npm", "install"]
    assert [a[-1] for _, a in seen] == ["--silent", "--offline"]
    answer(monkeypatch, ran, "")  # succeeds but writes no lock
    assert cap_resolve.npm(["vite"], ()) is None
    answer(monkeypatch, ran, None)
    assert cap_resolve.npm(["vite"], ()) is None
    monkeypatch.setattr(cap_resolve, "real_tool", lambda name: None)
    assert cap_resolve.npm(["vite"], ()) is None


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


VERSIONS = ["0.1.0", "0.1.5", "0.2.0", "1.0.0", "1.2.3", "1.2.9", "1.3.0", "2.0.0-rc.1", "14.1.0", "16.0.0"]


@pytest.mark.parametrize(
    ("req", "best"),
    [("", "16.0.0"), ("^14", "14.1.0"), ("=14.1.0", "14.1.0"), ("~1.2", "1.2.9"), ("~1", "1.3.0"),
     ("^0.1", "0.1.5"), ("^0.0", None), ("^0.1.0", "0.1.5"), ("1", "1.3.0"), (">=1, <1.3", "1.2.9"),
     ("<=1.2", "1.2.9"), (">1.2", "16.0.0"), ("<1", "0.2.0"), ("2.0.0-rc.1", "2.0.0-rc.1"), ("*", "16.0.0"),
     ("1.x", "1.3.0"), ("=1.2", "1.2.9"), ("junk", None), ("^99", None)],
)  # fmt: skip
def test_best_version_follows_cargo_requirements(req: str, best: str | None) -> None:
    assert cap_resolve.best_version([*VERSIONS, "not-semver"], req) == best


def test_crate_features_keep_this_crates_own() -> None:
    flags = ("--features=a,serde/derive", "--features=other/x b", "--no-default-features")
    assert cap_resolve.crate_features("serde", flags) == ["--no-default-features", "--features=a,derive,b"]
    assert cap_resolve.crate_features("x", ("--features=serde/derive",)) == []


def serve_crates(monkeypatch: pytest.MonkeyPatch, crates: dict[str, tuple[list[str], bytes]]) -> None:
    def fetch(url: str) -> bytes:
        for name, (versions, data) in crates.items():
            if url == f"{cap_resolve.CRATES}/{name}":
                listed = [{"num": v, "yanked": v.endswith(".9")} for v in versions]
                return json.dumps({"crate": {"name": name}, "versions": listed}).encode()
            if url.startswith(f"{cap_resolve.CRATE_FILES}/{name}/"):
                return data
        raise OSError(url)

    monkeypatch.setattr(cap_resolve, "fetch", fetch)


def tree_of(monkeypatch: pytest.MonkeyPatch, ran: Run, out: str | None) -> None:
    def run(argv: list[str], cwd: str | Path | None = None, stdin: str = "") -> str | None:
        assert Path(str(cwd), "Cargo.toml").is_file()
        ran.append((argv, Path(str(cwd)).name, stdin))
        return out

    monkeypatch.setattr(cap_resolve, "run", run)


def test_cargo_trees_the_release_the_spec_allows(monkeypatch: pytest.MonkeyPatch, ran: Run) -> None:
    serve_crates(monkeypatch, {"ripgrep": (["14.1.0", "14.1.9", "16.0.0"], crate("ripgrep", "14.1.0"))})
    tree_of(monkeypatch, ran, "ripgrep v14.1.0 (/tmp/x)\nmemchr v2.7.4\n\n")
    assert cap_resolve.cargo(["ripgrep@^14"], ("--features=pcre2",)) == ["ripgrep", "memchr"]
    assert ran[0][1] == "ripgrep-14.1.0"  # 14.1.9 is yanked
    tree = ["/bin/cargo", "tree", "-e", "normal,build", "--prefix", "none", "-f", "{p}", "--quiet"]
    assert ran[0][0] == [*tree, "--features=pcre2"]
    assert cap_resolve.cargo(["ripgrep@^15"], ()) is None  # no such release, none cached either


def test_cargo_falls_back_to_downloaded_crates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ran: Run
) -> None:
    cache = tmp_path / "registry/cache/index.crates.io-x"
    cache.mkdir(parents=True)
    for name, version in (
        ("serde_json", "1.0.1"),
        ("serde_json", "1.0.9"),
        ("serde", "1.0.0"),
        ("bad", "1.0.0"),
    ):
        (cache / f"{name}-{version}.crate").write_bytes(crate(name, version) if name != "bad" else b"junk")
    (cache / "serde_json-derive-1.0.0.crate").write_bytes(b"")  # another crate whose name starts the same
    monkeypatch.setattr(cap_resolve, "CRATE_CACHE", tmp_path / "registry/cache")
    serve_crates(monkeypatch, {})  # offline: every fetch fails
    tree_of(monkeypatch, ran, "serde_json v1.0.9\nitoa v1\n")
    assert cap_resolve.cargo(["serde-json@^1"], ()) == ["serde_json", "itoa"]
    assert ran[-1][1] == "serde_json-1.0.9" and ran[-1][0][-1] == "--offline"
    assert (
        cap_resolve.cargo(["serde_json@=1.0.1"], ()) == ["serde_json", "itoa"]
        and ran[-1][1] == "serde_json-1.0.1"
    )
    assert cap_resolve.cargo(["serde@^2"], ()) is None  # not cached at that version
    assert cap_resolve.cargo(["bad"], ()) is None  # a broken download
    tree_of(monkeypatch, ran, None)
    assert cap_resolve.cargo(["serde"], ()) is None  # cargo tree --offline failed: deps not cached


def test_crate_online_tolerates_odd_replies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cap_resolve, "fetch", lambda url: b'{"crate": {}}')
    assert cap_resolve.crate_online("x", "") is None
    monkeypatch.setattr(cap_resolve, "real_tool", lambda name: None)
    assert cap_resolve.cargo(["x"], ()) is None


def test_closure_adds_the_deps_or_says_it_cannot(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[list[str]] = []

    def pypi(specs: list[str], flags: tuple[str, ...]) -> list[str]:
        asked.append([*specs, *flags])
        return [*specs, "dep", "Flask"]

    monkeypatch.setattr(cap_resolve, "RESOLVERS", {"pypi": pypi, "npm": lambda specs, flags: None})
    assert cap_resolve.closure("pypi", ["Flask", "x"], {"flask": "flask>=3"}, ("-q",)) == [
        "Flask", "x", "flask>=3", "dep"]  # fmt: skip
    assert asked == [["flask>=3", "x", "-q"]]
    assert cap_resolve.closure("npm", ["vite"]) is None  # resolver failed: unknown, not just the names
    assert cap_resolve.closure("pacman", ["zsh"]) == ["zsh"]  # pacman's names are widened already
