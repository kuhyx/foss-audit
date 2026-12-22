"""Write the browser version's data next to the built page: the Python it runs, the catalog and a sample.

    python3 scripts/site_data.py OUTDIR

Nothing here reads this machine: the verdicts are the curated entries named in
data/public/catalog.json and the sample is an invented list of well-known packages.
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from foss_audit import curated_files, web  # noqa: E402

MODULES = ("__init__", "model", "licenses", "curated_files", "curated", "web")
MACHINE_NOTE = " (manually verified custom license)"


def catalog() -> dict[str, object]:
    """The public subset of data/curated/."""
    public = json.loads((ROOT / "data/public/catalog.json").read_text())
    curated = curated_files.load(curated_files.CURATED_DIR)["verdicts"]
    verdicts = {}
    for key in public["verdicts"]:
        verdict, reason = curated[key][:2]
        reason = public["reasons"].get(key, reason).replace(MACHINE_NOTE, "")
        verdicts[key] = [verdict, _without_links(reason)]
    return {"verdicts": verdicts, "alternatives": public["alternatives"]}


def _without_links(reason: str) -> str:
    """Drop `(https://...)` and `(shipped copy of https://...)` asides."""
    head, mark, rest = reason.partition(" (https://")
    if not mark:
        head, mark, rest = reason.partition(" (shipped copy of https://")
    return head + rest.partition(")")[2] if mark else reason


# (name, version, license, url, the sample package that pulled it in)
SAMPLE_PACMAN = (
    ("firefox", "156.0-1", "MPL-2.0", "https://www.mozilla.org/firefox/", ""),
    ("chromium", "151.0.7922.71-1", "BSD-3-Clause", "https://www.chromium.org/", ""),
    ("google-chrome", "151.0.7922.71-1", "custom:chrome", "https://www.google.com/chrome", ""),
    ("discord", "1:1.0.120-1", "custom", "https://discord.com", ""),
    ("steam", "1.0.0.85-4", "LicenseRef-steam-subscriber-agreement", "https://steampowered.com", ""),
    ("spotify", "1:1.2.74-1", "custom", "https://www.spotify.com", ""),
    ("visual-studio-code-bin", "1.108.0-1", "custom: commercial", "https://code.visualstudio.com/", ""),
    ("obsidian", "1.10.3-1", "custom:Commercial", "https://obsidian.md", ""),
    ("nvidia-utils", "600.40-1", "LicenseRef-nvidia", "https://www.nvidia.com/", "steam"),
    (
        "linux-firmware-amdgpu",
        "20261201-1",
        "LicenseRef-amdgpu",
        "https://gitlab.com/kernel-firmware",
        "linux",
    ),
    ("linux", "6.18.8.arch1-1", "GPL-2.0-only", "https://github.com/archlinux/linux", ""),
    ("bash", "5.3.3-2", "GPL-3.0-or-later", "https://www.gnu.org/software/bash/", "git"),
    (
        "coreutils",
        "9.9-1",
        "GPL-3.0-or-later  GFDL-1.3-or-later",
        "https://www.gnu.org/software/coreutils/",
        "linux",
    ),
    ("git", "2.53.0-1", "GPL-2.0-only", "https://git-scm.com/", ""),
    ("vlc", "3.0.23-2", "LGPL-2.1-or-later  GPL-2.0-or-later", "https://www.videolan.org/vlc/", ""),
    ("gimp", "3.0.6-1", "GPL-3.0-or-later  LGPL-3.0-or-later", "https://www.gimp.org/", ""),
    ("7zip", "25.01-1", "LGPL-2.1-or-later  BSD-3-Clause  LicenseRef-UnRAR", "https://www.7-zip.org/", ""),
)


REASONS = ("Explicitly installed", "Installed as a dependency for another package")


def sample_text() -> str:
    """`pacman -Qi` output for the invented sample."""
    blocks = [
        f"Name            : {name}\nVersion         : {version}\nURL             : {url}\n"
        f"Licenses        : {lic}\nRequired By     : {parent or 'None'}\nOptional For    : None\n"
        f"Install Reason  : {REASONS[bool(parent)]}\n"
        for name, version, lic, url, parent in SAMPLE_PACMAN
    ]
    return "\n".join(blocks)


def main(out: Path) -> None:
    """Write py.json and sample.json into `out`."""
    public = json.dumps(catalog())
    # ast.unparse drops the comments, which are notes for this repo, not for visitors.
    texts = {f"{name}.py": (ROOT / f"foss_audit/{name}.py").read_text() for name in MODULES}
    sources = {name: ast.unparse(ast.parse(text)) for name, text in texts.items()}
    (out / "py.json").write_text(json.dumps({"files": sources, "catalog": public}))
    (out / "sample.json").write_text(web.handle(sample_text(), "{}", public))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
