"""Pull the packages an install command asks for out of an argv or a Bash command line.

Best effort by design: it reads what a person or an agent types (`pip install x`, `.venv/bin/pip`,
`python -m pip`, `uv pip|add|tool|run --with`, pipx, poetry, pacman/yay/paru), not every shell trick."""

from __future__ import annotations

import os
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path

from foss_audit.banned import where

PIP_LIKE = {"pip", "uv", "pipx", "poetry"}
PACMAN_LIKE = {"pacman", "yay", "paru"}
# Options that swallow the next token (union over pip, uv, pipx, poetry).
VALUE_OPTS = frozenset(
    [
        "-r",
        "--requirement",
        "-c",
        "--constraint",
        "-e",
        "--editable",
        "-i",
        "--index-url",
        "--extra-index-url",
        "-f",
        "--find-links",
        "-t",
        "--target",
        "--prefix",
        "--root",
        "--python",
        "-p",
        "--python-version",
        "--platform",
        "--implementation",
        "--abi",
        "--cache-dir",
        "--log",
        "--proxy",
        "--retries",
        "--timeout",
        "--exists-action",
        "--trusted-host",
        "--cert",
        "--client-cert",
        "--src",
        "--upgrade-strategy",
        "--use-feature",
        "--no-binary",
        "--only-binary",
        "--progress-bar",
        "--config-settings",
        "-C",
        "--global-option",
        "--install-option",
        "--default-index",
        "--index",
        "--index-strategy",
        "--torch-backend",
        "--resolution",
        "--prerelease",
        "--keyring-provider",
        "--config-file",
        "--directory",
        "--project",
        "--color",
        "--upgrade-package",
        "-P",
        "--reinstall-package",
        "--exclude-newer",
        "--link-mode",
        "--python-platform",
        "--python-preference",
        "--env-file",
        "--group",
        "--extra",
        "--extras",
        "--source",
        "--python-version",
        "--no-build-package",
        "--refresh-package",
        "--overrides",
        "--build-constraint",
        "--with-requirements",
        "--suffix",
        "--pip-args",
        "--editable-mode",
    ]
)
SPEC_OPTS = frozenset({"--with", "--from", "--with-editable"})
# As uv splits them: not inside `[extra,extra]`, nor before a version sign (`>=2,<3`). Split there, an extra
# of `--with-editable .[randr,evening]` became a package that does not exist: each test run of that repo
# rescanned the PC, asked the resolver and was then refused (card 86319f68, 8.5 min on a busy PC).
SPEC_COMMA = re.compile(r",(?![^\[]*\])(?!\s*[!=<>~])")
# Options whose value is a path the call reads: requirements files, editable dirs, the project dir.
PATH_OPTS = {
    "-r": "files",
    "--requirement": "files",
    "--with-requirements": "files",
    "-e": "editables",
    "--editable": "editables",
    "--project": "project",
    "--directory": "project",
}
SHORT_ATTACHED = frozenset({"-r", "-i", "-c", "-e", "-t", "-f", "-C", "-p", "-P"})
LONG_OPS = {
    "--sync": "S",
    "--upgrade": "U",
    "--search": "s",
    "--info": "i",
    "--clean": "c",
    "--groups": "g",
    "--list": "l",
    "--print": "p",
    "--query": "Q",
    "--remove": "R",
}
INDEX_OPTS = frozenset({"-i", "--index-url", "--extra-index-url", "--index", "--default-index"})
INDEX_ENV = ("PIP_INDEX_URL", "PIP_EXTRA_INDEX_URL", "UV_INDEX_URL", "UV_EXTRA_INDEX_URL", "UV_DEFAULT_INDEX")
PACMAN_VALUE_OPTS = frozenset(
    [
        "--config",
        "--root",
        "-r",
        "--dbpath",
        "-b",
        "--cachedir",
        "--arch",
        "--color",
        "--sysroot",
        "--ignore",
        "--ignoregroup",
        "--assume-installed",
        "--overwrite",
        "--gpgdir",
        "--hookdir",
        "--logfile",
        "--makepkg",
        "--pacman",
        "--aur",
        "--builddir",
        "--editor",
        "--mflags",
        "--answerclean",
        "--answerdiff",
        "--answeredit",
        "--answerupgrade",
        "--sortby",
        "--searchby",
    ]
)
PACMAN_READ_ONLY = set("sigclpq")  # -Ss -Si -Sg -Sl -Sc -Sp: reads, no install
WRAPPERS = {
    "sudo",
    "doas",
    "env",
    "command",
    "exec",
    "time",
    "nohup",
    "nice",
    "ionice",
    "setsid",
    "stdbuf",
    "timeout",
}
WRAPPER_VALUE = {
    "sudo": {"-u", "-g", "-C", "-h", "-p", "-R", "-D", "-T", "-r", "-t"},
    "doas": {"-u", "-C"},
    "env": {"-u", "-C"},
    "nice": {"-n"},
    "ionice": {"-c", "-n", "-p"},
    "stdbuf": set(),
    "timeout": {"-k", "-s"},
}
SEGMENT_END = {";", "&&", "||", "|", "&", "(", ")", "\n", "|&", ";;"}
PKG_FILE = re.compile(r"^(.+?)-\d[^-]*-\d+(?:\.\d+)?-[^-]+\.pkg\.tar")
NAME = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)")
MAX_DEPTH = 3


