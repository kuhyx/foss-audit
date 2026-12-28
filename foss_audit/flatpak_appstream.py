"""Licence and homepage of an installed flatpak, from the AppStream file it ships.

`flatpak list` has no licence column; `flatpak info` prints the same
`<project_license>` that is read here without starting a process per app.
"""

from __future__ import annotations

import gzip
import re
from pathlib import Path

from foss_audit.licenses import NONFREE_TEXT, classify_text
from foss_audit.model import Verdict

ROOTS = (Path("/var/lib/flatpak/app"), Path.home() / ".local/share/flatpak/app")
LICENSE = re.compile(r"<project_license>([^<]+)</project_license>")
HOMEPAGE = re.compile(r'<url type="homepage">([^<]+)</url>')


def _appstream(app: str) -> str:
    """The app's AppStream XML; "" when it ships none."""
    for root in ROOTS:
        share = root / app / "current/active/files/share"
        for path in (
            share / f"app-info/xmls/{app}.xml.gz",
            share / f"metainfo/{app}.metainfo.xml",
            share / f"metainfo/{app}.appdata.xml",
            share / f"appdata/{app}.appdata.xml",
        ):
            if path.is_file():
                raw = path.read_bytes()
                return (gzip.decompress(raw) if path.suffix == ".gz" else raw).decode(errors="replace")
    return ""


def license_and_homepage(app: str) -> tuple[str, str | None]:
    """(`<project_license>`, homepage) of an installed app; ("", None) when it states none."""
    text = _appstream(app)
    lic, home = LICENSE.search(text), HOMEPAGE.search(text)
    return lic.group(1).strip() if lic else "", home.group(1).strip() if home else None


def verdict(lic: str) -> tuple[Verdict, str]:
    """`GPL-3.0-only AND LicenseRef-proprietary` is not free; an OR leaves the free option."""
    if NONFREE_TEXT.search(lic) and " OR " not in lic:
        return "nonfree", lic
    return classify_text(lic)
