"""Trace hand-written ~/.local/bin wrappers to the checkout file or installed package they run.

A wrapper like `exec python3 -I /home/kuhy/src/cc-token-lens/cc_token_lens.py "$@"`
carries no license; the checkout holding the file it execs does. So does the pacman package
of `exec /usr/bin/keepassxc "$@"`: such a wrapper only starts that program.
"""

from __future__ import annotations

import re
import shlex
import subprocess
from pathlib import Path

from foss_audit.licenses import classify_spdx, classify_text
from foss_audit.model import Item
from foss_audit.own_license import license_for_path, repo_root

WRAPPER_READ_LIMIT = 65536
EXEC_LINE = re.compile(r"^\s*exec\s+(.+)$", re.MULTILINE)
HOME_PREFIXES = ("~/", "$HOME/", "${HOME}/")


def _expand(token: str, home: Path) -> Path | None:
    """An absolute path for `token` (also ~/, $HOME/), else None."""
    for prefix in HOME_PREFIXES:
        if token.startswith(prefix):
            return home / token[len(prefix) :]
    return Path(token) if token.startswith("/") else None


def wrapper_target(script: Path, home: Path) -> Path | None:
    """The first file inside a git checkout that an `exec` line of `script` names."""
    with script.open("rb") as fh:
        text = fh.read(WRAPPER_READ_LIMIT).decode(errors="replace")
    for line in EXEC_LINE.findall(text):
        try:
            tokens = shlex.split(line, comments=True)
        except ValueError:
            continue
        for token in tokens:
            path = _expand(token, home)
            if path is not None and path.is_file() and repo_root(path.parent):
                return path
    return None


def wrapper_item(entry: Path, script: Path, home: Path) -> Item | None:
    """The ~/.local/bin Item for a wrapper, licensed by what it runs; None otherwise.

    Not loose: the checkout or the package accounts for it. Own when that checkout is kuhy's,
    or when it starts a package's program: the script itself is then hand-placed.
    """
    target = wrapper_target(script, home)
    if target is None:
        return package_wrapper_item(entry, script)
    lic, own = license_for_path(target)
    verdict, reason = classify_text(lic)
    how = f"wrapper, execs {target}"
    return Item(
        name=entry.name,
        source="local-bin",
        verdict=verdict,
        license=lic,
        reason=f"{how}; {reason}" if reason else how,
        own=own,
    )


def package_of(program: Path) -> tuple[str, str] | None:
    """(name, license) of the installed pacman package that owns `program`, else None."""
    if not program.is_relative_to("/usr") or not program.is_file():
        return None
    owner = subprocess.run(["pacman", "-Qqo", str(program)], capture_output=True, text=True, check=False)
    name = owner.stdout.strip()
    if owner.returncode != 0 or not name:
        return None
    info = subprocess.run(["expac", "-Q", "%L", name], capture_output=True, text=True, check=False)
    return name, info.stdout.strip()


def package_wrapper_item(entry: Path, script: Path) -> Item | None:
    """The Item for a wrapper that execs the installed program of its own name, else None.

    Another name (`exec /usr/bin/python3 tool.py`) means the script is a program of its own.
    """
    with script.open("rb") as fh:
        text = fh.read(WRAPPER_READ_LIMIT).decode(errors="replace")
    for line in EXEC_LINE.findall(text):
        try:
            program = Path(next(iter(shlex.split(line, comments=True)), ""))
        except ValueError:
            continue
        found = package_of(program) if program.name == entry.name else None
        if found is not None:
            package, lic = found
            verdict, reason = classify_spdx(package, lic)
            how = f"wrapper, execs {program} (package {package})"
            return Item(
                name=entry.name,
                source="local-bin",
                verdict=verdict,
                license=lic,
                reason=f"{how}; {reason}" if reason else how,
                own=True,
            )
    return None
