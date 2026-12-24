"""Dependencies of package names the scan has not seen (the item cap counts each one).

`pip install flask` fetches flask and five more; this asks the real tools what they would fetch,
without installing it, from the specs as typed (`flask[async]>=3`, `vite@^5`, `ripgrep@^14` with
its `--features`): `uv pip compile` for PyPI, `npm install --package-lock-only` in an empty dir for
npm (lock entries for another OS or CPU dropped, as npm drops them), and for a crate the newest
release its requirement allows, unpacked, then `cargo tree -e normal,build` (what `cargo install`
builds; works for bin-only crates, which a probe dependency cannot name). Each tool runs online
first, then from its own cache (`--offline`; crates from ~/.cargo/registry/cache). None when both
fail: the cap then refuses, since such an install could not download either. Each tool is the real
one: the foss-audit, pyenv and todoImplementer shims are left off PATH."""

from __future__ import annotations

import io
import json
import os
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from foss_audit import cap_known
from foss_audit.cap_npm_cargo import npm_name

SHIM_DIR = Path.home() / ".local/share/foss-audit/shims"
PYENV_SHIMS = Path(os.environ.get("PYENV_ROOT", Path.home() / ".pyenv")) / "shims"
CRATE_CACHE = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo")) / "registry/cache"
TIMEOUT_S = 120
NESTED = "SHIM_RESOLVING"  # set for every resolver run: a check started inside one must not resolve again
CRATES = "https://crates.io/api/v1/crates"
CRATE_FILES = "https://static.crates.io/crates"
AGENT = {"User-Agent": "foss-audit item cap (https://github.com/kuhy/foss-audit)"}
NPM_CPU = {"x86_64": "x64", "aarch64": "arm64", "armv7l": "arm", "i686": "ia32"}
COMPARATOR = re.compile(
    r"\s*(=|>=|<=|>|<|~|\^)?\s*v?(\d+|\*|x|X)(?:\.(\d+|\*|x|X))?(?:\.(\d+|\*|x|X))?(-[0-9A-Za-z.-]+)?"
)
VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?")
Resolver = Callable[[list[str], tuple[str, ...]], list[str] | None]


def real_tool(name: str) -> str | None:
    """`name` on PATH, skipping every shim dir that would check this call again: ours, pyenv's, and
    todoImplementer's build queue (`buildlock.sh` beside the dir), whose wrapper execs our shim."""
    skip = {d.resolve() for d in (SHIM_DIR, PYENV_SHIMS)}
    dirs = [
        d
        for d in os.environ.get("PATH", "").split(os.pathsep)
        if d and Path(d).resolve() not in skip and not (Path(d).resolve().parent / "buildlock.sh").exists()
    ]
    return shutil.which(name, path=os.pathsep.join(dirs))