@dataclass
class Invocation:
    """One package-manager call found in a command: the manager and the argv after its name."""

    manager: str
    argv: list[str]


@dataclass
class Request:
    """What an invocation would fetch: package names and the index URLs it points at."""

    names: list[str] = field(default_factory=list)
    indexes: list[str] = field(default_factory=list)
    # Project dirs the call installs (uv sync/run/add, poetry install/add, pip install . / -e .).
    projects: list[str] = field(default_factory=list)
    # The requirement strings behind `names` as typed (`flask[async]>=3`), for the item cap's resolver.
    specs: list[str] = field(default_factory=list)


def program(token: str) -> str:
    """Manager name of an executable token: path stripped, pip3.14 -> pip, uvx -> uvx."""
    base = os.path.basename(token)
    if re.fullmatch(r"pip\d*(\.\d+)*", base):
        return "pip"
    if re.fullmatch(r"python[\d.]*", base):
        return "python"
    return base


def spec_name(spec: str) -> str | None:
    """Distribution name of a requirement string, None for paths, URLs and VCS specs."""
    spec = spec.strip().strip("'\"")
    if not spec or spec.startswith(("-", "#")):
        return None
    base = os.path.basename(spec.split("#")[0])
    if base.endswith(".whl"):
        return base.split("-")[0]
    if base.endswith((".tar.gz", ".zip", ".tgz")):
        return re.split(r"-\d", base)[0]
    if (
        "://" in spec.split("@")[0]
        or spec.startswith((".", "/", "~"))
        or "/" in spec.split("@")[0].split("[")[0]
    ):
        return None
    found = NAME.match(spec)
    return found.group(1) if found else None


def requirement_specs(path: str, cwd: str, depth: int = 0) -> list[str]:
    """Requirement lines of a requirements file that name a package (one level of nested -r)."""
    try:
        lines = Path(cwd, path).expanduser().read_text().splitlines()
    except OSError:
        return []
    specs: list[str] = []
    for raw in lines:
        line = raw.split(" #")[0].strip()
        nested = re.match(r"-r\s*(\S+)", line)
        if nested and depth < 1:
            specs += requirement_specs(nested.group(1), cwd, depth + 1)
            continue
        if spec_name(line) and not line.startswith("-"):
            specs.append(line)
    return specs


def requirement_names(path: str, cwd: str, depth: int = 0) -> list[str]:
    """Names listed in a requirements file (one level of nested -r)."""
    return [n for s in requirement_specs(path, cwd, depth) if (n := spec_name(s))]


