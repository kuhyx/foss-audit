"""Scan Python installs: pip --user, pipx venvs, uv tools and conda envs."""

from __future__ import annotations

import json
import os
import re
import shlex
from email.parser import HeaderParser
from pathlib import Path
from urllib.parse import unquote

from foss_audit.licenses import classify_text
from foss_audit.model import Item, Source
from foss_audit.own_license import (
    LICENSE_FILE,
    OWN_MARKER,
    checkout_for_url,
    declared_license,
    identify,
    is_kuhy_repo,
    repo_root,
)
from foss_audit.remove_cmd import shell_path, sudo_for

HOME = Path.home()
PIPX_VENVS = HOME / ".local/share/pipx/venvs"
UV_TOOLS = HOME / ".local/share/uv/tools"
CONDA_ROOTS = (Path("/opt/miniconda3"), HOME / "miniconda3", HOME / "micromamba")
# Shared with the ~/.local/bin entry points a pip --user dist installs.
PIP_USER_REMOVE = "pip uninstall --break-system-packages {name}"
# The python that `pip` runs on; its --user folder is the only one pip looks in by itself.
SYSTEM_PYTHON = Path("/usr/bin/python3")
# The system python's own packages: one of them may need a --user dist too.
SYSTEM_LIB = Path("/usr/lib")
REQ_NAME = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def pip_user_remove(site: Path, home: Path) -> str:
    """PIP_USER_REMOVE for a dist in `site`. A folder left by an older python (~/.local/lib/python3.11
    while pip runs on 3.14) goes on PYTHONPATH, else pip says "not installed" and removes nothing."""
    if site.parent.name == SYSTEM_PYTHON.resolve().name:
        return PIP_USER_REMOVE
    return f"PYTHONPATH={shell_path(site, home)} {PIP_USER_REMOVE}"


def _norm(name: str) -> str:
    return name.lower().replace("_", "-")


def read_metadata(meta: Path) -> tuple[str, str, str, str]:
    """Return (name, version, license, homepage) from a dist-info METADATA file.

    License-Expression wins, then trove classifiers, then the free-text License
    field (which is often a copyright header, e.g. mitmproxy's BSD preamble).
    """
    msg = HeaderParser().parsestr(meta.read_text(errors="replace"))
    lic = msg.get("License-Expression") or ""
    if not lic:
        classifiers = [
            c.split("::")[-1].strip() for c in msg.get_all("Classifier") or [] if c.startswith("License ::")
        ]
        lic = "; ".join(classifiers)
    if not lic:
        raw = (msg.get("License") or "").strip().splitlines()
        lic = raw[0][:80] if raw else ""
    url = msg.get("Home-page") or ""
    if not url:
        for entry in msg.get_all("Project-URL") or []:
            url = entry.split(",", 1)[-1].strip()
            break
    return msg.get("Name", meta.parent.name), msg.get("Version", ""), lic, url


def _direct_url(dist_info: Path) -> dict[str, str]:
    direct = dist_info / "direct_url.json"
    return json.loads(direct.read_text()) if direct.is_file() else {}


def checkout_of(dist_info: Path) -> Path | None:
    """The local source dir pip installed from: a file:// URL, or the local
    checkout of a github.com/kuhyx VCS URL (plus its subdirectory)."""
    data = _direct_url(dist_info)
    url = str(data.get("url", ""))
    if url.startswith("file://"):
        return Path(unquote(url.removeprefix("file://")))
    repo = checkout_for_url(url)
    return repo / str(data.get("subdirectory", "")) if repo else None


def is_own_install(dist_info: Path, homepage: str) -> bool:
    """True when pip installed one of kuhy's repos (by URL or from his checkout).

    A kuhyx checkout can vendor someone else's project (mcp-servers holds
    blender-mcp), so a homepage on another GitHub account wins over the checkout.
    """
    if OWN_MARKER in str(_direct_url(dist_info).get("url", "")):
        return True
    if "github.com/" in homepage and OWN_MARKER not in homepage:
        return False
    checkout = checkout_of(dist_info)
    root = repo_root(checkout) if checkout else None
    return root is not None and is_kuhy_repo(root)


def shipped_license(meta: Path) -> str:
    """License identified from the files the dist-info ships: the paths its
    License-File headers name (PEP 639 puts them under licenses/), then any
    LICENSE/COPYING beside the METADATA. Empty when none is there."""
    folder = meta.parent
    header = HeaderParser().parsestr(meta.read_text(errors="replace"))
    named = [str(p).strip() for p in header.get_all("License-File") or [] if str(p).strip()]
    candidates = [
        *(folder / "licenses" / n for n in named),
        *(folder / n for n in named),
        *sorted(p for p in folder.glob("licenses/**/*") if LICENSE_FILE.match(p.name)),
        *sorted(p for p in folder.glob("*") if LICENSE_FILE.match(p.name)),
    ]
    for path in candidates:
        if path.is_file() and (text := path.read_text(errors="replace")).strip():
            return identify(text)
    return ""


def dist_license(meta: Path) -> tuple[str, str, str, str, bool]:
    """(name, version, license, homepage, own); without a license field the
    dist-info's own license files count, then a local install's checkout."""
    name, version, lic, url = read_metadata(meta)
    lic = lic or shipped_license(meta)
    checkout = checkout_of(meta.parent)
    if not lic and checkout and checkout.is_dir():
        lic = declared_license(checkout, repo_root(checkout) or checkout)
    return name, version, lic, url, is_own_install(meta.parent, url)


