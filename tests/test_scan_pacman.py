"""pacman/AUR scanner, with subprocess faked out."""

from __future__ import annotations

import subprocess
from typing import Any

import pytest

from foss_audit import scan_pacman
from foss_audit.scan_pacman import owned_by_pacman, parse_expac


def fake_run(outputs: dict[str, tuple[int, str, str]]) -> Any:
    """subprocess.run stand-in keyed by the command's first two words."""

    def run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        code, out, err = outputs[" ".join(cmd[:2])]
        return subprocess.CompletedProcess(cmd, code, out, err)

    return run


def test_parse_expac_sets_source_flags_and_own() -> None:
    lines = [
        "vim\t9.1-1\tVim\thttps://vim.org\t",
        "yay\t12-1\tGPL-3.0-or-later\thttps://github.com/Jguer/yay\t",
        "todo-flutter\t1-1\tcustom\thttps://github.com/kuhyx/todo\t",
        "zlib\t1.3-1\tZlib\thttps://zlib.net\tvim|yay",
        "lonely",
    ]
    items = parse_expac(lines, explicit={"vim", "yay"}, foreign={"yay", "todo-flutter"}, orphans={"zlib"})
    by = {i.name: i for i in items}
    assert by["yay"].source == "aur"
    assert by["vim"].explicit
    assert not by["zlib"].explicit
    assert by["zlib"].orphan
    assert by["zlib"].requiredBy == ["vim", "yay"]
    assert (by["todo-flutter"].verdict, by["todo-flutter"].own) == ("nonfree", True)
    assert not by["yay"].own
    assert by["vim"].removeCommand == "sudo pacman -Rns vim"
    assert by["lonely"].version is None
    assert by["lonely"].url is None


def test_scan_runs_all_queries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        subprocess,
        "run",
        fake_run(
            {
                "expac -Q": (0, "vim\t9\tVim\t\t\nzlib\t1\tZlib\t\tvim\n", ""),
                "pacman -Qqe": (0, "vim\n", ""),
                "pacman -Qqm": (0, "", ""),
                "pacman -Qdtq": (1, "", ""),  # exit 1 = no orphans, not an error
            },
        ),
    )
    items = scan_pacman.scan()
    assert [i.name for i in items] == ["vim", "zlib"]


def test_scan_raises_on_real_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", fake_run({"expac -Q": (2, "", "database locked")}))
    with pytest.raises(RuntimeError, match="database locked"):
        scan_pacman.scan()


def test_owned_by_pacman(monkeypatch: pytest.MonkeyPatch) -> None:
    assert owned_by_pacman([]) == set()
    monkeypatch.setattr(
        subprocess,
        "run",
        fake_run({"pacman -Qqo": (1, "cuda\n", "error: No package owns /opt/x\n")}),
    )
    assert owned_by_pacman(["/opt/cuda", "/opt/x"]) == {"/opt/cuda"}


def test_owned_by_pacman_matches_whole_error_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    """An unowned `pacman.orig` must not make its owned neighbour `pacman` look unowned."""
    err = "error: No package owns /usr/bin/pacman.orig\nwarning: unrelated\n"
    monkeypatch.setattr(subprocess, "run", fake_run({"pacman -Qqo": (1, "pacman\n", err)}))
    assert owned_by_pacman(["/usr/bin/pacman", "/usr/bin/pacman.orig"]) == {"/usr/bin/pacman"}


def _aur(name: str, lic: str, url: str) -> str:
    return f"{name}\t1-1\t{lic}\t{url}\t"


def test_vcs_package_takes_its_repo_twins_license(monkeypatch: pytest.MonkeyPatch) -> None:
    """2026-12-07: mesa-git said only `custom`; Arch's mesa (same upstream) is MIT."""
    items = parse_expac(
        [
            _aur("mesa-git", "custom", "https://www.mesa3d.org"),
            _aur("other-git", "custom", "https://a.example"),  # twin is another project
            _aur("gone-git", "", "https://g.example"),  # no twin in the repos
            _aur("shut-git", "LicenseRef-proprietary", "https://s.example"),  # says non-free: kept
            _aur("free-git", "MIT", "https://f.example"),  # already clear
            _aur("bad-git", "custom", "https://b.example"),  # twin non-free too
            _aur("-git", "custom", ""),  # just the suffix: no base
            _aur("plain", "custom", ""),
        ],
        explicit=set(),
        foreign={"mesa-git", "other-git", "gone-git", "shut-git", "free-git", "bad-git", "-git", "plain"},
        orphans=set(),
    )
    sync = "mesa\tMIT AND SGI-B-2.0\thttps://www.mesa3d.org/\nmesa\tGPL\tx\nother\tMIT\thttps://b.example\nbad\tcustom\thttps://b.example\n"
    seen: list[list[str]] = []

    def run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 1, sync, "error: package 'gone' was not found")

    monkeypatch.setattr(subprocess, "run", run)
    scan_pacman.apply_vcs_twins(items)
    by = {i.name: i for i in items}
    assert seen[0][-4:] == ["bad", "gone", "mesa", "other"]
    assert by["mesa-git"].verdict == "foss"
    assert "repo package mesa" in by["mesa-git"].reason and "says custom" in by["mesa-git"].reason
    assert by["mesa-git"].license == "custom"
    for name in ("other-git", "gone-git", "shut-git", "bad-git", "-git", "plain"):
        assert by[name].verdict == "nonfree", name
    assert by["free-git"].verdict == "foss"


def test_vcs_twin_with_free_form_license_keeps_the_classifier_note(monkeypatch: pytest.MonkeyPatch) -> None:
    items = parse_expac([_aur("pd-git", "", "https://p.example")], set(), {"pd-git"}, set())
    sync = "pd\tPublic Domain\thttps://p.example\n"
    monkeypatch.setattr(subprocess, "run", fake_run({"expac -S": (0, sync, "")}))
    scan_pacman.apply_vcs_twins(items)
    assert items[0].verdict == "foss"
    assert items[0].reason.endswith("; free-form CC/public-domain wording")
    assert "says nothing" in items[0].reason


def test_no_vcs_candidates_asks_no_sync_database(monkeypatch: pytest.MonkeyPatch) -> None:
    items = parse_expac([_aur("plain", "custom", "")], set(), {"plain"}, set())
    monkeypatch.setattr(subprocess, "run", fake_run({}))  # any call would raise KeyError
    scan_pacman.apply_vcs_twins(items)
    assert items[0].verdict == "nonfree"