def add_specs(req: Request, specs: list[str]) -> None:
    """Names (and their specs) of the requirement strings that name a package."""
    for spec in specs:
        if name := spec_name(spec):
            req.names.append(name)
            req.specs.append(spec.strip().strip("'\""))


def parse_pip_like(manager: str, argv: list[str], cwd: str = ".") -> Request:
    """Names and index URLs of pip/uv/pipx/poetry install-type calls; empty for other subcommands."""
    words: list[str] = []
    req = Request()
    paths: dict[str, list[str]] = {"files": [], "editables": [], "project": []}
    it = iter(range(len(argv)))
    for i in it:
        tok = argv[i]
        if not tok.startswith("-") or tok == "-":
            words.append(tok)
            continue
        key, eq, val = tok.partition("=") if tok.startswith("--") else (tok, "", "")
        if not tok.startswith("--") and len(tok) > 2 and tok[:2] in SHORT_ATTACHED:
            key, eq, val = tok[:2], "=", tok[2:]
        if (key in VALUE_OPTS or key in SPEC_OPTS) and not eq:
            val = argv[i + 1] if i + 1 < len(argv) else ""
            next(it, None)
        if key in INDEX_OPTS:
            req.indexes.append(val)
        elif key == "--torch-backend" and val == "cpu":
            req.indexes.append("torch-backend:cpu")
        elif key in SPEC_OPTS:
            add_specs(req, SPEC_COMMA.split(val))
        elif key in PATH_OPTS:
            paths[PATH_OPTS[key]].append(val)
    files = paths["files"]
    req.projects += where.synced(manager, words, argv, cwd, (paths["project"] or [""])[-1])
    span = installs(manager, words)
    if span is None:
        return req
    first, count = span
    chosen = words[first:] if count is None else words[first : first + count]
    if manager == "uvx" and "--from" in argv:
        chosen = []  # `uvx --from PKG cmd`: cmd is a command name, PKG already counted
    if manager == "uv" and words[:2] == ["pip", "sync"]:
        files += chosen
        chosen = []
    add_specs(req, chosen)
    add_specs(req, [s for f in files for s in requirement_specs(f, cwd)])
    # `pip install .[ml]`, `-e ../x`: a local project path installs what that project declares.
    local = [p for p in [*chosen, *paths["editables"]] if spec_name(p) is None]
    req.projects += where.installed_from(cwd, local)
    return req


# Per manager, in match order: (leading words, (first package index, how many)).
INSTALL_HEADS: dict[str, list[tuple[tuple[str, ...], tuple[int, int | None]]]] = {
    "pip": [(("install",), (1, None)), (("download",), (1, None)), (("wheel",), (1, None))],
    "poetry": [(("add",), (1, None))],
    "pipx": [
        (("install",), (1, None)),
        (("upgrade",), (1, None)),
        (("run",), (1, 1)),
        (("inject",), (2, None)),
    ],
    "uvx": [((), (0, 1))],
    "uv": [
        (("add",), (1, None)),
        (("pip", "install"), (2, None)),
        (("pip", "sync"), (2, None)),
        (("tool", "install"), (2, None)),
        (("tool", "upgrade"), (2, None)),
        (("tool", "run"), (2, 1)),
    ],
}


def installs(manager: str, words: list[str]) -> tuple[int, int | None] | None:
    """(first index, how many) of the package words, None when the call fetches nothing."""
    for lead, span in INSTALL_HEADS.get(manager, []):
        if tuple(words[: len(lead)]) == lead:
            return span
    return None


def parse_pacman(argv: list[str]) -> Request:
    """Targets of pacman -S/-U (and AUR helpers); reads (-Ss, -Qi, ...) give nothing."""
    letters = ""
    targets: list[str] = []
    skip = False
    for tok in argv:
        if skip:
            skip = False
        elif tok.startswith("--"):
            letters += LONG_OPS.get(tok.split("=")[0], "")
            skip = tok in PACMAN_VALUE_OPTS
        elif tok.startswith("-") and len(tok) > 1:
            letters += tok[1:]
            skip = tok in PACMAN_VALUE_OPTS
        else:
            targets.append(tok)
    if set("QRDFT") & set(letters):
        return Request()
    installing = ("S" in letters or "U" in letters) and not PACMAN_READ_ONLY & set(letters)
    if installing or not letters:  # yay/paru with bare words search and offer to install
        return Request(names=[n for t in targets if (n := pacman_name(t))])
    return Request()


