"""`python -m foss_audit.banned`: check, check-bash, approve, ban, pacman-hook, print-pacman-hook, install."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from foss_audit import curated_files
from foss_audit.banned import approvals, check, hook, install, pacman_hook, parse
from foss_audit.banned.rules import CURATED_PATH, Banned, BannedConfigError, norm

DEFAULT_REPO = Path.home() / "src" / "foss-audit"


def cmd_check(args: argparse.Namespace) -> int:
    """Shim entry: fail closed (3) when the list cannot be read, 1 when refused, 0 to proceed."""
    try:
        banned = Banned.load(args.curated)
    except BannedConfigError as err:
        sys.stderr.write(f"foss-audit: {err}\nfoss-audit: failing closed, nothing was run.\n")
        return 3
    try:
        return check.run_shim_check(args.manager, args.argv, args.approvals, banned)
    except Exception as err:  # noqa: BLE001 - a broken item count must not wave an install through
        sys.stderr.write(
            f"foss-audit: {type(err).__name__}: {err}\nfoss-audit: failing closed, nothing was run.\n"
        )
        return 3


def cmd_check_bash(args: argparse.Namespace) -> int:
    """Claude hook entry: fail open (0 + a stderr warning) on any breakage."""
    try:
        event = json.load(sys.stdin)
        text, shown = hook.decide(event, Banned.load(args.curated), args.approvals)
    except Exception as err:  # noqa: BLE001 - a broken checker must not stop every Bash call
        sys.stderr.write(f"foss-audit hook: {type(err).__name__}: {err}; allowing this call\n")
        return 0
    if text:
        sys.stderr.write(shown + "\n")
        sys.stdout.write(hook.deny(text) + "\n")
    return 0


def cmd_approve(args: argparse.Namespace) -> int:
    name = args.package
    if not name or any(c in name for c in "*?[] "):
        sys.stderr.write("approve takes one exact package name, no wildcards\n")
        return 2
    banned = Banned.load(args.curated)
    blocks = banned.blocks([name], [], "pip")
    if not blocks:
        sys.stdout.write(f"{norm(name)} is not banned; nothing to approve\n")
        return 0
    text = check.banner(check.with_command(banned, blocks), "approve")
    return 0 if approvals.prompt_approve(name, args.approvals, text) else 1


def cmd_ban(args: argparse.Namespace) -> int:
    """Add one glob to `banned.patterns` in data/curated/ (the only way a rule gets added)."""
    glob = args.glob.strip()
    if not glob or not args.reason.strip():
        sys.stderr.write("ban needs a glob and a --reason\n")
        return 2
    target = curated_files.file_with(args.curated, "banned")
    text = target.read_text()
    marker = '"patterns": [\n'
    start = text.index('"banned"')
    at = text.index(marker, start) + len(marker)
    if any(g == glob for g, _ in Banned.load(args.curated).patterns):
        sys.stdout.write(f"{glob} is already banned\n")
        return 0
    entry = f'      {{"glob": {json.dumps(glob)}, "reason": {json.dumps(args.reason)}}},\n'
    target.write_text(text[:at] + entry + text[at:])
    Banned.load(args.curated)
    sys.stdout.write(f"banned {glob}\n")
    return 0


def cmd_pacman_hook(args: argparse.Namespace) -> int:
    """libalpm PreTransaction hook (root, targets on stdin): fails closed; writes nothing."""
    try:
        banned = Banned.load(args.curated)
    except BannedConfigError as err:
        sys.stderr.write(f"foss-audit: {err}\nfoss-audit: failing closed.\n")
        return 3
    names = [line.strip() for line in sys.stdin if line.strip()]
    blocks = check.unapproved(banned, [parse.Invocation("pacman", ["-S", *names])], ".", args.approvals, {})
    if blocks:
        sys.stderr.write(check.banner(blocks, "pacman hook") + "\n")
        return 1
    return 0


def cmd_print_pacman_hook(args: argparse.Namespace) -> int:
    if args.cap:
        body = pacman_hook.render_cap(args.repo, os.getuid())
    else:
        body = pacman_hook.render(Banned.load(args.curated), args.repo, args.approvals, args.curated)
    sys.stdout.write(body if args.raw else pacman_hook.instructions(body, cap=args.cap))
    return 0


def cmd_install(args: argparse.Namespace) -> int:
    for line in install.run(args.repo, dry=args.dry_run):
        sys.stdout.write(line + "\n")
    return 0


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="python -m foss_audit.banned")
    top.add_argument("--curated", type=Path, default=CURATED_PATH, help=argparse.SUPPRESS)
    top.add_argument(
        "--repo", type=Path, default=DEFAULT_REPO, help="foss-audit checkout the shims and hooks run from"
    )
    top.add_argument("--approvals", type=Path, default=approvals.default_path(), help=argparse.SUPPRESS)
    sub = top.add_subparsers(dest="cmd", required=True)
    one = sub.add_parser("check", help="shim: refuse a banned install")
    one.add_argument("manager")
    one.add_argument("argv", nargs=argparse.REMAINDER)
    one.set_defaults(fn=cmd_check)
    sub.add_parser("check-bash", help="Claude PreToolUse hook (JSON on stdin)").set_defaults(
        fn=cmd_check_bash
    )
    app = sub.add_parser("approve", help="approve ONE package for one hour (real terminal only)")
    app.add_argument("package")
    app.set_defaults(fn=cmd_approve)
    ban = sub.add_parser("ban", help="add a glob to the banned list")
    ban.add_argument("glob")
    ban.add_argument("--reason", required=True)
    ban.set_defaults(fn=cmd_ban)
    sub.add_parser("pacman-hook", help="libalpm PreTransaction hook").set_defaults(fn=cmd_pacman_hook)
    show = sub.add_parser("print-pacman-hook", help="print /etc/pacman.d/hooks file and its install command")
    show.add_argument("--raw", action="store_true", help="only the file body")
    show.add_argument("--cap", action="store_true", help="the item-cap hook instead of the ban-list one")
    show.set_defaults(fn=cmd_print_pacman_hook)
    inst = sub.add_parser(
        "install", help="write the PATH shims, the Claude hook shim and its settings.json entry"
    )
    inst.add_argument("--dry-run", action="store_true")
    inst.set_defaults(fn=cmd_install)
    return top


def main(argv: list[str]) -> int:
    args = parser().parse_args(argv)
    if args.cmd == "check" and args.argv[:1] == ["--"]:
        args.argv = args.argv[1:]
    return int(args.fn(args))
