"""Dependencies of package names the scan has not seen (the item cap counts each one).

`pip install flask` fetches flask and five more; this asks the real tools what they would fetch,
without installing it: `uv pip compile` for PyPI, `npm install --package-lock-only` in an empty dir
for npm (lock entries for another OS or CPU dropped, as npm drops them), and for a crate its
published source plus `cargo tree -e normal,build` (what `cargo install` builds; works for bin-only
crates, which a probe dependency cannot name). Each tool is the real one: the foss-audit shims and
pyenv's shims are left off PATH. When a tool is missing, offline or fails, the names stay as typed."""

from __future__ import annotations

import io
import json
import os
import platform
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from foss_audit import cap_known

SHIM_DIR = Path.home() / ".local/share/foss-audit/shims"
PYENV_SHIMS = Path(os.environ.get("PYENV_ROOT", Path.home() / ".pyenv")) / "shims"
TIMEOUT_S = 120
CRATES = "https://crates.io/api/v1/crates"
CRATE_FILES = "https://static.crates.io/crates"
AGENT = {"User-Agent": "foss-audit item cap (https://github.com/kuhy/foss-audit)"}
NPM_CPU = {"x86_64": "x64", "aarch64": "arm64", "armv7l": "arm", "i686": "ia32"}


def real_tool(name: str) -> str | None:
    """`name` on PATH, skipping the foss-audit and pyenv shim dirs (they would check this call again)."""
    skip = {d.resolve() for d in (SHIM_DIR, PYENV_SHIMS)}
    dirs = [d for d in os.environ.get("PATH", "").split(os.pathsep) if d and Path(d).resolve() not in skip]
    return shutil.which(name, path=os.pathsep.join(dirs))


def run(argv: list[str], cwd: str | Path | None = None, stdin: str = "") -> str | None:
    """stdout of a resolver run, None when it fails."""
    try:
        done = subprocess.run(
            argv, cwd=cwd, input=stdin, capture_output=True, text=True, timeout=TIMEOUT_S, check=False
        )
    except OSError, subprocess.SubprocessError:
        return None
    return done.stdout if done.returncode == 0 else None


def pypi(names: list[str]) -> list[str] | None:
    """Every distribution `pip install names` would fetch."""
    uv = real_tool("uv")
    out = uv and run(
        [uv, "pip", "compile", "-", "--no-header", "--no-annotate", "--quiet"], stdin="\n".join(names)
    )
    if out is None or not out:
        return None
    return [
        line.split("==", 1)[0].split(" ", 1)[0] for line in out.splitlines() if line and line[0].isalnum()
    ]


def fits(wanted: list[str] | None, mine: str) -> bool:
    """npm's os/cpu/libc test: no list, `mine` listed, or only negations that spare `mine`."""
    if not wanted or mine in wanted:
        return True
    return all(w.startswith("!") for w in wanted) and f"!{mine}" not in wanted


def npm_lock_names(lock: dict[str, Any]) -> list[str]:
    """Package names a package-lock.json installs on this machine (the probe root left out)."""
    cpu = NPM_CPU.get(platform.machine(), platform.machine())
    libc = "glibc" if platform.libc_ver()[0] == "glibc" else "musl"
    names = []
    for path, entry in (lock.get("packages") or {}).items():
        if not path or not isinstance(entry, dict):
            continue
        tests = (("os", "linux"), ("cpu", cpu), ("libc", libc))
        if all(fits(entry.get(k), mine) for k, mine in tests):
            names.append(str(entry.get("name") or path.rsplit("node_modules/", 1)[-1]))
    return names


def npm(names: list[str]) -> list[str] | None:
    """Every package `npm install names` would fetch on this machine."""
    tool = real_tool("npm")
    if tool is None:
        return None
    with tempfile.TemporaryDirectory(prefix="foss-audit-npm-") as tmp:
        manifest = {"name": "foss-audit-probe", "version": "0.0.0", "private": True}
        manifest["dependencies"] = dict.fromkeys(names, "latest")
        Path(tmp, "package.json").write_text(json.dumps(manifest))
        flags = ["--package-lock-only", "--ignore-scripts", "--no-audit", "--no-fund", "--silent"]
        if run([tool, "install", *flags], cwd=tmp) is None:
            return None
        try:
            return npm_lock_names(json.loads(Path(tmp, "package-lock.json").read_text()))
        except OSError, ValueError:
            return None


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=TIMEOUT_S) as got:
        return bytes(got.read())


def crate_tree(tool: str, name: str, tmp: str) -> list[str] | None:
    """The crates `cargo install name` builds: its newest release's normal and build deps, itself too."""
    try:
        meta = json.loads(fetch(f"{CRATES}/{name}"))["crate"]
        version = meta.get("max_stable_version") or meta["max_version"]
        data = fetch(f"{CRATE_FILES}/{meta['name']}/{meta['name']}-{version}.crate")
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(tmp, filter="data")
    except OSError, ValueError, KeyError, TypeError, tarfile.TarError:
        return None
    root = Path(tmp, f"{meta['name']}-{version}")
    out = run([tool, "tree", "-e", "normal,build", "--prefix", "none", "-f", "{p}", "--quiet"], cwd=root)
    return None if out is None else [line.split(" ", 1)[0] for line in out.splitlines() if line.strip()]


def cargo(names: list[str]) -> list[str] | None:
    """Every crate `cargo install names` / `cargo add names` would fetch; None if any one fails."""
    tool = real_tool("cargo")
    if tool is None:
        return None
    found: list[str] = []
    for name in names:
        with tempfile.TemporaryDirectory(prefix="foss-audit-crate-") as tmp:
            tree = crate_tree(tool, name, tmp)
        if tree is None:
            return None
        found += tree
    return found


RESOLVERS: dict[str, Callable[[list[str]], list[str] | None]] = {
    cap_known.PYPI: pypi,
    cap_known.NPM: npm,
    cap_known.CARGO: cargo,
}


def closure(eco: str, names: list[str]) -> list[str]:
    """The names plus what they pull in; just the names for pacman (already widened) or on failure."""
    resolve = RESOLVERS.get(eco)
    found = resolve(names) if resolve else None
    return list(dict.fromkeys([*names, *(found or [])]))
