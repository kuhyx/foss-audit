"""The license of a `dart pub global activate`d package.

The bin stub names the package and version. `dart pub global activate` keeps a
snapshot and a pubspec.lock under global_packages/<pkg>, but the package's own
files (and its LICENSE) only while hosted/pub.dev/<pkg>-<version> is still in
the cache, which `dart pub cache clean` or a later upgrade removes. So:

1. the LICENSE/COPYING file of that cached version, when it is there;
2. else, only when global_packages/<pkg>/pubspec.lock says the package itself
   came from https://pub.dev (a path or git activation can share a pub.dev
   name and be someone else's code), the license file inside that exact
   version's archive on pub.dev, found through the per-version API.

Every place tried ends up in the item's reason, a failed fetch with its URL.
Archive content is untrusted: read in memory, size-capped, never extracted.
"""

from __future__ import annotations

import io
import json
import re
import tarfile
from pathlib import Path
from typing import Final

from foss_audit import cache_common
from foss_audit.scan_cache_pub_license import MAX_READ, license_files, recognise

PUB_DEV: Final = "https://pub.dev"
VERSION_API: Final = PUB_DEV + "/api/packages/{name}/versions/{version}"
# A pubspec.lock package block: its two-space-indented name line up to the next one.
LOCK_BLOCK = r"(?m)^  {name}:\n((?:    .*\n?)*)"
LOCK_URL = re.compile(r'^\s+url: "?([^"\s]+)"?\s*$', re.MULTILINE)
LOCK_SOURCE = re.compile(r"^    source: (\S+)\s*$", re.MULTILINE)
# The cache fetch, kept as a module name so tests can take the network away.
fetch = cache_common.fetch_cached


def from_cache(root: Path, pkg: str, version: str) -> tuple[str, str]:
    """(license, where) from the cached hosted version's license files; ("", "") when none."""
    directory = root / "hosted/pub.dev" / f"{pkg}-{version}"
    if not directory.is_dir():
        return "", ""
    for path in license_files(directory):
        with path.open(errors="replace") as handle:
            lic = recognise(handle.read(MAX_READ))
        if lic:
            return lic, f"{path.name} in ~/.pub-cache/hosted/pub.dev/{pkg}-{version}"
    return "", ""


def hosted_on_pub_dev(root: Path, pkg: str) -> bool:
    """True when the activation's pubspec.lock records `pkg` as hosted on https://pub.dev."""
    lock = root / "global_packages" / pkg / "pubspec.lock"
    if not lock.is_file():
        return False
    block = re.search(LOCK_BLOCK.format(name=re.escape(pkg)), lock.read_text(errors="replace"))
    if block is None:
        return False
    source = LOCK_SOURCE.search(block.group(1))
    url = LOCK_URL.search(block.group(1))
    return bool(source and source.group(1) == "hosted" and url and url.group(1).rstrip("/") == PUB_DEV)


def archive_license(blob: bytes) -> tuple[str, str]:
    """(license, file name) of the first recognised top-level license file in a .tar.gz."""
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as archive:
        top = {m.name.removeprefix("./"): m for m in archive.getmembers() if m.isfile()}
        named = sorted((_license_rank(n), n) for n in top if "/" not in n and _license_rank(n) < len(ORDER))
        for _, name in named:
            handle = archive.extractfile(top[name])
            lic = recognise(handle.read(MAX_READ).decode(errors="replace")) if handle else ""
            if lic:
                return lic, name
    return "", ""


ORDER: Final = ("licen", "copying", "unlicen")


def _license_rank(name: str) -> int:
    """0 for LICENSE*, 1 for COPYING*, 2 for UNLICENSE*, len(ORDER) for anything else."""
    lower = name.lower()
    return next((i for i, o in enumerate(ORDER) if lower.startswith(o)), len(ORDER))


def from_pub_dev(pkg: str, version: str) -> tuple[str, str]:
    """(license, where) from the license file in that version's pub.dev archive."""
    url = VERSION_API.format(name=pkg, version=version)
    try:
        archive_url = str(json.loads(fetch(url)).get("archive_url") or "")
        if not archive_url:
            return "", f"pub.dev API {url} lists no archive"
        url = archive_url
        lic, name = archive_license(fetch(url))
    except (OSError, ValueError, tarfile.TarError, AttributeError) as exc:
        return "", f"pub.dev lookup failed: {url}: {exc}"
    if lic:
        return lic, f"{name} in pub.dev archive {url}"
    return "", f"no license file in pub.dev archive {url}"


def pub_global_license(root: Path, pkg: str, version: str | None) -> tuple[str, str]:
    """(license, where) for one activated package; where names every place tried."""
    if not version:
        return "", "stub names no version"
    lic, where = from_cache(root, pkg, version)
    if lic:
        return lic, where
    tried = f"no license in ~/.pub-cache/hosted/pub.dev/{pkg}-{version}"
    if not hosted_on_pub_dev(root, pkg):
        return "", f"{tried}; not activated from pub.dev, so not looked up there"
    lic, where = from_pub_dev(pkg, version)
    return lic, (where if lic else f"{tried}; {where}")
