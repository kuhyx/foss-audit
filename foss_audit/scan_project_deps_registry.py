"""License of a pinned-only npm or cargo version, from its registry (project-deps).

A version a ~/src lockfile pins, installed nowhere and with no license in the lockfile, has
nothing on disk to read. Before this it read as "no license (all rights reserved)": the
2026-12-16 kuhyx/archive clone made 1172 such pins non-free, MIT ones included
(@babel/compat-data 7.23.5), since one unreadable version makes a whole package non-free.
The npm registry's version document carries package.json's license fields, crates.io's
`version.license`; each answer is kept on disk (cache_common.fetch_cached), so a version is
fetched once. A failed or empty answer stays blank, with the URL and why in its reason.
The same answer gives the homepage; a name the registry does not know gets none.
PyPI pins have their own lookup (scan_cache_pip_net).
"""

from __future__ import annotations

import json
import urllib.parse
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from foss_audit import cache_common
from foss_audit.cache_common import CachedArtifact
from foss_audit.scan_cache_npm_manifest import manifest_license, project_url
from foss_audit.scan_project_deps_locks import CARGO, NPM

REGISTRY = {
    NPM: "https://registry.npmjs.org/{name}/{version}",
    CARGO: "https://crates.io/api/v1/crates/{name}/{version}",
}
WORKERS = 8
# Tests replace this.
fetch: Callable[[str], bytes] = cache_common.fetch_cached


CRATE_PAGE = "https://crates.io/crates/"


def registry_license(kind: str, name: str, version: str) -> tuple[str, str, str | None]:
    """(license, where, homepage) of one version, from npm or crates.io; "" and why when no license."""
    url = REGISTRY[kind].format(name=urllib.parse.quote(name, safe="@/"), version=urllib.parse.quote(version))
    try:
        data = json.loads(fetch(url))
    except (OSError, ValueError) as exc:
        return "", f"{url}: lookup failed: {exc}", None
    if not isinstance(data, dict):
        return "", f"{url}: not a JSON object", None
    meta = data.get("version") if kind == CARGO else data
    lic = (
        (manifest_license(meta) if kind == NPM else str(meta.get("license") or ""))
        if isinstance(meta, dict)
        else ""
    )
    page = project_url(data, name) if kind == NPM else CRATE_PAGE + name
    return lic, url if lic else f"{url} (no license)", page


def fill(blank: list[tuple[CachedArtifact, int]], kind: str, not_installed: str) -> None:
    """Each (artifact, index) pinned-only version: the license its registry states, the lookup
    replacing `not_installed` at the end of where its license came from."""
    asked = [(kind, art.name, art.versions[i].version) for art, i in blank]
    with ThreadPoolExecutor(WORKERS) as pool:
        found = list(pool.map(lambda a: registry_license(*a), asked))
    for (art, i), (lic, where, page) in zip(blank, found, strict=True):
        pin = art.versions[i]
        art.url = art.url or page
        art.versions[i] = replace(
            pin, license=lic, license_from=f"{pin.license_from.removesuffix(not_installed)}{where}"
        )
