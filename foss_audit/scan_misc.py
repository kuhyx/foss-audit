"""Scan the non-package-manager sources: npm, cargo, flatpak, AppImages, /opt,
~/.local/bin (Wine and Waydroid are scan_games.py, Steam is scan_steam.py).

Most of these carry no license metadata, so they default to "nonfree" (no
license grant) and data/curated/ supplies the real verdict. Scripts are
traced to their pip distribution or their checkout's LICENSE instead.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from foss_audit.cited_terms import cited_item, is_elf
from foss_audit.exec_wrapper import wrapper_item
from foss_audit.flatpak_appstream import license_and_homepage, verdict
from foss_audit.go_buildinfo import go_checkout
from foss_audit.licenses import classify_text
from foss_audit.local_bin_remove import bin_remove
from foss_audit.model import NO_LICENSE, Item
from foss_audit.own_license import license_for_path, origin_of, repo_root
from foss_audit.pnpm_shim import pnpm_item
from foss_audit.remove_cmd import module_name, removing, shell_path, sudo_to_delete
from foss_audit.scan_pacman import owned_by_pacman
from foss_audit.scan_python import dist_license, script_owners

HOME = Path.home()
# Installers drop these into ~/.local/bin and they belong to another source.
OPT_ROOT = Path("/opt")
TOOL_ROOTS = (HOME / ".local/share/pipx", HOME / ".local/share/uv")


def unknown(name: str, source: str, **kw: object) -> Item:
    """An Item with no license evidence: nonfree until data/curated/ says otherwise."""
    kw.setdefault("reason", NO_LICENSE)
    return Item(name=name, source=source, verdict="nonfree", **kw)  # type: ignore[arg-type]


def scan_npm_global() -> list[Item]:
    """Global npm packages of the node first on PATH."""
    npm = shutil.which("npm")
    if not npm:
        return []
    root = Path(
        subprocess.run([npm, "root", "-g"], capture_output=True, text=True, check=True).stdout.strip()
    )
    return npm_items(npm_manifests(root))


def npm_manifests(root: Path) -> list[Path]:
    """package.json of every top-level and @scoped package under a node_modules root."""
    return sorted([*root.glob("*/package.json"), *root.glob("@*/*/package.json")])


def npm_items(manifests: list[Path], remove: str = "npm uninstall -g", where: str = "") -> list[Item]:
    """One Item per global npm package; `where` prefixes the reason."""
    items: list[Item] = []
    for pkg_json in manifests:
        pkg = pkg_json.parent
        if pkg.is_symlink():
            # `npm link` of a local project: kuhy's own tutorial/tool code.
            linked = from_checkout(pkg.name, "npm-global", pkg_json.resolve(), "npm link")
            items.append(removing(linked, f"{remove} {module_name(pkg)}"))
            continue
        data = json.loads(pkg_json.read_text())
        # Some packages (qwen-code) ship only a LICENSE file, no manifest field.
        lic = data.get("license") or license_for_path(pkg_json)[0]
        verdict, reason = classify_text(lic if isinstance(lic, str) else json.dumps(lic))
        items.append(
            Item(
                name=data.get("name", pkg.name),
                version=data.get("version"),
                source="npm-global",
                verdict=verdict,
                license=str(lic),
                reason="; ".join(r for r in (where, reason) if r),
                url=data.get("homepage"),
                removeCommand=f"{remove} {data.get('name', pkg.name)}",
            ),
        )
    return items


def scan_cargo() -> list[Item]:
    """Crates installed with `cargo install` (license is not recorded locally)."""
    crates = HOME / ".cargo/.crates2.json"
    if not crates.is_file():
        return []
    installs = json.loads(crates.read_text()).get("installs", {})
    items = []
    for key in sorted(installs):
        name, version = key.split(" ")[:2]
        items.append(unknown(name, "cargo", version=version, removeCommand=f"cargo uninstall {name}"))
    return items


def scan_flatpak() -> list[Item]:
    """Flatpak applications (not runtimes)."""
    flatpak = shutil.which("flatpak")
    if not flatpak:
        return []
    out = subprocess.run(
        [flatpak, "list", "--app", "--columns=application,version"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    items = []
    for line in out.splitlines():
        app, _, version = line.partition("\t")
        lic, homepage = license_and_homepage(app)
        judged, reason = verdict(lic)
        items.append(
            Item(
                name=app,
                source="flatpak",
                version=version or None,
                verdict=judged,
                license=lic,
                reason=reason or f"{lic} (AppStream project_license)",
                url=homepage,
                removeCommand=f"flatpak uninstall {app}",
            )
        )
    return items


def scan_appimages() -> list[Item]:
    """AppImages up to three levels below $HOME (bounded walk, no full sweep)."""
    found: list[Path] = []
    for depth in ("*", "*/*", "*/*/*"):
        found += [p for p in HOME.glob(f"{depth}.[Aa]pp[Ii]mage") if p.is_file()]
    return [
        unknown(
            p.name.rsplit(".", 1)[0], "appimage", reason=str(p), removeCommand=f"rm {shell_path(p, HOME)}"
        )
        for p in sorted(set(found))
    ]


def scan_opt() -> list[Item]:
    """Directories in /opt that no pacman package owns."""
    dirs = sorted(str(p) for p in OPT_ROOT.iterdir() if p.is_dir())
    owned = owned_by_pacman(dirs)
    return [
        unknown(
            Path(d).name,
            "opt",
            reason=d,
            removeCommand=f"{sudo_to_delete(Path(d))}rm -rf {shell_path(Path(d), HOME)}",
        )
        for d in dirs
        if d not in owned
    ]


def from_checkout(name: str, source: str, path: Path, how: str) -> Item:
    """An Item licensed by the checkout or package directory holding `path`."""
    lic, own = license_for_path(path)
    verdict, reason = classify_text(lic)
    return Item(
        name=name,
        source=source,  # type: ignore[arg-type]
        verdict=verdict,
        license=lic,
        reason=f"{how}; {reason}" if reason else how,
        own=own,
    )


def go_built_item(name: str, source: str, target: Path, prefix: str) -> Item | None:
    """An Item licensed by the kuhyx checkout a Go binary's build info names, else None."""
    found = go_checkout(target) if target.is_file() else None
    if found is None:
        return None
    module, checkout = found
    # go.mod need not exist: only its directory is looked up for the LICENSE.
    return from_checkout(
        name, source, checkout / "go.mod", f"{prefix}built from Go module {module} in {checkout}"
    )


