"""scan_browser_cache: browser builds judged by Widevine / Google Chrome ABOUT, Electron zips by file list."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from foss_audit import scan, scan_browser_cache
from foss_audit import scan_browser_cache as browser


@pytest.fixture
def cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(browser, "HOME", tmp_path)
    monkeypatch.setattr(browser, "CACHE", tmp_path / ".cache")
    return tmp_path / ".cache"


def tree(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    return root


def make_zip(path: Path, members: list[str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for member in members:
            archive.writestr(member, "x")
    return path


def by_name(items: list) -> dict:
    return {i.name: i for i in items}


def test_registered() -> None:
    assert scan.SCANNERS["browser-cache"] is scan_browser_cache.scan_browser_cache


def test_trees(cache: Path) -> None:
    pw = cache / "ms-playwright"
    tree(
        pw / "chromium_headless_shell-1255/chrome-headless-shell-linux64",
        {
            "ABOUT": "Google Chrome\n\nCopyright 2026 Google LLC.",
            "chrome-headless-shell": "",
        },
    )
    tree(pw / "chromium-1200/chrome-linux64", {"ABOUT": "Google Chrome for Testing\n", "chrome": ""})
    tree(pw / "chromium-1100/chrome-linux", {"chrome": ""})
    tree(pw / "ffmpeg-1013", {"ffmpeg-linux": "", "COPYING.LGPLv2.1": ""})
    tree(pw / "webkit-2140", {"pw_run.sh": ""})
    tree(pw / "firefox-1466/firefox", {"firefox": ""})
    tree(pw / ".links", {"x": ""})
    tree(
        cache / "puppeteer/chrome/linux-131.0.6778.85/chrome-linux64",
        {"chrome": "", "WidevineCdm/manifest.json": ""},
    )
    tree(cache / "chrome-devtools-mcp/chrome-profile/Default", {"Preferences": "{}"})
    tree(cache / "chrome-devtools-mcp/profile2", {"WidevineCdm/4.10/libwidevinecdm.so": ""})
    (cache / "ms-playwright/stray.txt").write_text("")
    items = by_name(browser.scan_browser_cache())
    shell = items["ms-playwright/chromium_headless_shell-1255"]
    assert (shell.verdict, shell.license, shell.version) == ("foss", "BSD-3-Clause", "1255")
    assert shell.removeCommand == "rm -rf ~/.cache/ms-playwright/chromium_headless_shell-1255"
    assert shell.source == "browser-cache"
    cft = items["ms-playwright/chromium-1200"]
    assert (cft.verdict, cft.license) == ("nonfree", "LicenseRef-Google-Chrome")
    assert items["ms-playwright/chromium-1100"].verdict == "foss"
    assert items["ms-playwright/ffmpeg-1013"].license == "LGPL-2.1-or-later"
    assert items["ms-playwright/webkit-2140"].verdict == "foss"
    assert items["ms-playwright/firefox-1466"].license == "MPL-2.0"
    pup = items["puppeteer/chrome/linux-131.0.6778.85"]
    assert (pup.verdict, pup.version) == ("nonfree", "131.0.6778.85")
    assert "Widevine (WidevineCdm)" in pup.reason
    mcp = items["chrome-devtools-mcp/profile2"]
    assert (mcp.verdict, mcp.version) == ("nonfree", None)
    assert "chrome-devtools-mcp/chrome-profile" not in items
    assert len(items) == 8


def test_electron_zips(cache: Path) -> None:
    root = cache / "electron"
    make_zip(root / ("a" * 64) / "electron-v35.4.0-linux-x64.zip", ["electron", "LICENSE", "resources/x"])
    make_zip(root / ("b" * 64) / "electron-v10.1.3-linux-x64.zip", ["electron"])
    flat = "httpsgithub.comelectronelectronreleasesdownloadv9.0.0electron-v9.0.0-linux-x64.zip"
    make_zip(root / flat, ["electron"])
    (root / "httpsgithub.comelectronelectronreleasesdownloadv9.0.0SHASUMS256.txt").write_text("")
    make_zip(
        root / ("c" * 64) / "electron-v20.0.0-win32-x64.zip", ["WidevineCdm/manifest.json", "electron.exe"]
    )
    (root / ("d" * 64)).mkdir()
    make_zip(root / "random.zip", ["x"])
    (root / ("d" * 64) / "chromedriver-v20.0.0-linux-x64.zip").write_text("not a zip")
    items = by_name(browser.scan_browser_cache())
    linux = items["electron linux-x64"]
    assert (linux.verdict, linux.license, linux.version) == ("foss", "MIT", "35.4.0, 10.1.3, 9.0.0")
    assert linux.removeCommand == (
        f"rm -rf ~/.cache/electron/{'a' * 64} ~/.cache/electron/{'b' * 64} ~/.cache/electron/{flat}"
    )
    win = items["electron win32-x64"]
    assert (win.verdict, win.license) == ("nonfree", "LicenseRef-Widevine")
    assert win.reason.startswith("bundles Widevine (20.0.0: WidevineCdm)")
    driver = items["chromedriver linux-x64"]
    assert driver.verdict == "foss" and "unreadable zip chromedriver-v20.0.0-linux-x64.zip" in driver.note
    assert len(items) == 3
