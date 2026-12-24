"""scan_project_deps_locks: pinned versions from uv/poetry/Cargo locks, npm/pnpm locks, requirements."""

from __future__ import annotations

import json
from pathlib import Path

from conftest import make_repo

from foss_audit.scan_project_deps_locks import (
    Declared,
    declared_in,
    eco_of,
    is_lockfile,
    package_lock,
    pnpm_lock,
)

UV_LOCK = """
version = 1
[[package]]
name = "app"
version = "0.1.0"
source = { editable = "." }
dependencies = [
    { name = "Requests" },
    { name = "pywin32", marker = "sys_platform == 'win32'" },
    { name = "uvloop", marker = "sys_platform == 'linux'" },
]
[package.optional-dependencies]
crypto = [{ name = "cryptography" }]
[package.dev-dependencies]
dev = [{ name = "colorama", marker = "platform_system == 'Windows'" }, "odd"]

[[package]]
name = "Requests"
version = "2.32.0"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "pywin32"
version = "312"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "uvloop"
version = "0.21"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "cryptography"
version = "44.0"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "colorama"
version = "0.4.6"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "nover"

[[package]]
name = "lib"
version = "1"
source = { path = "../lib" }
"""


def test_names_and_ecosystems() -> None:
    assert is_lockfile("uv.lock") and is_lockfile("requirements-dev.txt") and not is_lockfile("setup.py")
    assert [eco_of(n) for n in ("Cargo.lock", "pnpm-lock.yaml", "package-lock.json", "uv.lock")] == [
        "cargo",
        "npm",
        "npm",
        "pypi",
    ]


def test_uv_lock_skips_own_and_other_os_packages(tmp_path: Path) -> None:
    lock = tmp_path / "uv.lock"
    lock.write_text(UV_LOCK)
    found = declared_in(lock)
    assert [(d.name, d.version) for d in found] == [
        ("requests", "2.32.0"),
        ("uvloop", "0.21"),
        ("cryptography", "44.0"),
    ]


def test_poetry_and_cargo_locks(tmp_path: Path) -> None:
    poetry = tmp_path / "poetry.lock"
    poetry.write_text(
        '[[package]]\nname = "Flask"\nversion = "3.0"\n'
        '[[package]]\nname = "mine"\nversion = "1"\n[package.source]\ntype = "directory"\nurl = "."\n'
        '[[package]]\nname = "gitdep"\nversion = "2"\n[package.source]\ntype = "git"\n'
    )
    assert declared_in(poetry) == [Declared("pypi", "flask", "3.0"), Declared("pypi", "gitdep", "2")]
    cargo = tmp_path / "Cargo.lock"
    cargo.write_text(
        '[[package]]\nname = "app"\nversion = "0.1.0"\n'
        '[[package]]\nname = "Serde"\nversion = "1.0"\nsource = "registry+https://github.com/rust-lang/crates.io-index"\n'
    )
    assert declared_in(cargo) == [Declared("cargo", "Serde", "1.0")]
    junk = tmp_path / "uv.lock"
    junk.write_text('package = ["x", {name = 1, version = "2"}]')
    assert declared_in(junk) == []


def test_requirements_pins_only(tmp_path: Path) -> None:
    req = tmp_path / "requirements.txt"
    req.write_text(
        "# tools\nRuff==0.16.10\nhttpx[http2] === 0.27  # pinned\nflask>=3\n-e .\n"
        'pywin32==312 ; sys_platform == "win32"\n'
    )
    assert declared_in(req) == [Declared("pypi", "ruff", "0.16.10"), Declared("pypi", "httpx", "0.27")]


