"""License lookup for `dart pub global activate`d packages: cache first, then pub.dev."""

from __future__ import annotations

import io
import json
import tarfile
from pathlib import Path

import pytest

from foss_audit import scan_toolchain_pub
from foss_audit.scan_toolchain_pub import (
    archive_license,
    from_cache,
    from_pub_dev,
    hosted_on_pub_dev,
    pub_global_license,
)
from foss_audit.scan_toolchain_tools import scan_pub_global

MIT_TEXT = "MIT License\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\n"
BSD3_TEXT = (
    "Redistribution and use in source and binary forms, with or without modification\n"
    "Neither the name of Google LLC nor the names of its contributors may be used to endorse or promote\n"
)
API = "https://pub.dev/api/packages/{}/versions/{}"
ARCHIVE = "https://pub.dev/api/archives/{}-{}.tar.gz"


def write(path: Path, text: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def lock(pkg: str, source: str = "hosted", url: str = '"https://pub.dev"') -> str:
    return (
        "packages:\n"
        "  args:\n    dependency: transitive\n    description:\n      name: args\n"
        '      url: "https://pub.dev"\n    source: hosted\n'
        f'  {pkg}:\n    dependency: "direct main"\n    description:\n      name: {pkg}\n'
        f"      url: {url}\n    source: {source}\n"
        'sdks:\n  dart: ">=3.0.0"\n'
    )


def tarball(files: dict[str, str], dirs: tuple[str, ...] = ()) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as archive:
        for name in dirs:
            info = tarfile.TarInfo(name)
            info.type = tarfile.DIRTYPE
            archive.addfile(info)
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return out.getvalue()


def serve(monkeypatch: pytest.MonkeyPatch, pages: dict[str, bytes]) -> list[str]:
    asked: list[str] = []

    def fake(url: str) -> bytes:
        asked.append(url)
        if url not in pages:
            raise OSError(f"HTTP Error 404: {url}")
        return pages[url]

    monkeypatch.setattr(scan_toolchain_pub, "fetch", fake)
    return asked


def published(pkg: str, version: str, files: dict[str, str]) -> dict[str, bytes]:
    archive = ARCHIVE.format(pkg, version)
    return {
        API.format(pkg, version): json.dumps({"version": version, "archive_url": archive}).encode(),
        archive: tarball(files),
    }


def test_cached_license_wins_without_network(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path / "hosted/pub.dev/coverage-1.16.0/LICENSE", BSD3_TEXT)
    asked = serve(monkeypatch, {})
    assert pub_global_license(tmp_path, "coverage", "1.16.0") == (
        "BSD-3-Clause",
        "LICENSE in ~/.pub-cache/hosted/pub.dev/coverage-1.16.0",
    )
    assert asked == []


def test_cache_placeholder_is_no_license(tmp_path: Path) -> None:
    write(tmp_path / "hosted/pub.dev/p-1/LICENSE", "TODO: Add your license here.\n")
    assert from_cache(tmp_path, "p", "1") == ("", "")
    assert from_cache(tmp_path, "absent", "1") == ("", "")


def test_no_version_is_not_looked_up(tmp_path: Path) -> None:
    assert pub_global_license(tmp_path, "p", None) == ("", "stub names no version")


def test_missing_cache_falls_back_to_pub_dev_archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path / "global_packages/flutter_gen/pubspec.lock", lock("flutter_gen"))
    serve(monkeypatch, published("flutter_gen", "5.12.0", {"README.md": "x", "LICENSE": MIT_TEXT}))
    lic, where = pub_global_license(tmp_path, "flutter_gen", "5.12.0")
    assert lic == "MIT"
    assert where == f"LICENSE in pub.dev archive {ARCHIVE.format('flutter_gen', '5.12.0')}"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (None, False),
        ("packages:\n  other:\n    source: hosted\n", False),
        (lock("p", source="git", url='"https://github.com/x/p.git"'), False),
        (lock("p", source="path", url='"https://pub.dev"'), False),
        (lock("p", url='"https://pub.example.com"'), False),
        (lock("p", url="https://pub.dev/"), True),
        (lock("p"), True),
    ],
)
def test_only_pub_dev_activations_are_looked_up(tmp_path: Path, text: str | None, expected: bool) -> None:
    if text is not None:
        write(tmp_path / "global_packages/p/pubspec.lock", text)
    assert hosted_on_pub_dev(tmp_path, "p") is expected


def test_git_activation_says_why_it_was_not_looked_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tmp_path / "global_packages/p/pubspec.lock", lock("p", source="git", url='"https://x/p.git"'))
    asked = serve(monkeypatch, {})
    lic, where = pub_global_license(tmp_path, "p", "1.0.0")
    assert lic == ""
    assert where == (
        "no license in ~/.pub-cache/hosted/pub.dev/p-1.0.0; "
        "not activated from pub.dev, so not looked up there"
    )
    assert asked == []


def test_failed_fetch_names_the_url(tmp_path: Path) -> None:
    write(tmp_path / "global_packages/p/pubspec.lock", lock("p"))
    lic, where = pub_global_license(tmp_path, "p", "2.0.0")
    assert lic == ""
    assert where.startswith("no license in ~/.pub-cache/hosted/pub.dev/p-2.0.0; pub.dev lookup failed: ")
    assert API.format("p", "2.0.0") in where


def test_api_without_archive(monkeypatch: pytest.MonkeyPatch) -> None:
    serve(monkeypatch, {API.format("p", "1"): b'{"version": "1"}'})
    assert from_pub_dev("p", "1") == ("", f"pub.dev API {API.format('p', '1')} lists no archive")


def test_broken_archive_is_a_failed_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = published("p", "1", {})
    pages[ARCHIVE.format("p", "1")] = b"not a tarball"
    serve(monkeypatch, pages)
    lic, where = from_pub_dev("p", "1")
    assert lic == ""
    assert where.startswith(f"pub.dev lookup failed: {ARCHIVE.format('p', '1')}: ")


def test_archive_without_license_file(monkeypatch: pytest.MonkeyPatch) -> None:
    serve(monkeypatch, published("p", "1", {"README.md": "hi", "lib/LICENSE": MIT_TEXT}))
    assert from_pub_dev("p", "1") == ("", f"no license file in pub.dev archive {ARCHIVE.format('p', '1')}")


def test_archive_order_skips_unrecognised_and_dirs() -> None:
    blob = tarball(
        {"./LICENSE": "", "./COPYING": BSD3_TEXT, "./UNLICENSE": MIT_TEXT, "./lib/a.dart": ""},
        dirs=("./LICENSES",),
    )
    assert archive_license(blob) == ("BSD-3-Clause", "COPYING")


def test_scan_reason_names_the_archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache = tmp_path / ".pub-cache"
    write(cache / "bin/fluttergen", "#!/usr/bin/env sh\n# Package: flutter_gen\n# Version: 5.12.0\n")
    write(cache / "global_packages/flutter_gen/pubspec.lock", lock("flutter_gen"))
    serve(monkeypatch, published("flutter_gen", "5.12.0", {"LICENSE": MIT_TEXT}))
    [item] = scan_pub_global(tmp_path)
    assert (item.name, item.license, item.verdict) == ("flutter_gen", "MIT", "foss")
    assert item.reason.startswith("~/.pub-cache/bin; license from LICENSE in pub.dev archive ")
