"""Scan pacman's local database (native repo packages and AUR/foreign ones)."""

from __future__ import annotations

import subprocess

from foss_audit.licenses import classify_spdx, classify_text
from foss_audit.model import NO_LICENSE, Item, Verdict
from foss_audit.own_license import checkout_for_url, declared_license

# expac prints one line per package; fields are tab-separated and the
# multi-valued ones (%L licenses, %N required-by) are joined with the -l delimiter.
EXPAC_FORMAT = "%n\t%v\t%L\t%u\t%N"
LIST_DELIM = "|"
# AUR packages built from upstream's version control; their repo twin (the
# name without the suffix) packages the same project.
VCS_SUFFIXES = ("-git", "-svn", "-hg", "-bzr", "-fossil", "-darcs")


def _lines(cmd: list[str]) -> list[str]:
    """Run a command and return its non-empty stdout lines (empty on exit 1)."""
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    # pacman -Qdtq exits 1 when there are no orphans; that is not an error.
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"{cmd[0]} failed: {proc.stderr.strip()[:200]}")
    return [ln for ln in proc.stdout.splitlines() if ln]


def own_repo_verdict(url: str, verdict: Verdict, reason: str) -> tuple[Verdict, str]:
    """Re-classify one of kuhy's packages from its local checkout's LICENSE."""
    repo = checkout_for_url(url)
    lic = declared_license(repo, repo) if repo else ""
    if not lic:
        return verdict, reason
    new_verdict, new_reason = classify_text(lic)
    return new_verdict, new_reason or f"{lic} (LICENSE in {repo})"


def parse_expac(lines: list[str], explicit: set[str], foreign: set[str], orphans: set[str]) -> list[Item]:
    """Build Items from expac output lines."""
    items: list[Item] = []
    for line in lines:
        name, version, lic, url, required = (line.split("\t") + [""] * 5)[:5]
        license_expr = lic.replace(LIST_DELIM, " ")
        verdict, reason = classify_spdx(name, license_expr)
        own = "github.com/kuhyx/" in url
        if own and verdict != "foss":
            # kuhy's PKGBUILDs often just say "custom"; his checkout's LICENSE is the truth.
            verdict, reason = own_repo_verdict(url, verdict, reason)
        items.append(
            Item(
                name=name,
                version=version or None,
                source="aur" if name in foreign else "pacman",
                verdict=verdict,
                license=license_expr,
                reason=reason,
                url=url or None,
                explicit=name in explicit,
                orphan=name in orphans,
                own=own,
                requiredBy=[r for r in required.split(LIST_DELIM) if r],
                removeCommand=f"sudo pacman -Rns {name}",
            ),
        )
    return items


def vcs_base(name: str) -> str | None:
    """`mesa` for `mesa-git`; None when the name has no VCS suffix."""
    return next((name.removesuffix(s) for s in VCS_SUFFIXES if name.endswith(s) and len(name) > len(s)), None)


def _site(url: str | None) -> str:
    """URL without scheme, `www.` and trailing slash, for a same-upstream check."""
    rest = (url or "").lower().split("://", 1)[-1].removeprefix("www.")
    return rest.rstrip("/")


def repo_twins(names: list[str]) -> dict[str, tuple[str, str]]:
    """{name: (license, url)} from the sync databases; first repo wins, unknown names are left out."""
    twins: dict[str, tuple[str, str]] = {}
    for line in _lines(["expac", "-S", "-l", LIST_DELIM, "%n\t%L\t%u", *names]):
        name, lic, url = (line.split("\t") + [""] * 3)[:3]
        twins.setdefault(name, (lic.replace(LIST_DELIM, " "), url))
    return twins


def unclear(reason: str) -> bool:
    """The PKGBUILD names no license, or one the classifier does not know (`custom`)."""
    return reason == NO_LICENSE or reason.startswith("unrecognised license")


def apply_vcs_twins(items: list[Item]) -> None:
    """Re-classify AUR VCS packages that their PKGBUILD leaves unclear by their repo twin's license.

    2026-12-07: mesa-git and lib32-mesa-git came out non-free because the AUR
    PKGBUILD says only `custom`, while Arch's mesa (same upstream) says
    MIT AND BSD-3-Clause AND SGI-B-2.0. The twin counts only when its URL is
    the same upstream, so a same-named but unrelated package cannot vouch.
    """
    todo = [
        (i, base) for i in items if i.source == "aur" and unclear(i.reason) and (base := vcs_base(i.name))
    ]
    if not todo:
        return
    twins = repo_twins(sorted({base for _, base in todo}))
    for item, base in todo:
        lic, url = twins.get(base, ("", ""))
        if not lic or _site(url) != _site(item.url):
            continue
        verdict, reason = classify_spdx(base, lic)
        if verdict != "nonfree":
            item.verdict = verdict
            said = item.license or "nothing"
            twin = f"license of the repo package {base} (same upstream {url})"
            item.reason = f"{lic}: {twin}; the AUR PKGBUILD says {said}"
            item.reason += f"; {reason}" if reason else ""


def scan() -> list[Item]:
    """Return every installed pacman package."""
    rows = _lines(["expac", "-Q", "-l", LIST_DELIM, EXPAC_FORMAT])
    explicit = set(_lines(["pacman", "-Qqe"]))
    foreign = set(_lines(["pacman", "-Qqm"]))
    orphans = set(_lines(["pacman", "-Qdtq"]))
    items = parse_expac(rows, explicit, foreign, orphans)
    apply_vcs_twins(items)
    return items


def owned_by_pacman(paths: list[str]) -> set[str]:
    """Return the subset of paths that some installed package owns."""
    if not paths:
        return set()
    proc = subprocess.run(["pacman", "-Qqo", *paths], capture_output=True, text=True, check=False)
    # pacman reports unowned paths on stderr and still owns-lists the rest in order;
    # map back via the error lines instead of trusting stdout order. Match whole
    # lines: "No package owns /usr/bin/pacman.orig" must not unown /usr/bin/pacman.
    prefix = "error: No package owns "
    unowned = {line.removeprefix(prefix) for line in proc.stderr.splitlines() if line.startswith(prefix)}
    return set(paths) - unowned