def _dist_item(meta: Path, source: Source, remove: str) -> Item:
    name, version, lic, url, own = dist_license(meta)
    verdict, reason = classify_text(lic)
    return Item(
        name=name,
        version=version or None,
        source=source,
        verdict=verdict,
        license=lic,
        reason=reason,
        url=url or None,
        own=own,
        removeCommand=remove.format(name=name),
    )


def user_sites() -> list[Path]:
    """Every pip --user site-packages dir."""
    return sorted(HOME.glob(".local/lib/python3*/site-packages"))


def script_owners() -> dict[str, Path]:
    """~/.local/bin/<script> path -> METADATA of the pip --user dist whose RECORD lists it."""
    owners: dict[str, Path] = {}
    for site in user_sites():
        for record in site.glob("*.dist-info/RECORD"):
            for line in record.read_text(errors="replace").splitlines():
                rel = line.split(",", 1)[0]
                if "/bin/" in rel:
                    owners[os.path.normpath(site / rel)] = record.parent / "METADATA"
    return owners


def _key(name: str) -> str:
    """PEP 503: `Foo_Bar.baz` and `foo-bar-baz` are one dist."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _requires(meta: Path) -> tuple[str, list[str]]:
    """(name, keys of the dists it needs). A requirement behind an `extra` marker is
    optional, so it does not count; any other marker counts (keeping is the safe side)."""
    msg = HeaderParser().parsestr(meta.read_text(errors="replace"))
    needs = []
    for req in msg.get_all("Requires-Dist") or []:
        spec, _, marker = req.partition(";")
        if "extra" not in marker and (m := REQ_NAME.match(spec)):
            needs.append(_key(m.group(1)))
    return msg.get("Name") or "", needs


def needed_by(sites: list[Path]) -> dict[str, list[str]]:
    """dist key -> names of the installed dists (in `sites`) that need it. The 2026-12-14
    removal run took chevron (genanki needs it) and mobi (book-guard): nothing named them."""
    out: dict[str, set[str]] = {}
    for site in sites:
        for meta in site.glob("*.dist-info/METADATA"):
            name, needs = _requires(meta)
            for key in needs:
                if key != _key(name):
                    out.setdefault(key, set()).add(name)
    return {k: sorted(v) for k, v in out.items()}


def scan_pip_user() -> list[Item]:
    """Distributions in ~/.local/lib/python3*/site-packages. `requiredBy`: the installed
    dists (--user or the system python's) that need it, so it is never offered alone."""
    items: list[Item] = []
    for site in user_sites():
        items += [
            _dist_item(m, "pip-user", pip_user_remove(site, HOME))
            for m in sorted(site.glob("*.dist-info/METADATA"))
        ]
    needs = needed_by([*user_sites(), *sorted(SYSTEM_LIB.glob("python3*/site-packages"))])
    for item in items:
        item.requiredBy = sorted({*item.requiredBy, *needs.get(_key(item.name), [])})
    return items


def _tool_venvs(root: Path, source: Source, remove: str) -> list[Item]:
    """One Item per tool venv: the distribution whose name matches the venv dir."""
    items: list[Item] = []
    for venv in sorted(p for p in root.glob("*") if p.is_dir()):
        target = _norm(venv.name)
        # dist-info dirs are "<name>-<version>.dist-info", so the name is
        # everything before the last dash; no need to parse every METADATA.
        for meta in venv.glob("lib/python3*/site-packages/*.dist-info/METADATA"):
            if _norm(meta.parent.name.removesuffix(".dist-info").rsplit("-", 1)[0]) == target:
                items.append(_dist_item(meta, source, remove))
                break
    return items


def scan_pipx() -> list[Item]:
    """Tools installed with pipx."""
    return _tool_venvs(PIPX_VENVS, "pipx", "pipx uninstall {name}")


def scan_uv_tools() -> list[Item]:
    """Tools installed with `uv tool install`."""
    return _tool_venvs(UV_TOOLS, "uv-tool", "uv tool uninstall {name}")


def conda_remove(root: Path, prefix: Path, env: str, package: str) -> str:
    """Remove `package` from one env with the root's own conda; micromamba when the root has none."""
    conda, name = root / "bin/conda", shlex.quote(package)
    if conda.is_file():
        return f"{sudo_for(root)}{shell_path(conda, HOME)} remove -n {shlex.quote(env)} {name}"
    return f"{sudo_for(root)}micromamba remove -p {shell_path(prefix, HOME)} {name}"


def scan_conda() -> list[Item]:
    """Packages in every conda env (base + envs/*) under the known roots."""
    items: list[Item] = []
    for root in CONDA_ROOTS:
        for meta_dir in [root / "conda-meta", *sorted(root.glob("envs/*/conda-meta"))]:
            env = meta_dir.parent.name if meta_dir.parent != root else "base"
            for rec in sorted(meta_dir.glob("*.json")):
                data = json.loads(rec.read_text())
                lic = str(data.get("license") or "")
                verdict, reason = classify_text(lic)
                package = str(data.get("name", rec.stem))
                items.append(
                    Item(
                        name=f"{package} [{env}]",
                        version=data.get("version"),
                        source="conda",
                        verdict=verdict,
                        license=lic,
                        reason=reason,
                        url=None,
                        removeCommand=conda_remove(root, meta_dir.parent, env, package),
                    ),
                )
    return items
