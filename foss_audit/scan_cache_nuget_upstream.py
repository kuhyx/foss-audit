"""Upstream license of a NuGet package whose own files name none: the repository its nuspec points at.

Plenty of packages ship no license metadata although their source is free
(HidSharpCore 1.3.0: no <license>, <licenseUrl> or LICENSE file, but an
Apache-2.0 repository). In order:

1. `<repository url=... commit=...>`: that repository, read at that commit.
2. `<repository commit=...>` with no url: GitHub's commit search finds the one
   non-fork repository holding that exact 40-hex commit, read at that commit.
   No hit or several hits answer nothing (a guess would be no evidence).
3. `<projectUrl>` on a known forge: its default branch, labelled as possibly
   not this version's license.

upstream_license caches the license answers for 30 days; the commit search is
only reached by packages with no license and no repository url, so it is not
cached (a commit indexed later is found by the next scan).
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET

from foss_audit import cache_common, http_fetch, upstream_license

FULL_SHA = re.compile(r"^[0-9a-f]{40}$")
COMMIT_SEARCH = "https://api.github.com/search/commits?q=hash:{sha}"


def commit_repository(sha: str) -> tuple[str, str]:
    """(URL, "") of the one non-fork GitHub repository holding commit `sha`, else ("", why not)."""
    try:
        data = json.loads(http_fetch.get(COMMIT_SEARCH.format(sha=sha), cache_common.FETCH_TIMEOUT_S))
        hits = data.get("items", [])
        repos = sorted({str(h["repository"]["html_url"]) for h in hits if not h["repository"].get("fork")})
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as err:
        return "", f"GitHub commit search for {sha[:10]} failed: {err}"
    if len(repos) != 1:
        return "", f"GitHub commit search for {sha[:10]}: {len(repos)} non-fork repositories"
    return repos[0], ""


def _text(elem: ET.Element | None) -> str:
    return (elem.text or "").strip() if elem is not None else ""


def nuspec_upstream(fields: dict[str, ET.Element], version: str) -> tuple[str, str]:
    """(license, where checked) from the nuspec's repository, else its projectUrl; license "" when none."""
    repo = fields.get("repository")
    url = (repo.get("url") or "").strip() if repo is not None else ""
    commit = (repo.get("commit") or "").strip().lower() if repo is not None else ""
    if url:
        return upstream_license.upstream_license(upstream_license.repository(url) or url, commit)
    searched = ""
    if FULL_SHA.match(commit):
        found, searched = commit_repository(commit)
        if found:
            lic, checked = upstream_license.upstream_license(found, commit)
            return lic, f"{checked} (nuspec commit found by GitHub commit search)"
    project = upstream_license.repository(_text(fields.get("projectUrl")))
    if project:
        lic, checked = upstream_license.upstream_license(project)
        checked += upstream_license.not_this_version(version)
        return (lic, checked) if lic or not searched else ("", f"{searched}; {checked}")
    return "", searched or "no repository or forge projectUrl in the nuspec"
