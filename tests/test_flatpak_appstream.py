"""Licence and homepage of a flatpak, from the AppStream file it ships."""

from __future__ import annotations

import gzip
from pathlib import Path

import pytest

from foss_audit import flatpak_appstream


def ship(root: Path, app: str, name: str, lic: str) -> None:
    path = root / app / "current/active/files/share" / name
    path.parent.mkdir(parents=True)
    text = f'<project_license>{lic}</project_license><url type="homepage">https://x.org</url>'.encode()
    path.write_bytes(gzip.compress(text) if name.endswith(".gz") else text)


def test_reads_what_the_app_ships(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(flatpak_appstream, "ROOTS", (tmp_path,))
    ship(tmp_path, "org.a.A", "app-info/xmls/org.a.A.xml.gz", "GPL-3.0-only")
    ship(tmp_path, "org.b.B", "metainfo/org.b.B.metainfo.xml", "MIT")
    assert flatpak_appstream.license_and_homepage("org.a.A") == ("GPL-3.0-only", "https://x.org")
    assert flatpak_appstream.license_and_homepage("org.b.B")[0] == "MIT"
    assert flatpak_appstream.license_and_homepage("org.c.C") == ("", None)


def test_verdict() -> None:
    assert flatpak_appstream.verdict("GPL-3.0-only")[0] == "foss"
    assert flatpak_appstream.verdict("LicenseRef-proprietary=https://x.org/notice.txt")[0] == "nonfree"
    assert flatpak_appstream.verdict("MIT AND LicenseRef-proprietary")[0] == "nonfree"
    assert flatpak_appstream.verdict("MIT OR LicenseRef-proprietary")[0] == "foss"
    assert flatpak_appstream.verdict("")[0] == "nonfree"
