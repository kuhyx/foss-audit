"""scan_cache_nuget: licenses from each .nuspec, URL mapping, used_by, remove commands (no network)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from foss_audit import cache_common, scan, scan_cache_nuget, scan_cache_nuget_upstream, upstream_license
from foss_audit import scan_cache_nuget as nuget

MIT = "MIT License\n\nPermission is hereby granted, free of charge, to any person...\n"
NS = "http://schemas.microsoft.com/packaging/2013/05/nuspec.xsd"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(nuget, "HOME", tmp_path)
    monkeypatch.setattr(nuget, "NUGET", tmp_path / ".nuget/packages")
    monkeypatch.setattr(nuget, "SRC", tmp_path / "src")
    return tmp_path


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> dict[str, bytes]:
    """Canned responses by URL; any other URL fails like an offline fetch."""
    answers: dict[str, bytes] = {}

    def fetch(url: str) -> bytes:
        if url not in answers:
            raise OSError(f"offline: {url}")
        return answers[url]

    monkeypatch.setattr(cache_common, "fetch_cached", fetch)
    monkeypatch.setattr(scan_cache_nuget_upstream.http_fetch, "get", lambda url, _t: fetch(url))
    monkeypatch.setattr(upstream_license, "upstream_license", lambda url, ref="": ("", f"offline: {url}"))
    return answers


def package(home: Path, pid: str, version: str, meta: str = "", files: dict[str, str] | None = None) -> Path:
    folder = home / ".nuget/packages" / pid / version
    folder.mkdir(parents=True)
    xml = f'<?xml version="1.0"?><package xmlns="{NS}"><metadata><id>{pid}</id>{meta}</metadata></package>'
    (folder / f"{pid}.nuspec").write_text(xml)
    for name, text in (files or {}).items():
        (folder / name).write_text(text)
    return folder


def by_name(items: list) -> dict:
    return {i.name: i for i in items}


def test_registered() -> None:
    assert scan.SCANNERS["nuget-cache"] is scan_cache_nuget.scan_nuget_cache


def test_expression_file_and_known_urls(home: Path, web: dict[str, bytes]) -> None:
    package(
        home, "a", "1.0.0", '<license type="expression">MIT</license><projectUrl>https://a.dev</projectUrl>'
    )
    package(home, "b", "1.0.0", '<license type="file">LICENSE.md</license>', {"LICENSE.md": MIT})
    package(home, "c", "4.3.0", "<licenseUrl>http://go.microsoft.com/fwlink/?LinkId=329770</licenseUrl>")
    package(home, "d", "1.0.0", "<licenseUrl>https://licenses.nuget.org/Apache-2.0</licenseUrl>")
    package(home, "e", "1.0.0", "<licenseUrl>https://opensource.org/licenses/BSD-3-Clause.php</licenseUrl>")
    package(home, "f", "1.0.0", "<licenseUrl>https://aka.ms/WinSDKLicenseURL</licenseUrl>")
    package(home, "g", "1.9.0", "<licenseUrl>https://www.bouncycastle.org/csharp/licence.html</licenseUrl>")
    items = by_name(nuget.scan_nuget_cache())
    assert (items["a"].verdict, items["a"].license, items["a"].url) == ("foss", "MIT", "https://a.dev")
    assert items["a"].removeCommand == "rm -rf ~/.nuget/packages/a/1.0.0"
    assert items["a"].source == "nuget-cache"
    assert items["b"].license == "MIT" and "license file LICENSE.md" in items["b"].note
    assert (items["c"].verdict, items["c"].license) == ("nonfree", nuget.MS_EULA)
    assert (items["d"].license, items["e"].license) == ("Apache-2.0", "BSD-3-Clause")
    assert items["f"].verdict == "nonfree"
    assert (items["g"].verdict, items["g"].license) == ("foss", "MIT")


def test_license_texts(home: Path, web: dict[str, bytes]) -> None:
    eula = "MICROSOFT SOFTWARE LICENSE TERMS\nMICROSOFT .NET LIBRARY\n"
    package(home, "ms", "1.0.0", '<license type="file">EULA.txt</license>', {"EULA.txt": eula})
    split = "Six Labors Split License Version 1.0\n"
    package(home, "six", "3.0.0", '<license type="file">LICENSE</license>', {"LICENSE": split})
    package(home, "plain", "1.0.0", "", {"COPYING": MIT})
    package(home, "bare", "1.0.0")
    # A license file that escapes the package, or is missing, falls through to the next places.
    escape = '<license type="file">../../x</license>'
    package(home, "esc", "1.0.0", escape, {"dotnet_library_license.txt": eula})
    package(home, "gone", "1.0.0", '<license type="file">NOPE</license>')
    package(home, "blank", "1.0.0", '<license type="file">L.txt</license>', {"L.txt": " "})
    items = by_name(nuget.scan_nuget_cache())
    assert items["ms"].license == "LicenseRef-Microsoft-EULA" and items["ms"].verdict == "nonfree"
    assert (items["six"].license, items["six"].verdict) == ("LicenseRef-SixLabors-Split", "nonfree")
    assert items["plain"].license == "MIT" and "LICENSE file in the package" in items["plain"].note
    assert "checked nuspec license, licenseUrl and LICENSE files" in items["bare"].reason
    assert items["esc"].license == "LicenseRef-Microsoft-EULA"
    assert items["gone"].license == items["blank"].license == ""


def test_other_urls_local_file_then_fetch(home: Path, web: dict[str, bytes]) -> None:
    blob = "https://github.com/o/r/blob/master/LICENSE?raw=true"
    web["https://raw.githubusercontent.com/o/r/master/LICENSE"] = MIT.encode()
    web["https://x.org/page"] = b"<!DOCTYPE html><html>MIT</html>"
    package(home, "local", "1.0.0", "<licenseUrl>https://x.org/l</licenseUrl>", {"License.txt": MIT})
    package(home, "fetched", "1.0.0", f"<licenseUrl>{blob}</licenseUrl>")
    package(home, "html", "1.0.0", "<licenseUrl>https://x.org/page</licenseUrl>")
    package(home, "offline", "1.0.0", "<licenseUrl>https://x.org/none</licenseUrl>")
    items = by_name(nuget.scan_nuget_cache())
    assert items["local"].license == "MIT"
    assert items["fetched"].license == "MIT" and f"license URL {blob}" in items["fetched"].note
    assert items["html"].license == "" and items["html"].verdict == "nonfree"
    assert "fetch failed" in items["offline"].reason


def test_versions_deps_and_broken_folders(home: Path, web: dict[str, bytes]) -> None:
    deps = (
        "<dependencies>"
        '<group targetFramework=".NETStandard1.0"><dependency id="Old.Eula" version="4.3.0"/></group>'
        '<group targetFramework="net8.0"><dependency id="Bad" version="1.0"/><dependency id=""/></group>'
        "</dependencies>"
    )
    package(
        home, "app", "1.0.0", '<license type="expression">MIT</license><projectUrl>https://old</projectUrl>'
    )
    package(
        home,
        "app",
        "2.0.0",
        f'<license type="expression">MIT</license><projectUrl>https://new</projectUrl>{deps}',
    )
    package(
        home, "bad", "1.0.0", "<licenseUrl>https://licenses.nuget.org/LicenseRef-Proprietary</licenseUrl>"
    )
    package(
        home, "old.eula", "4.3.0", "<licenseUrl>http://go.microsoft.com/fwlink/?LinkId=329770</licenseUrl>"
    )
    empty = home / ".nuget/packages/empty/1.0.0"
    empty.mkdir(parents=True)
    broken = package(home, "broken", "1.0.0")
    (broken / "broken.nuspec").write_text("<package><metadata>")
    (home / ".nuget/packages/.tools/x").mkdir(parents=True)
    (home / ".nuget/packages/loose.txt").write_text("")
    items = by_name(nuget.scan_nuget_cache())
    app = items["app"]
    assert (app.verdict, app.version, app.url) == ("foss-partial", "2.0.0, 1.0.0", "https://new")
    assert app.reason == "depends on non-free bad"
    assert app.removeCommand == "rm -rf ~/.nuget/packages/app/2.0.0 ~/.nuget/packages/app/1.0.0"
    assert "no .nuspec" in items["empty"].reason
    assert "unreadable broken.nuspec" in items["broken"].reason
    assert ".tools" not in items


def test_project_users(home: Path, web: dict[str, bytes]) -> None:
    package(home, "newtonsoft.json", "13.0.1", '<license type="expression">MIT</license>')
    package(home, "serilog", "3.0.0", '<license type="expression">Apache-2.0</license>')
    proj = home / "src/game/App/App.csproj"
    proj.parent.mkdir(parents=True)
    proj.write_text('<Project><ItemGroup><PackageReference Include="Newtonsoft.Json"/></ItemGroup></Project>')
    lock = home / "src/tool/packages.lock.json"
    lock.parent.mkdir(parents=True)
    lock.write_text(
        json.dumps({"version": 1, "dependencies": {"net8.0": {"Serilog": {"type": "Direct"}}}}, indent=2)
    )
    unreadable = home / "src/tool/x.csproj"
    unreadable.write_text("")
    unreadable.chmod(0)
    items = by_name(nuget.scan_nuget_cache())
    assert items["newtonsoft.json"].requiredBy == ["~/src/game"]
    assert items["newtonsoft.json"].removeVia == "cache only: ~/src/game restore it again"
    assert items["serilog"].requiredBy == ["~/src/tool"]


SHA = "bca4aee1c349985b0119eed24aba83e2dd63492d"
OTHER = "0" * 40


def search(*repos: tuple[str, bool]) -> bytes:
    items = [{"repository": {"html_url": url, "fork": fork}} for url, fork in repos]
    return json.dumps({"total_count": len(items), "items": items}).encode()


def test_no_license_metadata_asks_the_nuspec_repository(
    home: Path, web: dict[str, bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[tuple[str, str]] = []

    def upstream(url: str, ref: str = "") -> tuple[str, str]:
        asked.append((url, ref))
        return (
            ("Apache-2.0", f"upstream {url} {ref or 'HEAD'}: LICENSE file")
            if "nolicense" not in url
            else ("", "none")
        )

    monkeypatch.setattr(upstream_license, "upstream_license", upstream)
    # Commit only (HidSharpCore 1.3.0): GitHub's commit search names the one non-fork repository.
    package(home, "hid", "1.3.0", f'<repository type="git" commit="{SHA}" />')
    web[scan_cache_nuget_upstream.COMMIT_SEARCH.format(sha=SHA)] = search(
        ("https://github.com/OpenTabletDriver/HIDSharpCore", False), ("https://github.com/me/fork", True)
    )
    package(
        home, "url", "2.0.0", '<repository type="git" url="https://github.com/o/r.git" commit="abc123" />'
    )
    package(home, "proj", "1.0.0", "<projectUrl>https://github.com/o/p</projectUrl>")
    # Ambiguous or failed searches and an unlicensed project answer nothing, and say what was checked.
    package(home, "many", "1.0.0", f'<repository type="git" commit="{OTHER}" />')
    web[scan_cache_nuget_upstream.COMMIT_SEARCH.format(sha=OTHER)] = search(
        ("https://github.com/a/x", False), ("https://github.com/b/x", False)
    )
    package(home, "offline", "1.0.0", f'<repository type="git" commit="{"1" * 40}" />')
    package(
        home,
        "bare",
        "1.0.0",
        '<repository type="git" commit="short" /><projectUrl>https://x.dev</projectUrl>',
    )
    package(home, "unlic", "1.0.0", "<projectUrl>https://github.com/o/nolicense</projectUrl>")
    items = by_name(nuget.scan_nuget_cache())
    assert (items["hid"].verdict, items["hid"].license) == ("foss", "Apache-2.0")
    assert "found by GitHub commit search" in items["hid"].note
    assert ("https://github.com/OpenTabletDriver/HIDSharpCore", SHA) in asked
    assert ("https://github.com/o/r", "abc123") in asked
    assert items["proj"].license == "Apache-2.0" and "(default branch, not 1.0.0)" in items["proj"].note
    assert items["many"].license == "" and "2 non-fork repositories" in items["many"].reason
    assert items["offline"].license == "" and "commit search for 1111111111 failed" in items["offline"].reason
    assert items["bare"].license == "" and "no repository or forge projectUrl" in items["bare"].reason
    assert items["unlic"].license == "" and "none (default branch, not 1.0.0)" in items["unlic"].reason
    assert {u for u, _ in asked} == {
        "https://github.com/OpenTabletDriver/HIDSharpCore",
        "https://github.com/o/r",
        "https://github.com/o/p",
        "https://github.com/o/nolicense",
    }
