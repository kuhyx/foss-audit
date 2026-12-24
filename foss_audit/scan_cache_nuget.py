"""Scan the NuGet global packages folder (~/.nuget/packages/<id>/<version>): one Item per package id.

Each version's license comes from its own .nuspec: the `<license type="expression">`
SPDX expression, else the `<license type="file">` it ships, else the `<licenseUrl>`.
Known URLs are mapped without the network (licenses.nuget.org/<spdx>,
opensource.org/licenses/<id>, Microsoft's EULA fwlinks); any other URL is answered
by a LICENSE file in the package, else by fetching it once (`fetch_cached`). A
failed fetch stays in the reason. A package naming no license at all is looked up
upstream from its nuspec <repository>/<projectUrl> (scan_cache_nuget_upstream).
The cache is untrusted: files are only read.
"""

from __future__ import annotations

import re
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

from foss_audit import cache_common, progress, scan_cache_nuget_upstream
from foss_audit.cache_common import CachedArtifact, CachedVersion, project_files, project_of, to_items
from foss_audit.model import Item
from foss_audit.own_license import identify
from foss_audit.remove_cmd import removing, shell_path

HOME = Path.home()
NUGET = HOME / ".nuget/packages"
SRC = cache_common.SRC
MS_EULA = "LicenseRef-Microsoft-NET-Library-EULA"
# licenseUrls that need no lookup; keys are lower-cased URLs without scheme.
KNOWN_URLS = {
    # Redirects to dotnet/core license-information.md today, but these packages
    # ship dotnet_library_license.txt: the binaries came under the .NET Library EULA.
    "go.microsoft.com/fwlink/?linkid=329770": MS_EULA,
    "go.microsoft.com/fwlink/?linkid=529443": MS_EULA,
    "aka.ms/winsdklicenseurl": "LicenseRef-Microsoft-Windows-SDK-EULA",
    # SkiaSharp / HarfBuzzSharp: github.com/mono/SkiaSharp/blob/master/LICENSE.md.
    "go.microsoft.com/fwlink/?linkid=868514": "MIT",
    "github.com/dotnet/corefx/blob/master/license.txt": "MIT",
    # Mono.Posix.NETStandard: redirects to github.com/mono/mono/blob/main/LICENSE, "the runtime
    # and its class libraries are licensed under the terms of the MIT license".
    "go.microsoft.com/fwlink/?linkid=869050": "MIT",
    # The page is now a JS shell; the text it serves is The Bouncy Castle License (MIT).
    "bouncycastle.org/csharp/licence.html": "MIT",
}
SPDX_URL = re.compile(
    r"^(?:licenses\.nuget\.org|opensource\.org/licenses?)/(?P<id>[^/?#]+?)(?:\.php|\.html)?/?$"
)
MS_TERMS = re.compile(r"MICROSOFT SOFTWARE LICENSE TERMS", re.IGNORECASE)
# Not OSI/FSF approved: Apache-2.0 only for open source or small companies, paid otherwise.
SPLIT = re.compile(r"Six Labors Split License", re.IGNORECASE)
# Dependency groups of the netstandard1.x / PCL era pull in the old System.* facades
# (shipped under the .NET Library EULA); no current build restores them.
LEGACY_TFM = re.compile(
    r"(?i)^\.?(netstandard1|netcoreapp1|portable|dnxcore|uap|win8|wp|monoandroid|monotouch|xamarin)"
)
MAX_TEXT = 200_000
LICENSE_NAME = re.compile(r"(?i)(licen[cs]e|copying)|.*_license\.txt$")
# MSBuild project files that name packages, plus the lock and central-version files.
PROJECT_FILES = ("*.csproj", "*.fsproj", "*.vbproj", "Directory.Packages.props", "packages.lock.json")
REFERENCE = re.compile(r"""<Package(?:Reference|Version)\s[^>]*\bInclude\s*=\s*["']([^"']+)""", re.IGNORECASE)
LOCK_NAME = re.compile(r'^\s{6}"([^"]+)":\s*\{', re.MULTILINE)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def read_nuspec(path: Path) -> tuple[dict[str, ET.Element], list[str]]:
    """The <metadata> children by local tag name, and the dependency ids (lower-cased)."""
    root = ET.fromstring(path.read_bytes())
    meta = next((e for e in root if _local(e.tag) == "metadata"), root)
    fields = {_local(e.tag): e for e in meta}
    deps: set[str] = set()
    for holder in meta.iter():
        legacy = LEGACY_TFM.match(holder.get("targetFramework", ""))
        if _local(holder.tag) not in {"dependencies", "group"} or legacy:
            continue
        deps |= {d.get("id", "").lower() for d in holder if _local(d.tag) == "dependency"}
    return fields, sorted(deps - {""})


def text_id(text: str) -> str:
    """SPDX-ish id of a license text; Microsoft's license terms are an EULA, an HTML page is none."""
    head = text[:2000]
    if MS_TERMS.search(head):
        return "LicenseRef-Microsoft-EULA"
    if SPLIT.search(head):
        return "LicenseRef-SixLabors-Split"
    return "" if re.match(r"(?i)\s*<(!doctype|html)", head) else identify(text)