def pacman_name(target: str) -> str | None:
    """Package name of a pacman target: repo/pkg, a .pkg.tar file, or a plain name."""
    base = target.rsplit("/", 1)[-1]
    if ".pkg.tar" in base:
        found = PKG_FILE.match(base)
        return found.group(1) if found else None
    return re.sub(r"[<>=].*$", "", base) or None


def request_for(inv: Invocation, cwd: str = ".") -> Request:
    """Request of one invocation."""
    if inv.manager in PACMAN_LIKE:
        return parse_pacman(inv.argv)
    return parse_pip_like(inv.manager, inv.argv, cwd)


def tokens(command: str) -> list[str]:
    """shlex tokens with ; && | ( ) and newlines kept as separator tokens."""
    lex = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>\n")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = ""
    try:
        return list(lex)
    except ValueError:  # unbalanced quote: split on whitespace rather than miss an install
        return command.split()


def strip_wrappers(seg: list[str]) -> list[str]:
    """Drop leading VAR=x assignments and sudo/env/time-style prefixes."""
    while seg:
        head = program(seg[0])
        if re.match(r"^[A-Za-z_]\w*=", seg[0]):
            seg = seg[1:]
        elif head in WRAPPERS:
            rest, takes = seg[1:], WRAPPER_VALUE.get(head, set())
            while rest and (rest[0].startswith("-") or re.match(r"^[A-Za-z_]\w*=", rest[0])):
                rest = rest[2:] if rest[0] in takes else rest[1:]
            if head == "timeout" and rest:
                rest = rest[1:]
            seg = rest
        else:
            break
    return seg


def invocation(seg: list[str]) -> Invocation | None:
    """The package-manager call a segment makes, if any."""
    seg = strip_wrappers(seg)
    if not seg:
        return None
    head, rest = program(seg[0]), seg[1:]
    if head == "python" and rest[:1] == ["-m"] and len(rest) > 1:
        head, rest = program(rest[1]), rest[2:]
    if head in PIP_LIKE | PACMAN_LIKE:
        return Invocation(head, rest)
    return Invocation("uvx", rest) if head == "uvx" else None


def parse_command(command: str, depth: int = 0) -> list[Invocation]:
    """Every package-manager call in a Bash command line, including bash -c / eval / $(...) bodies."""
    found: list[Invocation] = []
    segments: list[list[str]] = [[]]
    for tok in tokens(command):
        if tok in SEGMENT_END or set(tok) <= set(";&|()\n"):
            segments.append([])
        else:
            segments[-1].append(tok)
    for seg in segments:
        if inv := invocation(seg):
            found.append(inv)
        bare = strip_wrappers(seg)
        if depth < MAX_DEPTH and bare and program(bare[0]) in {"bash", "sh", "zsh", "dash", "eval"}:
            body = bare[1:] if program(bare[0]) == "eval" else _dash_c(bare[1:])
            for text in body:
                found += parse_command(text, depth + 1)
    if depth < MAX_DEPTH:
        for inner in re.findall(r"\$\(([^()]*)\)|`([^`]*)`", command):
            for text in inner:
                if text:
                    found += parse_command(text, depth + 1)
    unique = {(i.manager, tuple(i.argv)): i for i in found}
    return list(unique.values())


def _dash_c(args: list[str]) -> list[str]:
    """The script after a `-c` flag (also -lc, -ic) of a shell command."""
    for i, tok in enumerate(args):
        if re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", tok) and i + 1 < len(args):
            return [args[i + 1]]
    return []
