"""Facts about non-pacman items for the drop-safety score.

- tool_programs: the commands a pipx / uv tool, cargo crate or pip --user dist puts on PATH,
  so zsh history and running processes can be matched to the item (the item name is often
  not the command: pipx `git-filter-repo` is fine, pip `PyVirtualDisplay` has none).
- project_activity: when each ~/src project last changed (git index / HEAD log mtime). A
  dependency only a dormant project names is safer to drop than one a live project builds with.
- conda_dependents: which conda packages in the same env need a package (conda-meta depends)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

HOME = Path.home()
LOCAL_BIN = HOME / ".local/bin"
TOOL_DIRS = (("pipx", "/pipx/venvs/"), ("uv-tool", "/uv/tools/"))
CONDA_ROOTS = (Path("/opt/miniconda3"), HOME / "miniconda3", HOME / ".local/share/mamba")
NORMALISE = re.compile(r"[-_.]+")
HEAD_TIME = re.compile(r"> (\d{9,}) [+-]\d{4}")


def normalise(name: str) -> str:
    """PEP 503 form of a distribution name."""
    return NORMALISE.sub("-", name).lower()


def _local_bin_links(bin_dir: Path) -> dict[str, list[str]]:
    """'<source>:<tool>' -> its commands, from the ~/.local/bin symlinks into pipx / uv venvs."""
    out: dict[str, list[str]] = {}
    if not bin_dir.is_dir():
        return out
    for link in bin_dir.iterdir():
        try:
            target = os.readlink(link)
        except OSError:
            continue
        for source, marker in TOOL_DIRS:
            if marker in target:
                tool = target.split(marker, 1)[1].split("/", 1)[0]
                out.setdefault(f"{source}:{tool}", []).append(link.name)
    return out


def _cargo_bins(crates: Path) -> dict[str, list[str]]:
    try:
        installs = json.loads(crates.read_text()).get("installs", {})
    except OSError, ValueError:
        return {}
    return {f"cargo:{key.split(' ', 1)[0]}": list(meta.get("bins", [])) for key, meta in installs.items()}


def _entry_points(site_root: Path) -> dict[str, list[str]]:
    """'pip-user:<normalised dist>' -> console and gui scripts from each dist-info."""
    out: dict[str, list[str]] = {}
    for entry in site_root.glob("python3*/site-packages/*.dist-info/entry_points.txt"):
        dist = normalise(entry.parent.name.removesuffix(".dist-info").rsplit("-", 1)[0])
        section = ""
        try:
            lines = entry.read_text(errors="replace").splitlines()
        except OSError:
            continue
        for raw in lines:
            line = raw.strip()
            if line.startswith("["):
                section = line
            elif section in ("[console_scripts]", "[gui_scripts]") and "=" in line:
                out.setdefault(f"pip-user:{dist}", []).append(line.split("=", 1)[0].strip())
    return out


def tool_programs(home: Path = HOME) -> dict[str, list[str]]:
    """'<source>:<name>' -> the commands it installs (pip-user names normalised)."""
    out = _local_bin_links(home / ".local/bin")
    out.update(_cargo_bins(home / ".cargo/.crates2.json"))
    out.update(_entry_points(home / ".local/lib"))
    return out


def project_activity(src: Path = HOME / "src") -> dict[str, float]:
    """'~/src/<repo>' -> when HEAD last moved (git index mtime when there is no HEAD log)."""
    out: dict[str, float] = {}
    if not src.is_dir():
        return out
    for repo in src.iterdir():
        if not repo.is_dir():
            continue
        when = _head_log_time(repo / ".git/logs/HEAD")
        if when is None and (repo / ".git/index").exists():
            when = (repo / ".git/index").stat().st_mtime
        if when is not None:
            out[f"~/src/{repo.name}"] = when
    return out


def _head_log_time(log: Path) -> float | None:
    """Timestamp of the last HEAD move (commit, checkout, pull): `... <email> 1765700000 +0100\t...`."""
    try:
        with log.open("rb") as handle:
            handle.seek(max(0, log.stat().st_size - 4096))
            last = handle.read().decode(errors="replace").rstrip("\n").rsplit("\n", 1)[-1]
    except OSError:
        return None
    match = HEAD_TIME.search(last)
    return float(match.group(1)) if match else None


def conda_dependents(roots: tuple[Path, ...] = CONDA_ROOTS) -> dict[str, list[str]]:
    """'<name> [<env>]' (the conda item name) -> the packages of that env that depend on it."""
    out: dict[str, list[str]] = {}
    for root in roots:
        metas = [("base", root / "conda-meta")]
        if (root / "envs").is_dir():
            metas += [(env.name, env / "conda-meta") for env in (root / "envs").iterdir()]
        for env, meta in metas:
            for record in meta.glob("*.json") if meta.is_dir() else []:
                try:
                    data = json.loads(record.read_text())
                except OSError, ValueError:
                    continue
                for dep in data.get("depends", []):
                    key = f"{dep.split()[0]} [{env}]"
                    out.setdefault(key, []).append(str(data.get("name", record.stem)))
    return out