def test_package_lock_v3_and_v1() -> None:
    v3 = {
        "packages": {
            "": {"name": "app"},
            "node_modules/a": {"version": "1.0.0", "license": "MIT"},
            "node_modules/a/node_modules/@s/b": {"version": "2.0.0", "license": {"type": "BSD"}},
            "node_modules/linked": {"link": True, "resolved": "../x"},
            "node_modules/@esbuild/darwin-arm64": {"version": "0.1", "os": ["darwin"]},
            "node_modules/opt": {"version": "3", "optional": True},
            "node_modules/nover": {},
            "node_modules/bad": "x",
        }
    }
    assert package_lock(json.dumps(v3)) == [
        Declared("npm", "a", "1.0.0", "MIT"),
        Declared("npm", "@s/b", "2.0.0", ""),
    ]
    v1 = {
        "dependencies": {
            "x": {"version": "1", "dependencies": {"y": {"version": "2", "license": "ISC"}}},
            "bundled": {"version": "3", "bundled": True},
            "odd": "1",
        }
    }
    assert package_lock(json.dumps(v1)) == [Declared("npm", "x", "1"), Declared("npm", "y", "2", "ISC")]
    assert package_lock(json.dumps({"dependencies": []})) == []
    assert package_lock("[1]") == []


PNPM = """lockfileVersion: '9.0'

importers:
  .:
    packageManagerDependencies:
      pnpm:
        version: 12.26.0

packages:

  pnpm@12.26.0:
    resolution: {integrity: sha512-x}

---
lockfileVersion: '9.0'

packages:

  '@scope/a@1.0.0':
    resolution: {integrity: sha512-a}

  /b@2.0.0:
    resolution: {integrity: sha512-b}
    engines: {node: '>=18'}

  '@esbuild/darwin-arm64@0.25.0':
    resolution: {integrity: sha512-c}
    cpu: [arm64]
    os: [darwin]

  opt@3.0.0:
    resolution: {integrity: sha512-d}

snapshots:

  '@scope/a@1.0.0(peer@2.0.0)':
    dependencies:
      b: 2.0.0

  b@2.0.0:
    optional: false

  opt@3.0.0:
    optional: true

  only-snapshot@9.0.0: {}
"""


def test_pnpm_lock_last_document_minus_platform_and_optional() -> None:
    assert pnpm_lock(PNPM) == [Declared("npm", "@scope/a", "1.0.0"), Declared("npm", "b", "2.0.0")]
    single = "packages:\n\n  c@1.0.0:\n    resolution: {}\n"
    assert pnpm_lock(single) == [Declared("npm", "c", "1.0.0")]


def test_declared_in_dispatch_and_unreadable(tmp_path: Path) -> None:
    pnpm = tmp_path / "pnpm-lock.yaml"
    pnpm.write_text(PNPM)
    npm = tmp_path / "package-lock.json"
    npm.write_text("{broken")
    assert len(declared_in(pnpm)) == 2
    assert declared_in(npm) == []
    assert declared_in(tmp_path / "requirements.txt") == []


def test_pnpm_tarball_key_takes_its_version_line_and_kuhys_license(tmp_path: Path) -> None:
    make_repo(tmp_path / "src/utils", remote="https://github.com/kuhyx/utils.git")
    own = "'@kuhyx/ts-config@https://codeload.github.com/kuhyx/utils/tar.gz/b164#path:/ts_config"
    lock = f"""lockfileVersion: '9.0'
packages:
  {own}':
    resolution: {{path: /ts_config, tarball: https://codeload.github.com/kuhyx/utils/tar.gz/b164}}
    version: 0.1.3
    engines: {{node: '>=24'}}
  left-pad@https://codeload.github.com/other/left-pad/tar.gz/1:
    resolution: {{tarball: https://codeload.github.com/other/left-pad/tar.gz/1}}
    version: 1.3.0
  zod@4.1.0:
    resolution: {{integrity: sha512-x}}
snapshots:
  {own}(eslint@10.16.0)':
    dependencies:
      zod: 4.1.0
  zod@4.1.0: {{}}
"""
    assert pnpm_lock(lock) == [
        Declared("npm", "@kuhyx/ts-config", "0.1.3", "MIT"),
        Declared("npm", "left-pad", "1.3.0", ""),
        Declared("npm", "zod", "4.1.0"),
    ]
