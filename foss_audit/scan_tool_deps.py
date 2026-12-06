"""pipx and uv tools with the dependencies their venvs hold (sources pipx / uv-tool).

scan_python finds each tool's own distribution. Every other dist-info in a tool
venv is read like project-deps reads a ~/src venv (pre-commit's dist-info reader,
memoised by METADATA size+mtime; blanks from the ~/src checkout or PyPI) and
becomes an item of the same source: one per name, versions merged across venvs,
`requiredBy` the tools whose venv holds it. It goes with its tool, so its remove
command uninstalls every tool holding it. Editable/local-dir installs are skipped.
A dependency named like a tool of the same source only adds the other tools to
that tool's `requiredBy`, so no source+name pair repeats.
"""

from __future__ import annotations

import shlex
from pathlib import Path

from foss_audit import memo, scan_cache_pip_net, scan_cache_pip_used, scan_python
from foss_audit.cache_common import to_items
from foss_audit.model import Item, Source
from foss_audit.remove_cmd import removing
from foss_audit.scan_cache_pip import artifacts, per_version
from foss_audit.scan_cache_pip_meta import norm
from foss_audit.scan_project_deps import python_installed

PIPX_REMOVE = "pipx uninstall {name}"
UV_REMOVE = "uv tool uninstall {name}"


def with_deps(tools: list[Item], root: Path, source: Source, remove: str) -> list[Item]:
    """`tools` plus one Item per other distribution their venvs under `root` hold."""
    venvs = sorted(p for p in root.glob("*") if p.is_dir())
    store = memo.Memo.for_source(source)
    records, where = python_installed(venvs, store, f"{source} venv")
    store.save()
    holders = {name: sorted(v.name for v in paths) for name, paths in where.items()}
    by_name = {norm(t.name): t for t in tools}
    for name, tool in by_name.items():
        others = [v for v in holders.get(name, []) if norm(v) != name]
        tool.requiredBy = sorted({*tool.requiredBy, *others})
    deps = [r for r in records if r.name not in by_name]
    resolved = scan_cache_pip_net.resolve(per_version(deps), scan_cache_pip_used.checkouts())
    items = to_items(source, artifacts(resolved), {n: set(h) for n, h in holders.items()})
    for item in items:
        names = holders[item.name]
        command = " && ".join(remove.format(name=shlex.quote(n)) for n in names)
        removing(item, command, f"dependency of {', '.join(names)}: it goes with the tool's venv")
    return [*tools, *items]


def scan_pipx() -> list[Item]:
    """pipx tools and their venvs' dependencies."""
    return with_deps(scan_python.scan_pipx(), scan_python.PIPX_VENVS, "pipx", PIPX_REMOVE)


def scan_uv_tools() -> list[Item]:
    """`uv tool install` tools and their venvs' dependencies."""
    return with_deps(scan_python.scan_uv_tools(), scan_python.UV_TOOLS, "uv-tool", UV_REMOVE)
