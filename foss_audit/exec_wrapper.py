"""Trace hand-written ~/.local/bin wrappers to the checkout file they run.

A wrapper like `exec python3 -I /home/kuhy/src/cc-token-lens/cc_token_lens.py "$@"`
carries no license; the checkout holding the file it execs does.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path

from foss_audit.licenses import classify_text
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
    """The ~/.local/bin Item for a wrapper, licensed by the checkout it runs; None otherwise.

    Not loose: the checkout accounts for it. Own when that checkout is kuhy's.
    """
    target = wrapper_target(script, home)
    if target is None:
        return None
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
