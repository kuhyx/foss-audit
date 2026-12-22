"""The browser version's classifier: pasted command output in, page data out."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from foss_audit import web

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import site_data

PACMAN = """Name            : foo
Licenses        : MIT  Apache-2.0
Required By     : None
Optional For    : None
Install Reason  : Explicitly installed

Name            : discord
Licenses        : custom
Required By     : foo
Install Reason  : Installed as a dependency for another package
Packager        : Unknown Packager
"""
RPM = (
    "bash\t5.3-1\tGPL-3.0-or-later\thttps://x.org\n"
    "gpg-pubkey\t1\tpubkey\t(none)\n"
    "tool\t1-1\tASL 2.0 and MIT\t(none)\n"
)
PIP = json.dumps([{"name": "six", "version": "1.0", "license": "MIT", "url": ""}])
NPM = json.dumps(
    {"dependencies": {"left-pad": {"version": "1.3.0", "license": "WTFPL", "homepage": "https://x.org"}}}
)


def run(text: str, stored: str = "{}") -> dict:
    catalog = json.dumps(site_data.catalog())
    return json.loads(web.handle(text, stored, catalog))


@pytest.mark.parametrize(
    ("text", "kind", "count"), [(PACMAN, "pacman", 2), (RPM, "rpm", 2), (PIP, "pip", 1), (NPM, "npm", 1)]
)
def test_each_paste_is_recognised(text: str, kind: str, count: int) -> None:
    result = run(f"$ some command\n{text}" if text.startswith(("[", "{")) else text)
    assert (result["kind"], result["added"], len(result["items"])) == (kind, count, count)
    assert set(result["removes"]) == {item["id"] for item in result["items"]}


def test_pacman_rows_carry_verdicts_and_commands() -> None:
    result = run(PACMAN)
    items = {item["name"]: item for item in result["items"]}
    assert items["foo"]["verdict"] == "foss"
    assert items["discord"]["verdict"] == "nonfree"
    assert items["discord"]["source"] == "aur"
    assert result["removes"][items["foo"]["id"]]["removeCommand"] == "sudo pacman -Rns foo"


def test_a_second_kind_adds_to_the_first() -> None:
    first = run(PIP)
    both = run(NPM, json.dumps(first["rows"]))
    assert {item["name"] for item in both["items"]} == {"six", "left-pad"}


@pytest.mark.parametrize("text", ["hello", '[{"name": "x"', "[]"])
def test_unreadable_pastes_say_why(text: str) -> None:
    assert run(text)["error"]


def test_the_sample_is_classified_into_every_verdict() -> None:
    result = run(site_data.sample_text())
    assert {"foss", "foss-partial", "nonfree"} <= {item["verdict"] for item in result["items"]}