def classify_local_bin(path: Path, owners: dict[str, Path]) -> Item | None:
    """One ~/.local/bin entry; None when it belongs to another scanned source.

    Order: pip entry point (its distribution's license), symlink into a
    checkout, loose copy of a file tracked in one of kuhy's repos, else nothing
    grants a license.
    """
    target = path.resolve()
    if any(target.is_relative_to(r) for r in TOOL_ROOTS):
        return None
    meta = owners.get(str(path))
    if meta is not None:
        dist, _, lic, url, own = dist_license(meta)
        verdict, reason = classify_text(lic)
        how = f"entry point of {dist}"
        return Item(
            name=path.name,
            source="local-bin",
            verdict=verdict,
            license=lic,
            reason=f"{how}; {reason}" if reason else how,
            url=url or None,
            own=own,
        )
    link = f"-> {target}"
    # A symlink into a checkout or a licensed package dir (npm) speaks for itself.
    if path.is_symlink() and (repo_root(target.parent) or license_for_path(target)[0]):
        return from_checkout(path.name, "local-bin", target, link)
    # Otherwise trace it to the tracked file it was copied or compiled from:
    # ~/.local/share/book-guard-desktop/.../book_guard_desktop <- book_guard_desktop.dart.
    origin = origin_of(target)
    if origin is not None:
        how = f"{link}, built from {origin}" if path.is_symlink() else f"copy of {origin}"
        return from_checkout(path.name, "local-bin", origin, how)
    built = go_built_item(path.name, "local-bin", target, f"{link}, " if path.is_symlink() else "")
    cited = built or cited_item(path.name, target, link)
    if cited is not None or path.is_symlink():
        return cited or from_checkout(path.name, "local-bin", target, link)
    # A hand-placed script is kuhy's own; a native binary is someone else's.
    # A pnpm-generated shim is licensed by the package it execs, a wrapper
    # by the checkout holding the file it execs.
    script = target.is_file() and not is_elf(target)
    kind = "script" if script else "binary"
    traced = (pnpm_item(path, target) or wrapper_item(path, target, HOME)) if script else None
    return traced or unknown(
        path.name, "local-bin", reason=f"{kind} in ~/.local/bin; {NO_LICENSE}", own=script, loose=True
    )


def version_from_link(path: Path) -> str | None:
    """`<ver>` when `path` is a symlink into a `.../versions/<ver>` path, else None.

    Self-updating native installs (claude: ~/.local/share/claude/versions/2.1.150)
    keep one file or directory per version and link the newest into ~/.local/bin.
    """
    if not path.is_symlink():
        return None
    parts = path.resolve().parts
    # The last `versions` that has a component after it names the version.
    for index in range(len(parts) - 2, -1, -1):
        if parts[index] == "versions":
            return parts[index + 1]
    return None


def scan_local_bin() -> list[Item]:
    """Scripts and binaries in ~/.local/bin not owned by pipx/uv."""
    root = HOME / ".local/bin"
    if not root.is_dir():
        return []
    owners = script_owners()
    # __pycache__ is Python's bytecode of the scripts beside it, not a program.
    entries = [p for p in sorted(root.iterdir()) if p.exists() and p.name != "__pycache__"]
    found = [(p, classify_local_bin(p, owners)) for p in entries]
    items = [(p, bin_remove(i, p, owners.get(str(p)), HOME)) for p, i in found if i is not None]
    for p, item in items:
        item.version = item.version or version_from_link(p)
    return [item for _, item in items]