def run(argv: list[str], cwd: str | Path | None = None, stdin: str = "") -> str | None:
    """stdout of a resolver run, None when it fails.

    None too inside another resolver run: a wrapper led our own tool call back to the shim, and going on
    would loop until the RAM is full. The cap then refuses, so nothing gets past the check this way."""
    if os.environ.get(NESTED):
        return None
    env = {**os.environ, NESTED: "1"}
    try:
        done = subprocess.run(
            argv,
            cwd=cwd,
            env=env,
            input=stdin,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
    except OSError, subprocess.SubprocessError:
        return None
    return done.stdout if done.returncode == 0 else None


def online_then_cache(argv: list[str], cwd: str | Path | None = None, stdin: str = "") -> str | None:
    """The tool's answer from the network, else from its cache alone."""
    out = run(argv, cwd, stdin)
    return run([*argv, "--offline"], cwd, stdin) if out is None else out


def pypi(specs: list[str], flags: tuple[str, ...]) -> list[str] | None:
    """Every distribution `pip install specs` would fetch (run in the caller's dir: its venv counts)."""
    uv = real_tool("uv")
    if uv is None:
        return None
    argv = [uv, "pip", "compile", "-", "--no-header", "--no-annotate", "--quiet", *flags]
    out = online_then_cache(argv, stdin="\n".join(specs))
    if not out:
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


def npm_range(spec: str) -> tuple[str, str]:
    """`@s/x@^2` -> (`@s/x`, `^2`); a bare name wants `latest`."""
    name = npm_name(spec) or spec
    return name, spec[len(name) + 1 :] or "latest"


def npm(specs: list[str], flags: tuple[str, ...]) -> list[str] | None:
    """Every package `npm install specs` would fetch on this machine."""
    tool = real_tool("npm")
    if tool is None:
        return None
    with tempfile.TemporaryDirectory(prefix="foss-audit-npm-") as tmp:
        manifest = {"name": "foss-audit-probe", "version": "0.0.0", "private": True}
        manifest["dependencies"] = dict(npm_range(s) for s in specs)
        Path(tmp, "package.json").write_text(json.dumps(manifest))
        argv = [
            tool,
            "install",
            "--package-lock-only",
            "--ignore-scripts",
            "--no-audit",
            "--no-fund",
            "--silent",
        ]
        if online_then_cache([*argv, *flags], cwd=tmp) is None:
            return None
        try:
            return npm_lock_names(json.loads(Path(tmp, "package-lock.json").read_text()))
        except OSError, ValueError:
            return None


def version_key(num: str) -> tuple[int, int, int, bool, str] | None:
    """Sort key of a semver string (a release above its pre-releases), None when not semver."""
    found = VERSION.fullmatch(num.strip())
    if found is None:
        return None
    major, minor, patch, pre = found.groups()
    return int(major), int(minor), int(patch), pre is None, pre or ""


def triple(parts: list[int]) -> tuple[int, int, int]:
    """Major, minor, patch with the missing ones 0."""
    full = [*parts, 0, 0, 0]
    return full[0], full[1], full[2]


def comparator_range(text: str) -> tuple[tuple[int, int, int], tuple[int, int, int]] | None:
    """[low, high) of one cargo comparator (`^1.2`, `~1`, `>=0.3.1`, `=2`, `*`), None when unreadable."""
    found = COMPARATOR.fullmatch(text)
    if found is None:
        return None
    op, *parts, _ = found.groups()
    given: list[int] = []
    for part in parts:
        if part is None or not part.isdigit():
            break
        given.append(int(part))
    top = (1 << 31, 0, 0)
    if not given:
        return (0, 0, 0), top
    low = triple(given)
    bump = [*given]
    bump[-1] += 1
    exact_high = triple(bump)
    major, minor, patch = low
    if op in (None, "^"):
        level = 0 if major or len(given) == 1 else (1 if minor or len(given) == 2 else 2)
        caret = [major, minor, patch][: level + 1]
        caret[-1] += 1
        return low, triple(caret)
    ranges = {
        "=": (low, exact_high),
        "~": (low, (major + 1, 0, 0) if len(given) == 1 else (major, minor + 1, 0)),
        ">": (exact_high, top),
        ">=": (low, top),
        "<": ((0, 0, 0), low),
        "<=": ((0, 0, 0), exact_high),
    }
    return ranges[op]


def best_version(versions: list[str], req: str) -> str | None:
    """The newest version a cargo requirement allows (pre-releases only when it names one)."""
    read = [comparator_range(part) for part in req.split(",")] if req.strip() else []
    bounds = [b for b in read if b is not None]
    if len(bounds) < len(read):
        return None
    chosen: tuple[tuple[int, int, int, bool, str], str] | None = None
    for num in versions:
        found = version_key(num)
        if found is None or (not found[3] and "-" not in req):
            continue
        triple = found[:3]
        if all(lo <= triple < hi for lo, hi in bounds) and (chosen is None or found > chosen[0]):
            chosen = (found, num)
    return chosen[1] if chosen else None


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=TIMEOUT_S) as got:
        return bytes(got.read())


