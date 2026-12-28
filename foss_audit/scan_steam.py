"""Installed Steam apps (games, Proton, runtimes) from appmanifest_*.acf.

Everything Steam installs ships under the Steam Subscriber Agreement. On top
of that the scanner reports what it can find locally: an app-specific EULA
from Steam's app cache, the install root's own LICENSE files (Proton's BSD),
and the free components a game bundles in a `licenses/` folder. Offline on
purpose: the store site is blocked in /etc/hosts.

Each folder in ~/.local/share/Steam/compatibilitytools.d (GE-Proton, proton-cachyos)
is a Steam compat tool and an item here too; the user-app scanner skips it. The
id is the folder name, never the display name, which embeds the version.
"""

from __future__ import annotations

import re
import shlex
import shutil
from collections import defaultdict
from pathlib import Path

from foss_audit.licenses import classify_text
from foss_audit.model import Item
from foss_audit.own_license import LICENSE_FILE, TEXT_IDS, identify
from foss_audit.steam_appinfo import eulas_for

STEAM_APPS = Path.home() / ".local/share/Steam/steamapps"
COMPAT_TOOLS = STEAM_APPS.parent / "compatibilitytools.d"
# The client's own trees: the library root and the ~/.steam symlink farm.
CLIENT_DIRS = (STEAM_APPS.parent, Path.home() / ".steam")
PACMAN_DB = Path("/var/lib/pacman/local")
# The client item's version when ~/.local/share/Steam was deleted by hand and only ~/.steam is left.
LINKS_ONLY = "data folder gone, only ~/.steam links left"
NO_TOOL_LICENSE = "no license file shipped (proprietary unless curated)"
ACF_FIELD = re.compile(
    r'^\s*"(name|appid|buildid|installdir|StateFlags|SizeOnDisk|BytesDownloaded)"\s+"([^"]*)"', re.MULTILINE
)
FULLY_INSTALLED = 4  # AppState StateFlags bit
# The client's package manifests (package/steam_client_<platform>.manifest) carry its build as "version".
CLIENT_VERSION = re.compile(r'^\s*"version"\s+"(\d+)"', re.MULTILINE)
SSA = "LicenseRef-Steam-Subscriber-Agreement"
# Folders where games collect the licenses of the libraries and fonts they ship.
BUNDLE_DIR = re.compile(r"(?i)^(licen[cs]es|third[-_ ]?party([-_ ]licen[cs]es)?)$")
KNOWN_IDS = frozenset(spdx for _, spdx in TEXT_IDS)


def _read(path: Path) -> str:
    return path.read_text(errors="replace")


def root_licenses(root: Path) -> list[str]:
    """Recognised ids of the LICENSE/COPYING files at the install root."""
    if not root.is_dir():
        return []
    files = sorted(f for f in root.iterdir() if f.is_file() and LICENSE_FILE.match(f.name))
    ids = (identify(_read(f)) for f in files)
    return list(dict.fromkeys(i for i in ids if i in KNOWN_IDS))


def bundled_note(root: Path) -> str:
    """'bundled components: MIT: a, b; ...' from a licenses/ folder, else ""."""
    if not root.is_dir():
        return ""
    groups: dict[str, list[str]] = defaultdict(list)
    for folder in sorted(d for d in root.iterdir() if d.is_dir() and BUNDLE_DIR.match(d.name)):
        for f in sorted(p for p in folder.iterdir() if p.is_file()):
            # Every recognised id is a free license; BSD/ISC texts never say
            # "BSD"/"ISC", so only the unrecognised rest goes to classify_text.
            text = _read(f)
            spdx = identify(text)
            if spdx in KNOWN_IDS:
                label = spdx
            else:
                label = "other free" if classify_text(text)[0] == "foss" else "not free"
            groups[label].append(f.stem)
    if not groups:
        return ""
    return "bundled components: " + "; ".join(
        f"{label}: {', '.join(names)}" for label, names in sorted(groups.items())
    )


def tool_version(tool: Path) -> str | None:
    """Last field of the tool's `version` file ("<timestamp> <name>"), None without one."""
    version = tool / "version"
    fields = version.read_text(errors="replace").split() if version.is_file() else []
    return fields[-1] if fields else None


def steam_client() -> bool:
    """Whether the Steam client is on PATH (pacman `steam` can be gone while the library stays)."""
    return shutil.which("steam") is not None


def remove_command(appid: str, installdir: str, stem: str) -> str:
    """The client's uninstall when it is installed, else rm of what that uninstall deletes:
    game folder, manifest (and .bak), Proton prefix, shader cache and workshop content."""
    if steam_client() and appid.isdigit():
        return f"steam steam://uninstall/{appid}"
    paths = [STEAM_APPS / f"{stem}.acf", STEAM_APPS / f"{stem}.acf.bak"]
    paths += [STEAM_APPS / "common" / installdir] if installdir else []
    if appid.isdigit():
        paths += [STEAM_APPS / sub / appid for sub in ("compatdata", "shadercache", "workshop/content")]
        paths.append(STEAM_APPS / f"workshop/appworkshop_{appid}.acf")
    found = [p for p in paths if p.exists()]
    return "rm -rf " + " ".join(shlex.quote(str(p)) for p in found)


