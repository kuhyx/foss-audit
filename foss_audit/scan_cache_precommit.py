"""Scan pre-commit's cache (~/.cache/pre-commit): the packages its hook environments installed.

Each `repo*` dir is one hook repo at one ref (with its `additional_dependencies`), as
recorded in `db.db` (sqlite, opened read-only). Its `py_env-*` virtualenvs are read
like pip's dist-info dirs (scan_cache_pip_read.read_dist_dir, then the ~/src checkout
or PyPI for a blank license) and its `node_env-*` node_modules like npm-cache
(scan_cache_js). One Item per package name over all envs (a name in both ecosystems
gets an ` [npm]` suffix on the npm one). `requiredBy` lists the ~/src projects whose
`.pre-commit-config.yaml` names a hook repo with the package in its env.

Removing: `rm -rf` of the env dirs holding the package (pre-commit reinstalls an env
on its hook's next run); deleting a `repo*` dir would leave db.db pointing at it,
so when many envs hold it the command is `pre-commit clean` (the whole cache).
"""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from foss_audit import memo, scan_cache_pip_net, scan_cache_pip_used
from foss_audit.cache_common import SRC, CachedArtifact, project_files, project_of, to_items
from foss_audit.model import Item, Source
from foss_audit.remove_cmd import removing, shell_path
from foss_audit.scan_cache_js import Copy, dir_entries, dir_found, node_packages, read_copies
from foss_audit.scan_cache_npm import merge
from foss_audit.scan_cache_pip import artifacts, per_version
from foss_audit.scan_cache_pip_meta import Record
from foss_audit.scan_cache_pip_read import read_dist_dir

SOURCE: Source = "pre-commit-cache"
HOME = Path.home()
PRE_COMMIT = HOME / ".cache/pre-commit"
ORIGIN = "pre-commit hook env"
WHERE_NODE = "pre-commit node_env"
CONFIG = ".pre-commit-config.yaml"
REPO_LINE = re.compile(r"""^\s*-?\s*repo:\s*['"]?([^\s'"#]+)""", re.MULTILINE)
# More env dirs than this and the command is `pre-commit clean`.
MAX_ENVS = 8
SHOWN_REPOS = 3


@dataclass(frozen=True)
class HookRepo:
    """One `repo*` dir: the hook repo URL, its ref and additional_dependencies (from db.db)."""

    path: Path
    url: str = ""
    ref: str = ""
    deps: str = ""

    @property
    def label(self) -> str:
        if not self.url:
            return f"{self.path.name} (not in db.db)"
        extra = f" +{self.deps}" if self.deps else ""
        return f"{self.url}@{self.ref}{extra}" if self.ref else f"{self.url}{extra}"


def split_repo(repo: str) -> tuple[str, str]:
    """db.db's `repo` column as (url, additional_dependencies): pre-commit appends `:<deps>`."""
    scheme = repo.find("://")
    colon = repo.find(":", scheme + 3 if scheme >= 0 else 0)
    return (repo[:colon], repo[colon + 1 :]) if colon >= 0 else (repo, "")


def norm_url(url: str) -> str:
    return url.strip().lower().removesuffix("/").removesuffix(".git")


def db_rows(root: Path) -> dict[str, tuple[str, str]]:
    """`repo*` dir name -> (repo, ref) from db.db; none when it is missing or unreadable."""
    db = root / "db.db"
    if not db.is_file():
        return {}
    try:
        with closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)) as conn:
            rows = conn.execute("SELECT repo, ref, path FROM repos").fetchall()
    except sqlite3.Error:
        return {}
    return {Path(path).name: (repo, ref) for repo, ref, path in rows}


def hook_repos(root: Path) -> list[HookRepo]:
    """Every `repo*` dir under `root`, with its URL and ref when db.db has them."""
    rows = db_rows(root)
    repos: list[HookRepo] = []
    for entry in dir_entries(root):
        if not (entry.name.startswith("repo") and entry.is_dir(follow_symlinks=False)):
            continue
        repo, ref = rows.get(entry.name, ("", ""))
        url, deps = split_repo(repo) if repo else ("", "")
        repos.append(HookRepo(Path(entry.path), url, ref, deps))
    return repos


def envs(repo: HookRepo, prefix: str) -> list[Path]:
    return [Path(e.path) for e in dir_entries(repo.path) if e.name.startswith(prefix) and e.is_dir()]


def dist_infos(env: Path) -> list[Path]:
    """The `*.dist-info` dirs of a virtualenv's site-packages."""
    found: list[Path] = []
    for lib in dir_entries(env / "lib"):
        if lib.name.startswith("python"):
            site = Path(lib.path) / "site-packages"
            found += [Path(e.path) for e in dir_entries(site) if e.name.endswith(".dist-info")]
    return found


