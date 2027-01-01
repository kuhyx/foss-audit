"""Cache folders a ~/src project builds from are found through its build records."""

import json
from pathlib import Path

from foss_audit import drop_cache_use, drop_other
from foss_audit.drop_common import Facts
from foss_audit.model import Item


def write(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data))


def home_with_projects(home: Path) -> dict[str, set[str]]:
    checkout = home / ".pub-cache/git/utils-1"
    roots = [f"file://{checkout}/gate%20lock", "../", "file:///usr/lib/flutter", f"file://{home}/src/app/sub"]
    write(home / "src/app/.dart_tool/package_config.json", {"packages": [{"rootUri": r} for r in roots]})
    assets = {
        "packageFolders": {f"{home}/.nuget/packages/": {}},
        "libraries": {
            "FastGeneric/3.3.1": {"type": "package", "path": "fastgeneric/3.3.1"},
            "Core/1.0": {"type": "project", "path": "../Core"},
        },
    }
    write(home / "src/cs/plugin/obj/project.assets.json", assets)
    write(home / "src/cs/node_modules/x/project.assets.json", assets)
    write(home / "src/bad/obj/project.assets.json", "{")
    write(home / "src/notes.txt", "")
    return drop_cache_use.used_folders(home=home)


def test_used_folders_reach_transitive_packages_and_shared_checkouts(tmp_path: Path) -> None:
    used = home_with_projects(tmp_path)
    assert used[f"{tmp_path}/.nuget/packages/fastgeneric/3.3.1"] == {"~/src/cs"}
    assert used[f"{tmp_path}/.pub-cache/git/utils-1/gate lock"] == {"~/src/app"}
    assert used[f"{tmp_path}/.pub-cache/git/utils-1"] == {"~/src/app"}
    assert str(tmp_path) not in used
    assert not any("/src/" in path or path.startswith("/usr") for path in used)
    assert drop_cache_use.used_folders(src=tmp_path / "none") == {}


def test_users_reads_the_paths_a_command_deletes(tmp_path: Path) -> None:
    used = home_with_projects(tmp_path)
    shared = "rm -rf ~/.pub-cache/git/utils-1; rm -rf ~/.pub-cache/hosted/other"
    assert drop_cache_use.users(shared, used, tmp_path) == ["~/src/app"]
    for command in (None, "rm -rf ~/.pub-cache/hosted/other", "rm 'unbalanced"):
        assert drop_cache_use.users(command, used, tmp_path) == []


def test_a_cache_folder_in_use_is_not_scored_as_free() -> None:
    folder = Path.home() / ".nuget/packages/fastgeneric/3.3.1"
    command = "rm -rf ~/.nuget/packages/fastgeneric/3.3.1"
    item = Item(name="fastgeneric", source="nuget-cache", verdict="foss", removeCommand=command)
    got, why = drop_other.score(item, Facts(packages={}, cache_used={str(folder): {"~/src/cs"}}))
    assert (got, why) == (50, "~/src/cs builds from it: broken until its next fetch")
    assert drop_other.score(item, Facts(packages={}))[0] == drop_other.CACHE_FREE
