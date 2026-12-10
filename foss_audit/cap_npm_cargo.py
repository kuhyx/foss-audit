"""What an npm-like or cargo call would fetch, as package names (the item cap counts the new ones).

`npm install foo`, `pnpm add foo`, `npx foo`, `cargo install foo` name their packages. A bare
`npm ci` / `yarn` / `cargo build` installs the project it runs in: everything its lockfile pins plus
what its manifest declares (the same lockfile readers project-deps uses). A repo under ~/src is
already counted that way, so syncing it adds nothing. Local paths, git URLs and tarballs name no
registry package and are not counted. Typed specs keep their version (`vite@^5`, `ripgrep@=14.1.0`)
and cargo's feature flags, so cap_resolve resolves what the call asks for."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from typing import Any

from foss_audit.cap_known import CARGO, NPM, Want, key
from foss_audit.scan_project_deps_locks import declared_in

NPM_LIKE = {"npm", "npx", "pnpm", "yarn", "bun", "bunx"}
INSTALL = {
    "npm": {"install", "i", "in", "ins", "inst", "insta", "instal", "isntall", "add", "ci", "clean-install",
            "ic", "install-clean", "isntall-clean", "update", "up", "upgrade", "udpate"},
    "pnpm": {"install", "i", "add", "update", "up", "upgrade"},
    "yarn": {"install", "add", "upgrade"},
    "bun": {"install", "i", "add", "a", "update"},
}  # fmt: skip
EXEC = {"npm": {"exec", "x"}, "pnpm": {"dlx"}, "yarn": {"dlx"}, "bun": {"x"}}
NPM_VALUE = {"--registry", "--prefix", "-w", "--workspace", "--tag", "--omit", "--include", "--cache",
             "--userconfig", "-C", "--dir", "--filter", "-F", "--cwd", "-c", "--call", "--shell"}  # fmt: skip
NPM_PACKAGE_OPTS = ("-p", "--package")
CARGO_FETCHES = {"build", "b", "run", "r", "test", "t", "check", "c", "fetch", "bench", "doc", "d",
                 "clippy", "update", "generate-lockfile", "tree", "vendor", "package",
                 "install", "add"}  # fmt: skip
CARGO_VALUE = {"--manifest-path", "-p", "--package", "-F", "--features", "--bin", "--example", "--test",
               "--bench", "--target", "--target-dir", "-j", "--jobs", "--profile", "--version", "--vers",
               "--branch", "--tag", "--rev", "--root", "--index", "--registry", "--config", "-Z", "--color",
               "--message-format", "--rename", "--git", "--path", "--exclude", "--lockfile-path"}  # fmt: skip
NPM_DEPS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
CARGO_DEPS = ("dependencies", "dev-dependencies", "build-dependencies")
EXACT = re.compile(r"\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?")


def split(argv: list[str], value_opts: set[str]) -> tuple[list[str], dict[str, list[str]]]:
    """(positional words, option -> values) of an argv; `--opt=v` and `--opt v` alike."""
    words: list[str] = []
    opts: dict[str, list[str]] = {}
    it = iter(argv)
    for tok in it:
        if not tok.startswith("-") or tok == "-":
            words.append(tok)
            continue
        name, eq, val = tok.partition("=")
        if name in value_opts and not eq:
            val = next(it, "")
        opts.setdefault(name, []).append(val)
    return words, opts


def npm_name(spec: str) -> str | None:
    """`@scope/pkg@^1` -> `@scope/pkg`; a path, URL, git or file spec -> None."""
    if spec.startswith((".", "/", "~")) or ":" in spec or spec.endswith((".tgz", ".tar.gz")):
        return None
    if spec.startswith("@"):
        scoped = spec[1:].partition("@")[0]
        return "@" + scoped if "/" in scoped.strip("/") else None
    return spec.split("@", 1)[0] or None


def nearest(cwd: str, marker: str) -> Path | None:
    start = Path(cwd).resolve()
    return next((d for d in (start, *start.parents) if (d / marker).is_file()), None)


def manifest_keys(path: Path, tables: tuple[str, ...]) -> list[str]:
    """Dependency names of a package.json or Cargo.toml (Cargo's target.*. tables too)."""
    try:
        text = path.read_text()
        data: dict[str, Any] = json.loads(text) if path.suffix == ".json" else tomllib.loads(text)
    except OSError, ValueError:
        return []
    found = [str(k) for t in tables for k in (data.get(t) or {})]
    for target in (data.get("target") or {}).values():
        found += [str(k) for t in tables for k in (target.get(t) or {})]
    return found


def project_names(root: Path, manifest: str, tables: tuple[str, ...], locks: tuple[str, ...]) -> list[str]:
    names = manifest_keys(root / manifest, tables)
    return names + [d.name for lock in locks for d in declared_in(root / lock) if (root / lock).is_file()]


def npm_spec(spec: str) -> tuple[str, str] | None:
    """(name, `name@range`) of a registry spec, None for paths, URLs, git and tarballs."""
    name = npm_name(spec)
    return None if name is None else (name, spec)


def named(eco: str, pairs: list[tuple[str, str]], flags: tuple[str, ...] = ()) -> Want | None:
    """A Want of typed packages, each resolved from its spec; None when none names a package."""
    if not pairs:
        return None
    specs = {key(eco, n): spec for n, spec in pairs}
    return Want(eco, tuple(n for n, _ in pairs), specs, flags)


def project(eco: str, names: list[str], locked: bool) -> Want:
    """A project sync: what it declares and locks; a lockfile pins the whole closure already."""
    return Want(eco, tuple(names), locked=frozenset(key(eco, n) for n in names) if locked else frozenset())


def npm_wants(manager: str, argv: list[str], cwd: str) -> Want | None:
    """What an npm/npx/pnpm/yarn/bun call fetches; None when it fetches nothing."""
    if manager in ("npx", "bunx"):
        sub, rest = "exec", argv
    else:
        words, _ = split(argv, NPM_VALUE)
        sub = words[0] if words else ("install" if manager == "yarn" else "")
        rest = argv[argv.index(sub) + 1 :] if words else []
    words, opts = split(rest, NPM_VALUE | set(NPM_PACKAGE_OPTS))
    if sub in EXEC.get(manager, ()) or sub == "exec":
        typed = [v for o in NPM_PACKAGE_OPTS for v in opts.get(o, [])] or words[:1]
        return named(NPM, [p for s in typed if (p := npm_spec(s))])
    if sub not in INSTALL.get(manager, ()):
        return None
    if words:
        return named(NPM, [p for s in words if (p := npm_spec(s))])
    root = nearest(cwd, "package.json")
    if root is None:
        return None
    locks = ("package-lock.json", "pnpm-lock.yaml")
    names = project_names(root, "package.json", NPM_DEPS, locks)
    return project(NPM, names, any((root / lock).is_file() for lock in locks))


def cargo_spec(word: str, version: str, install: bool) -> tuple[str, str]:
    """(name, `name@req`): `cargo install x@1.2.3` (or --version 1.2.3) means exactly 1.2.3."""
    name, _, ver = word.partition("@")
    ver = ver or version
    if install and EXACT.fullmatch(ver):
        ver = "=" + ver
    return name, f"{name}@{ver}" if ver else name


def cargo_wants(argv: list[str], cwd: str) -> Want | None:
    """Crates a cargo call fetches; None for calls that fetch nothing (cargo --version, clean)."""
    words, opts = split([a for a in argv if not a.startswith("+")], CARGO_VALUE)
    if not words or words[0] not in CARGO_FETCHES:
        return None
    if words[0] in ("install", "add"):
        if "--git" in opts or "--path" in opts:
            return None
        version = (opts.get("--version") or opts.get("--vers") or [""])[-1]
        flags = [f"--features={v}" for o in ("-F", "--features") for v in opts.get(o, [])]
        flags += [f for f in ("--all-features", "--no-default-features") if f in opts]
        pairs = [cargo_spec(w, version, words[0] == "install") for w in words[1:]]
        return named(CARGO, pairs, tuple(flags))
    manifest = opts.get("--manifest-path", [""])[-1]
    start = str(Path(cwd, manifest).parent) if manifest else cwd
    crate = nearest(start, "Cargo.toml")
    lock = nearest(start, "Cargo.lock")
    names = manifest_keys(crate / "Cargo.toml", CARGO_DEPS) if crate else []
    names += project_names(lock, "Cargo.toml", CARGO_DEPS, ("Cargo.lock",)) if lock else []
    return project(CARGO, names, lock is not None)
