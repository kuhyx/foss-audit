#!/usr/bin/env python3
"""Write app/assets/data/own.json: the licences of kuhy's own phone apps.

The verdict comes from the LICENSE files of the checkouts in ~/src. A public
repo is listed by package id. This repo is public too, so a private one is only
printed: one rule for all ids under CATCH_ALL stands for it, for the test slots
(com.kuhy.slotN hold a build of any app) and for builds with an id suffix. That
rule is written only when every one of those apps has the same licence.
Exit 1: an app has no licence, or not the shared one; its repo is printed.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from foss_audit.own_license import REPO_SLUG, declared_license, kuhy_repos  # noqa: E402

OUT = ROOT / "app/assets/data/own.json"
PREFIXES = ("com.kuhy.", "dev.kuhy.", "com.kadonoakari.", "io.itch.kuhyx.")
CATCH_ALL = ("com.kuhy.", "dev.kuhy.")
APP_ID = re.compile(
    r"""(?:applicationId\s*=?\s*|<manifest[^>]*\spackage=|package/unique_name=)["']([\w.]+)["']"""
)
APP_FILES = ("*build.gradle", "*build.gradle.kts", "*AndroidManifest.xml", "*export_presets.cfg")


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False).stdout


def app_ids(repo: Path) -> set[str]:
    """The ids of kuhy's apps that the tracked files of a checkout build."""
    files = [repo / rel for rel in _git(repo, "ls-files", "-z", "--", *APP_FILES).split("\0") if rel]
    found = {
        match
        for path in files
        if path.is_file()
        for match in APP_ID.findall(path.read_text(errors="replace"))
    }
    return {found_id for found_id in found if found_id.startswith(PREFIXES)}


def table(repos: Iterable[Path], public: set[str]) -> tuple[dict[str, list[str]], list[str]]:
    """(rows by id or glob, what stops the catch-all rule)."""
    rows: dict[str, list[str]] = {}
    shared: dict[str, set[str]] = {}
    for repo in repos:
        ids = app_ids(repo)
        if not ids:
            continue
        licence = declared_license(repo, repo)
        slug = REPO_SLUG.search(_git(repo, "remote", "get-url", "origin"))
        if slug and slug.group(1) in public:
            rows |= {app: [slug.group(1), licence] for app in ids}
        if any(app.startswith(CATCH_ALL) for app in ids):
            shared.setdefault(licence, set()).add(repo.name)
    rows = dict(sorted(rows.items()))
    if len(shared) == 1 and "" not in shared:
        return rows | {f"{prefix}*": ["", *shared] for prefix in CATCH_ALL}, []
    problems = [f"{licence or 'no licence'}: {', '.join(sorted(names))}" for licence, names in shared.items()]
    return rows, sorted(problems, key=str.lower)


def main() -> int:
    """Ask GitHub which repos are public, then write the table."""
    listing = ["gh", "repo", "list", "kuhyx", "--visibility", "public", "--limit", "500", "--json", "name"]
    reply = subprocess.run(listing, capture_output=True, text=True, check=True).stdout
    rows, problems = table(kuhy_repos(), {repo["name"] for repo in json.loads(reply)})
    lines = ",\n".join(f"    {json.dumps(app)}: {json.dumps(row)}" for app, row in rows.items())
    OUT.write_text(f'{{\n  "prefixes": {json.dumps(PREFIXES)},\n  "repos": {{\n{lines}\n  }}\n}}\n')
    sys.stdout.write(f"{OUT}: {len(rows)} rows\n")
    sys.stderr.writelines(f"{problem}\n" for problem in problems)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
