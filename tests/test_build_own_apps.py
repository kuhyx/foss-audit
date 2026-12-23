"""scripts/build_own_apps.py: the licence table of kuhy's phone apps."""

import subprocess

import pytest

from scripts import build_own_apps as own

MIT = "MIT License\n\nCopyright (c) 2026 X\n\nPermission is hereby granted, free of charge\n"


@pytest.fixture
def repo(tmp_path):
    def make(name, files, licence=MIT, remote=""):
        root = tmp_path / name
        root.mkdir()
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        for rel, text in ({"LICENSE": licence} if licence else {}).items() | files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
        if remote:
            url = f"https://github.com/kuhyx/{remote}.git"
            subprocess.run(["git", "-C", str(root), "remote", "add", "origin", url], check=True)
        return root

    return make


def gradle(app):
    return {"android/app/build.gradle.kts": f'applicationId = "{app}"\n'}


def test_a_public_repo_is_listed_and_a_private_one_only_falls_under_the_catch_all(repo):
    repos = [
        repo("shop", gradle("com.kuhy.shop"), remote="shop-app"),
        repo(
            "diary",
            {"app/src/main/AndroidManifest.xml": '<manifest a="1" package="com.kuhy.diary">'},
            remote="diary",
        ),
        repo("tool", {"main.py": ""}, licence=""),
    ]
    rows, problems = own.table(repos, {"shop-app"})
    assert rows == {
        "com.kuhy.shop": ["shop-app", "MIT"],
        "com.kuhy.*": ["", "MIT"],
        "dev.kuhy.*": ["", "MIT"],
    }
    assert problems == []


def test_an_app_without_a_licence_stops_the_catch_all_and_is_named(repo):
    repos = [
        repo("shop", gradle("com.kuhy.shop")),
        repo("bare", gradle("dev.kuhy.bare"), licence="", remote="bare"),
    ]
    rows, problems = own.table(repos, {"bare"})
    assert rows == {"dev.kuhy.bare": ["bare", ""]}
    assert problems == ["MIT: shop", "no licence: bare"]


def test_a_game_outside_the_catch_all_does_not_stop_it(repo):
    game = {"export_presets.cfg": 'package/unique_name="io.itch.kuhyx.game"\n'}
    rows, problems = own.table([repo("shop", gradle("com.kuhy.shop")), repo("game", game, licence="")], set())
    assert (list(rows), problems) == (["com.kuhy.*", "dev.kuhy.*"], [])


def test_ids_of_other_people_are_left_out(repo):
    assert own.app_ids(repo("fork", gradle("org.other.app"))) == set()