def _decode(data: dict[str, object]) -> Record:
    record = Record.from_json(data)
    memo.require_text(record.name, record.version, record.license, record.license_from)
    return record


def read_dist(dist: Path, store: memo.Memo, origin: str = ORIGIN) -> Record | None:
    """The Record of one dist-info dir, memoized by its METADATA when the license is its own."""
    meta = dist / "METADATA"
    key = f"py|{memo.stat_key(meta)}"
    stored, hit = store.recall(key, _decode)
    if stored:
        return hit
    records = read_dist_dir(meta, origin) or []
    record = records[0] if records else None
    if record is not None and memo.reusable(record.license, record.license_from):
        store.put(key, record.to_json())
    return record


def python_packages(repos: list[HookRepo], store: memo.Memo) -> tuple[list[Record], dict[str, list[Path]]]:
    """Records of every dist-info (each name-version read once) and name -> env dirs holding it."""
    records: dict[str, Record | None] = {}
    where: dict[str, list[Path]] = {}
    for repo in repos:
        for env in envs(repo, "py_env-"):
            for dist in dist_infos(env):
                if dist.name not in records:
                    records[dist.name] = read_dist(dist, store)
                record = records[dist.name]
                if record is not None:
                    where.setdefault(record.name, []).append(env)
    return [r for r in records.values() if r is not None], where


def node_packages_of(
    repos: list[HookRepo], store: memo.Memo
) -> tuple[list[CachedArtifact], dict[str, list[Path]]]:
    """npm artifacts of every node_env and name -> env dirs holding it."""
    copies: list[Copy] = []
    for repo in repos:
        for env in envs(repo, "node_env-"):
            for name, pkg in node_packages(env / "lib/node_modules"):
                key = f"node|{memo.stat_key(pkg / 'package.json')}"
                copies.append(Copy(key, env, partial(dir_found, pkg, name, "", WHERE_NODE)))
    readings = read_copies(SOURCE, copies, store)
    where: dict[str, list[Path]] = {}
    for reading, env in readings:
        where.setdefault(reading.name, []).append(env)
    return merge(f for f, _ in readings), where


def config_users(root: Path) -> dict[str, set[str]]:
    """Normalised hook repo URL -> the projects under `root` whose .pre-commit-config.yaml names it."""
    users: dict[str, set[str]] = {}
    for path in project_files([CONFIG], root):
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        for url in REPO_LINE.findall(text):
            users.setdefault(norm_url(url), set()).add(project_of(path, root))
    return users


def scan_precommit_cache() -> list[Item]:
    """Every package installed in a pre-commit hook env, with the hook repos that hold it."""
    store = memo.Memo.for_source(SOURCE)
    repos = hook_repos(PRE_COMMIT)
    records, py_where = python_packages(repos, store)
    node_arts, node_where = node_packages_of(repos, store)
    store.save()
    resolved = scan_cache_pip_net.resolve(per_version(records), scan_cache_pip_used.checkouts())
    arts = artifacts(resolved)
    where = dict(py_where)
    for art in node_arts:
        name = f"{art.name} [npm]" if art.name in py_where else art.name
        where[name] = node_where[art.name]
        art.name = name
        arts.append(art)
    by_path = {repo.path: repo for repo in repos}
    users = config_users(SRC)
    used_by: dict[str, set[str]] = {}
    for name, env_dirs in where.items():
        for env in env_dirs:
            used_by.setdefault(name, set()).update(users.get(norm_url(by_path[env.parent].url), ()))
    items = to_items(SOURCE, arts, used_by)
    for item in items:
        finish(item, sorted(set(where[item.name])), by_path)
    return items


def finish(item: Item, env_dirs: list[Path], by_path: dict[Path, HookRepo]) -> None:
    """Name the hook repos in the note and set the remove command."""
    labels = sorted({by_path[env.parent].label for env in env_dirs})
    more = f" +{len(labels) - SHOWN_REPOS} more" if len(labels) > SHOWN_REPOS else ""
    item.note = f"{item.note}; in {len(env_dirs)} hook env(s) of {', '.join(labels[:SHOWN_REPOS])}{more}"
    if len(env_dirs) > MAX_ENVS:
        removing(
            item, "pre-commit clean", f"in {len(env_dirs)} hook envs: clears the whole cache, hooks reinstall"
        )
        return
    paths = " ".join(shell_path(env, HOME) for env in env_dirs)
    removing(item, f"rm -rf {paths}", "pre-commit reinstalls a hook env on its next run")
