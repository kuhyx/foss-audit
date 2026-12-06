"""Scan downloaded browser builds: Puppeteer, Playwright, chrome-devtools-mcp and Electron caches.

Test tools download whole browsers into ~/.cache. A Chromium build (Playwright's
chrome-headless-shell, plain Chromium), Firefox, Playwright's ffmpeg and Electron
release zips are free; a build is non-free when it ships Widevine (`WidevineCdm/`,
`libwidevinecdm.so`: Google's closed DRM module) or is Google Chrome itself (its
`ABOUT` file says "Google Chrome", as Chrome for Testing's does) and not the headless
shell. Electron zips are judged by their file list, never extracted.
"""

from __future__ import annotations

import os
import re
import zipfile
from pathlib import Path

from foss_audit import progress
from foss_audit.cache_common import version_key
from foss_audit.model import Item, Verdict
from foss_audit.remove_cmd import shell_path

HOME = Path.home()
CACHE = HOME / ".cache"
# (glob under ~/.cache, depth of one build): each match is one item.
TREES = ("puppeteer/*/*", "ms-playwright/*", "chrome-devtools-mcp/*")
ELECTRON = "electron"
WIDEVINE = re.compile(r"(?i)widevinecdm")
ZIP_NAME = re.compile(r"(?P<name>[a-z][\w-]*?)-v(?P<version>\d[\w.]*)-(?P<platform>[\w-]+)\.zip$")
# Parts of a tree that name its kind; the first that matches wins.
KINDS = (
    ("chrome-headless-shell", "BSD-3-Clause", "Chromium headless shell (Chromium BSD-3-Clause + bundled)"),
    ("firefox", "MPL-2.0", "Firefox (MPL-2.0)"),
    ("ffmpeg", "LGPL-2.1-or-later", "FFmpeg built for Playwright (LGPL-2.1)"),
    ("webkit", "LGPL-2.1-or-later BSD-2-Clause", "WebKit build (LGPL-2.1 + BSD-2-Clause)"),
    ("chrome", "BSD-3-Clause", "Chromium build (Chromium BSD-3-Clause + bundled)"),
    ("chromium", "BSD-3-Clause", "Chromium build (Chromium BSD-3-Clause + bundled)"),
)
Judged = tuple[Verdict, str, str]


def tree_names(root: Path) -> tuple[set[str], str]:
    """Every file/dir name under `root`, and the first ABOUT file's text."""
    names: set[str] = set()
    about = ""
    for folder, dirs, files in os.walk(root):
        names.update(dirs, files)
        if "ABOUT" in files and not about:
            about = (Path(folder) / "ABOUT").read_text(errors="replace")[:2000]
    return names, about


def judge(names: set[str], about: str) -> Judged | None:
    """(verdict, license, reason) of one build; None when nothing in it is a browser."""
    drm = sorted(n for n in names if WIDEVINE.search(n))
    if drm:
        return "nonfree", "LicenseRef-Widevine", f"bundles Widevine ({drm[0]}): Google's closed DRM module"
    if "Google Chrome" in about and "chrome-headless-shell" not in names:
        return (
            "nonfree",
            "LicenseRef-Google-Chrome",
            "Google Chrome build (ABOUT: Google Chrome), Google Terms",
        )
    for marker, lic, reason in KINDS:
        if marker in names:
            return "foss", lic, reason
    return None


def build_version(name: str) -> str | None:
    """The build id after the last dash (`chromium_headless_shell-1255`, `linux-131.0.6778.85`)."""
    head, _, tail = name.rpartition("-")
    return tail if head and tail[:1].isdigit() else None


def tree_items() -> list[Item]:
    """One item per downloaded browser build directory."""
    roots = sorted(
        p for pattern in TREES for p in CACHE.glob(pattern) if p.is_dir() and not p.name.startswith(".")
    )
    shared = progress.counter("browser-cache")
    shared.add_total(len(roots))
    items = []
    for root in roots:
        shared.advance()
        names, about = tree_names(root)
        # The folder names say the kind too: ms-playwright/webkit-2140, puppeteer/firefox/linux-…
        stem = root.name.rpartition("-")[0] if build_version(root.name) else ""
        judged = judge(names | {stem, root.parent.name}, about)
        if judged:
            verdict, lic, reason = judged
            items.append(
                Item(
                    name=str(root.relative_to(CACHE)),
                    source="browser-cache",
                    verdict=verdict,
                    version=build_version(root.name),
                    license=lic,
                    reason=reason,
                    removeCommand=f"rm -rf {shell_path(root, HOME)}",
                )
            )
    return items


def zip_drm(path: Path) -> tuple[list[str], str]:
    """Widevine entries in a release zip's file list, and why the zip could not be read ("" when it could)."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = {part for member in archive.namelist() for part in member.split("/") if part}
    except (OSError, zipfile.BadZipFile) as err:
        return [], f"unreadable zip {path.name}: {err}"
    return sorted(n for n in names if WIDEVINE.search(n)), ""


def electron_items() -> list[Item]:
    """Release zips in ~/.cache/electron (hash dirs and old flat URL-named files): one item per
    `<name> <platform>` (electron, chromedriver, ffmpeg …), every cached version newest first."""
    root = CACHE / ELECTRON
    groups: dict[str, list[tuple[str, Path]]] = {}
    for path in sorted([*root.glob("*.zip"), *root.glob("*/*.zip")]):
        hit = ZIP_NAME.search(path.name)
        if hit:
            groups.setdefault(f"{hit['name']} {hit['platform']}", []).append((hit["version"], path))
    items = []
    for name, found in sorted(groups.items()):
        found.sort(key=lambda vp: version_key(vp[0]), reverse=True)
        checked = [(version, *zip_drm(path)) for version, path in found]
        drm = [f"{version}: {hits[0]}" for version, hits, _ in checked if hits]
        broken = [why for _, _, why in checked if why]
        # A hash dir holds one download; the old flat layout keeps files beside each other.
        targets = [path.parent if path.parent != root else path for _, path in found]
        items.append(
            Item(
                name=name,
                source="browser-cache",
                verdict="nonfree" if drm else "foss",
                version=", ".join(dict.fromkeys(v for v, _ in found)),
                license="LicenseRef-Widevine" if drm else "MIT",
                reason=f"bundles Widevine ({drm[0]}): Google's closed DRM module" if drm else "",
                url="https://github.com/electron/electron",
                note="; ".join(["Electron release zip (MIT; Chromium BSD-3-Clause + bundled)", *broken]),
                removeCommand="rm -rf " + " ".join(shell_path(t, HOME) for t in targets),
            )
        )
    return items


def scan_browser_cache() -> list[Item]:
    """Every browser build and Electron zip cached under ~/.cache."""
    return tree_items() + electron_items()
