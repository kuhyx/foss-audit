"""A ~/.local/bin wrapper around an installed pacman program takes that package's license."""

from pathlib import Path

import pytest

from foss_audit import exec_wrapper


def wrapper(tmp_path: Path, body: str, name: str = "keepassxc") -> Path:
    script = tmp_path / name
    script.write_text(f"#!/bin/sh\n{body}\n")
    return script


@pytest.fixture(autouse=True)
def packages(monkeypatch: pytest.MonkeyPatch) -> None:
    owned = {
        "/usr/bin/keepassxc": ("keepassxc", "GPL-2.0-only OR GPL-3.0-only"),
        "/usr/bin/steam": ("steam", "LicenseRef-steam-subscriber-agreement"),
        "/usr/bin/python3": ("python", "PSF-2.0"),
    }
    monkeypatch.setattr(exec_wrapper, "package_of", lambda program: owned.get(str(program)))


def test_wrapper_takes_the_license_of_the_program_it_starts(tmp_path: Path) -> None:
    script = wrapper(tmp_path, 'export LD_PRELOAD=/x.so\nexec /usr/bin/keepassxc "$@"')
    item = exec_wrapper.wrapper_item(script, script, tmp_path)
    assert item is not None
    assert (item.verdict, item.own, item.loose) == ("foss", True, False)
    assert item.license == "GPL-2.0-only OR GPL-3.0-only"
    assert item.reason == "wrapper, execs /usr/bin/keepassxc (package keepassxc)"


def test_wrapper_around_a_nonfree_program_stays_nonfree(tmp_path: Path) -> None:
    script = wrapper(tmp_path, 'exec /usr/bin/steam "$@"', "steam")
    item = exec_wrapper.wrapper_item(script, script, tmp_path)
    assert item is not None
    assert item.verdict == "nonfree"


@pytest.mark.parametrize(
    "body",
    ['exec /usr/bin/python3 /opt/tool.py "$@"', "exec /usr/bin/unowned", 'exec "unbalanced', "echo hi"],
)
def test_a_program_of_its_own_gets_no_package_license(tmp_path: Path, body: str) -> None:
    script = wrapper(tmp_path, body, "tool")
    assert exec_wrapper.wrapper_item(script, script, tmp_path) is None