def scan_compat_tools() -> list[Item]:
    """One Item per compat tool folder; Steam does not ship these, so no Subscriber Agreement."""
    items = []
    for tool in sorted(t for t in COMPAT_TOOLS.glob("*") if t.is_dir()):
        ids = root_licenses(tool)
        found = f"LICENSE files: {', '.join(ids)}" if ids else NO_TOOL_LICENSE
        items.append(
            Item(
                name=tool.name,
                version=tool_version(tool),
                source="steam",
                verdict="foss" if ids else "nonfree",
                license=" ".join(ids),
                reason=f"Steam compatibility tool; {found}",
                note=bundled_note(tool),
                removeCommand=f"rm -rf {shlex.quote(str(tool))}",
            ),
        )
    return items


def manifest_files() -> list[Path]:
    """Every appmanifest_*.acf, plus the .acf.bak of one whose .acf is gone (a half-done update/uninstall)."""
    acfs = sorted(STEAM_APPS.glob("appmanifest_*.acf"))
    baks = [b for b in sorted(STEAM_APPS.glob("appmanifest_*.acf.bak")) if not b.with_suffix("").exists()]
    return acfs + baks


def placeholder(fields: dict[str, str]) -> bool:
    """A manifest with nothing behind it: not fully installed, 0 bytes on disk, nothing downloaded or
    downloading. Steam writes one (StateFlags 1026, buildid 0) right after `steam://uninstall`
    of an app it still lists in libraryfolders.vdf, so the game is gone even though the .acf is back."""
    flags = fields.get("StateFlags", "")
    if not flags.isdigit() or int(flags) & FULLY_INSTALLED:
        return False
    empty = fields.get("SizeOnDisk", "0") == "0" and fields.get("BytesDownloaded", "0") == "0"
    return empty and not (STEAM_APPS / "downloading" / fields.get("appid", "-")).exists()


def client_version(root: Path) -> str | None:
    """The newest build among the client's package manifests (steamrt64, legacy ubuntu12), else None."""
    found = (
        CLIENT_VERSION.search(_read(f)) for f in sorted((root / "package").glob("steam_client_*.manifest"))
    )
    return max((m.group(1) for m in found if m), key=int, default=None)


def client_item() -> list[Item]:
    """The Steam client itself when its data tree is there (the curated `steam` verdict applies).

    Not while pacman has `steam`: that package is the same client and has its own row.
    """
    if any(PACMAN_DB.glob("steam-[0-9]*")):
        return []
    found = [d for d in CLIENT_DIRS if d.exists() or d.is_symlink()]
    if not found:
        return []
    root = CLIENT_DIRS[0]
    return [
        Item(
            name="steam",
            source="steam",
            version=client_version(root) if root.exists() else LINKS_ONLY,
            verdict="nonfree",
            license=SSA,
            reason="Steam client data tree (bootstrap, runtime, library)",
            url="https://store.steampowered.com/about/",
            removeCommand="rm -rf " + " ".join(shlex.quote(str(d)) for d in found),
        )
    ]


def orphan_workshop(appids: set[int]) -> list[Item]:
    """workshop/content/<appid> folders whose app has no manifest left: downloaded mods of a removed game."""
    items = []
    for folder in sorted(STEAM_APPS.glob("workshop/content/*")):
        if not folder.is_dir() or (folder.name.isdigit() and int(folder.name) in appids):
            continue
        state = STEAM_APPS / f"workshop/appworkshop_{folder.name}.acf"
        paths = [folder, *([state] if state.exists() else [])]
        items.append(
            Item(
                name=f"workshop content {folder.name}",
                source="steam",
                verdict="nonfree",
                license=SSA,
                reason="Steam Workshop content of an app with no manifest left (proprietary unless curated)",
                url=f"https://steamcommunity.com/app/{folder.name}/workshop/",
                removeCommand="rm -rf " + " ".join(shlex.quote(str(p)) for p in paths),
            )
        )
    return items


def scan_steam() -> list[Item]:
    """One Item per appmanifest and per compat tool; licenses as described in the module docstring."""
    manifests: list[dict[str, str]] = [
        dict(ACF_FIELD.findall(acf.read_text(errors="replace")))
        | {"_stem": acf.name.removesuffix(".bak").removesuffix(".acf"), "_bak": str(acf.suffix == ".bak")}
        for acf in manifest_files()
    ]
    manifests = [m for m in manifests if not placeholder(m)]
    appids = {int(m["appid"]) for m in manifests if m.get("appid", "").isdigit()}
    eulas = eulas_for(appids) if appids else {}
    items = []
    for fields in manifests:
        appid = fields.get("appid", "")
        root = STEAM_APPS / "common" / fields.get("installdir", "")
        own_eulas = eulas.get(int(appid), []) if appid.isdigit() else []
        license_ids = [SSA, *([f"LicenseRef-EULA-{appid}"] if own_eulas else [])]
        license_ids += root_licenses(root) if fields.get("installdir") else []
        notes = [f"EULA: {e.name} <{e.url.replace('.com//', '.com/')}>" for e in own_eulas]
        notes.append(bundled_note(root) if fields.get("installdir") else "")
        notes.append("manifest only as .acf.bak (its .acf is gone)" if fields["_bak"] == "True" else "")
        items.append(
            Item(
                name=fields.get("name", fields["_stem"]),
                version=fields.get("buildid"),
                source="steam",
                verdict="nonfree",
                license=" ".join(license_ids),
                reason="Steam app (proprietary unless curated)",
                note="; ".join(n for n in notes if n),
                url=f"https://store.steampowered.com/app/{appid}",
                removeCommand=remove_command(appid, fields.get("installdir", ""), fields["_stem"]),
            ),
        )
    return client_item() + items + orphan_workshop(appids) + scan_compat_tools()