def crate_online(name: str, req: str) -> tuple[str, bytes] | None:
    """(the crate's own name, the .crate file) of the newest unyanked release `req` allows."""
    try:
        meta = json.loads(fetch(f"{CRATES}/{name}"))
        real = str(meta["crate"]["name"])
        version = best_version([str(v["num"]) for v in meta["versions"] if not v.get("yanked")], req)
        if version is None:
            return None
        return f"{real}-{version}", fetch(f"{CRATE_FILES}/{real}/{real}-{version}.crate")
    except OSError, ValueError, KeyError, TypeError:
        return None


def cached_crates(name: str) -> Iterator[tuple[str, Path]]:
    """(version, file) of each downloaded .crate of `name` (`-` and `_` alike)."""
    spellings = {name, name.replace("-", "_"), name.replace("_", "-")}
    for path in CRATE_CACHE.glob("*/*.crate"):
        stem = path.name.removesuffix(".crate")
        for spelling in spellings:
            if stem.startswith(spelling + "-") and stem[len(spelling) + 1 : len(spelling) + 2].isdigit():
                yield stem[len(spelling) + 1 :], path


def crate_cached(name: str, req: str) -> tuple[str, bytes] | None:
    """The newest downloaded release of the crate that `req` allows."""
    found = dict(cached_crates(name))
    version = best_version(list(found), req)
    if version is None:
        return None
    path = found[version]
    return path.name.removesuffix(".crate"), path.read_bytes()


def crate_features(name: str, flags: tuple[str, ...]) -> list[str]:
    """cargo tree flags for one crate: `-F a,other/b,name/c` keeps a and c."""
    keep = [f for f in flags if not f.startswith("--features=")]
    wanted = [
        f for flag in flags if flag.startswith("--features=") for f in re.split(r"[ ,]+", flag[11:]) if f
    ]
    mine = [f.removeprefix(f"{name}/") for f in wanted if "/" not in f or f.startswith(f"{name}/")]
    return [*keep, *([f"--features={','.join(mine)}"] if mine else [])]


def crate_tree(tool: str, spec: str, flags: tuple[str, ...], offline: bool) -> list[str] | None:
    """The crates `cargo install spec` builds: the chosen release's normal and build deps, itself too."""
    name, _, req = spec.partition("@")
    got = crate_cached(name, req) if offline else crate_online(name, req)
    if got is None:
        return None
    root, data = got
    with tempfile.TemporaryDirectory(prefix="foss-audit-crate-") as tmp:
        try:
            with tarfile.open(fileobj=io.BytesIO(data)) as tar:
                tar.extractall(tmp, filter="data")
        except tarfile.TarError, OSError:
            return None
        argv = [tool, "tree", "-e", "normal,build", "--prefix", "none", "-f", "{p}", "--quiet"]
        argv += crate_features(name, flags) + (["--offline"] if offline else [])
        out = run(argv, cwd=Path(tmp, root))
    return None if out is None else [line.split(" ", 1)[0] for line in out.splitlines() if line.strip()]


def cargo(specs: list[str], flags: tuple[str, ...]) -> list[str] | None:
    """Every crate `cargo install specs` / `cargo add specs` would fetch; None if any one fails."""
    tool = real_tool("cargo")
    if tool is None:
        return None
    found: list[str] = []
    for spec in specs:
        tree = crate_tree(tool, spec, flags, offline=False)
        tree = crate_tree(tool, spec, flags, offline=True) if tree is None else tree
        if tree is None:
            return None
        found += tree
    return found


RESOLVERS: dict[str, Resolver] = {cap_known.PYPI: pypi, cap_known.NPM: npm, cap_known.CARGO: cargo}


def closure(
    eco: str, names: list[str], specs: dict[str, str] | None = None, flags: tuple[str, ...] = ()
) -> list[str] | None:
    """The names plus what they pull in, None when that cannot be told; pacman's names are widened already."""
    resolve = RESOLVERS.get(eco)
    if resolve is None:
        return list(names)
    found = resolve([(specs or {}).get(cap_known.key(eco, n), n) for n in names], flags)
    return None if found is None else list(dict.fromkeys([*names, *found]))
