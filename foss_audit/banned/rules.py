"""The ban list: `banned` in data/curated/ (30-banned.json on), the one source every enforcement layer reads."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

from foss_audit import curated_files

CURATED_PATH = curated_files.CURATED_DIR


class BannedConfigError(Exception):
    """The `banned` section is missing or unreadable: callers choose fail-closed or fail-open."""


def norm(name: str) -> str:
    """PyPI-style name: lower-case, runs of - _ . collapse to one -."""
    return re.sub(r"[-_.]+", "-", name.strip().lower())


@dataclass(frozen=True)
class Block:
    """One refused package: what, which rule, why, and the fix to run instead (torch only)."""

    pkg: str
    rule: str
    reason: str
    command: str = ""


@dataclass
class Torch:
    """Default-index torch pulls the CUDA wheels; only the CPU index is allowed without approval."""

    names: frozenset[str] = frozenset()
    cpu_index: str = ""
    command: str = ""
    reason: str = ""


@dataclass
class Banned:
    """Parsed `banned` section."""

    patterns: list[tuple[str, str]] = field(default_factory=list)
    exempt: frozenset[str] = frozenset()
    torch: Torch = field(default_factory=Torch)

    @classmethod
    def load(cls, path: Path = CURATED_PATH) -> Banned:
        """Read the section; any problem becomes BannedConfigError."""
        try:
            section = curated_files.load(path)["banned"]
            torch = section.get("torch") or {}
            return cls(
                patterns=[(str(p["glob"]), str(p["reason"])) for p in section["patterns"]],
                exempt=frozenset(norm(n) for n in section["exempt"]),
                torch=Torch(
                    names=frozenset(norm(n) for n in torch.get("names", [])),
                    cpu_index=str(torch.get("cpuIndex", "")),
                    command=str(torch.get("command", "")),
                    reason=str(torch.get("reason", "")),
                ),
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as err:
            raise BannedConfigError(f"cannot read the banned list in {path}: {err}") from err

    def match(self, name: str) -> tuple[str, str] | None:
        """(glob, reason) of the first rule naming this package, None when exempt or unlisted."""
        key = norm(name)
        if key in self.exempt:
            return None
        return next(((g, r) for g, r in self.patterns if fnmatchcase(key, norm(g))), None)

    def block_for(self, name: str, indexes: list[str], manager: str) -> Block | None:
        """The Block for one requested package, or None when it may go ahead."""
        hit = self.match(name)
        if hit:
            return Block(norm(name), hit[0], hit[1])
        torch = self.torch
        if manager != "pacman" and norm(name) in torch.names and not self.is_cpu(indexes):
            return Block(norm(name), "torch from the default index", torch.reason, torch.command)
        return None

    def is_cpu(self, indexes: list[str]) -> bool:
        """True when an index URL (or uv's --torch-backend) selects the CPU wheels."""
        cpu = self.torch.cpu_index.rstrip("/")
        return any(i.rstrip("/").startswith(cpu) or i == "torch-backend:cpu" for i in indexes if cpu)

    def blocks(self, names: list[str], indexes: list[str], manager: str) -> list[Block]:
        """Blocks for every requested name, each package once."""
        found = (self.block_for(n, indexes, manager) for n in dict.fromkeys(norm(n) for n in names if n))
        return [b for b in found if b]