def _read(path: Path) -> str:
    with path.open("rb") as fh:
        return fh.read(MAX_TEXT).decode("utf-8", "replace").lstrip("﻿")


def license_files(folder: Path) -> str:
    """Ids of LICENSE*/COPYING*/*license*.txt files in the package root, joined with AND."""
    names = [p for p in sorted(folder.iterdir()) if LICENSE_NAME.match(p.name)]
    return " AND ".join(sorted({text_id(_read(p)) for p in names if p.is_file()} - {""}))


def raw_url(url: str) -> str:
    """A github.com blob URL as its raw file; any other URL as is."""
    hit = re.match(r"^https?://github\.com/([^/]+/[^/]+)/blob/(.+?)(\?raw=true)?$", url)
    return f"https://raw.githubusercontent.com/{hit[1]}/{hit[2]}" if hit else url


def from_url(url: str, folder: Path) -> tuple[str, str]:
    """(license, where) for a <licenseUrl>: known mapping, package LICENSE file, else one fetch."""
    bare = re.sub(r"^https?://(www\.)?", "", url.strip()).lower()
    if bare in KNOWN_URLS:
        return KNOWN_URLS[bare], f"licenseUrl {url}"
    spdx = SPDX_URL.match(re.sub(r"^https?://(www\.)?", "", url.strip()))
    if spdx:
        return urllib.parse.unquote(spdx["id"]), f"licenseUrl {url}"
    local = license_files(folder)
    if local:
        return local, "LICENSE file in the package"
    try:
        text = cache_common.fetch_cached(raw_url(url)).decode("utf-8", "replace")
    except OSError as err:
        return "", f"license URL {url} (fetch failed: {err})"
    return text_id(text), f"license URL {url}"


def license_of(folder: Path, fields: dict[str, ET.Element]) -> tuple[str, str]:
    """(license, where it came from); ("", every place checked) when nothing."""
    lic = fields.get("license")
    value = (lic.text or "").strip() if lic is not None else ""
    if lic is not None and lic.get("type") == "expression" and value:
        return value, "nuspec license expression"
    if lic is not None and lic.get("type") == "file" and value:
        target = folder / value
        if target.is_file() and target.resolve().is_relative_to(folder.resolve()):
            found = text_id(_read(target))
            if found:
                return found, f"nuspec license file {value}"
    url = fields.get("licenseUrl")
    if url is not None and (url.text or "").strip():
        return from_url((url.text or "").strip(), folder)
    local = license_files(folder)
    if local:
        return local, "LICENSE file in the package"
    found, checked = scan_cache_nuget_upstream.nuspec_upstream(fields, folder.name)
    if found:
        return found, checked
    return "", f"nuspec license, licenseUrl and LICENSE files; {checked}"


def read_version(folder: Path) -> tuple[CachedVersion, str | None]:
    """One cached version and its project URL; an unreadable nuspec says so."""
    nuspecs = sorted(folder.glob("*.nuspec"))
    if not nuspecs:
        return CachedVersion(folder.name, "", "no .nuspec in the package folder"), None
    try:
        fields, deps = read_nuspec(nuspecs[0])
    except (OSError, ET.ParseError) as err:
        return CachedVersion(folder.name, "", f"unreadable {nuspecs[0].name}: {err}"), None
    lic, where = license_of(folder, fields)
    project = fields.get("projectUrl")
    url = (project.text or "").strip() if project is not None else ""
    return CachedVersion(folder.name, lic, where, tuple(deps)), url or None


def cached_artifacts() -> list[CachedArtifact]:
    """One artifact per package id (folder name, lower-case as NuGet stores it)."""
    folders = sorted(p for p in NUGET.glob("*/*") if p.is_dir() and not p.parent.name.startswith("."))
    shared = progress.counter("nuget-cache")
    shared.add_total(len(folders))
    arts: dict[str, CachedArtifact] = {}
    for folder in folders:
        shared.advance()
        name = folder.parent.name
        art = arts.setdefault(name, CachedArtifact(name, url=f"https://www.nuget.org/packages/{name}"))
        version, url = read_version(folder)
        art.versions.append(version)
        newest = max(art.versions, key=lambda v: cache_common.version_key(v.version))
        if url and newest is version:
            art.url = url
    return [arts[n] for n in sorted(arts)]


def project_users() -> dict[str, set[str]]:
    """Package id (lower-case) -> ~/src projects whose project, props or lock file names it."""
    used: dict[str, set[str]] = {}
    for path in project_files(PROJECT_FILES, SRC):
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        names = LOCK_NAME.findall(text) if path.name == "packages.lock.json" else REFERENCE.findall(text)
        for name in names:
            used.setdefault(name.lower(), set()).add(project_of(path, SRC))
    return used


def scan_nuget_cache() -> list[Item]:
    """Every package in ~/.nuget/packages, each with an `rm -rf` of its cached versions."""
    arts = cached_artifacts()
    items = to_items("nuget-cache", arts, project_users())
    for item in items:
        versions = (item.version or "").split(", ")
        paths = " ".join(shell_path(NUGET / item.name / v, HOME) for v in versions)
        via = f"cache only: {', '.join(item.requiredBy)} restore it again" if item.requiredBy else ""
        removing(item, f"rm -rf {paths}", via)
    return items
