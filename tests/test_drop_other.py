"""drop-safety v2: build deps, tool facts, curves, mention rules and the non-pacman scorer."""

import json
import os
from pathlib import Path

from foss_audit import drop_build, drop_other, drop_tools
from foss_audit.drop_common import UNSEEN_CURVE, USE_CURVE, Facts, curve, dictionary, mentioned
from foss_audit.drop_pacman_db import Package
from foss_audit.drop_safety import score
from foss_audit.drop_usage import Use
from foss_audit.model import Item

DAY = 86400.0
NOW = 1_800_000_000.0


def facts(**kw: object) -> Facts:
    base: dict[str, object] = {"packages": {}, "now": NOW, "history_start": NOW - 300 * DAY}
    base.update(kw)
    return Facts(**base)  # type: ignore[arg-type]


def other(source: str, name: str = "tool", **kw: object) -> Item:
    return Item(name=name, source=source, verdict="foss", **kw)  # type: ignore[arg-type]


def test_curves_interpolate_and_stay_flat_past_the_ends():
    assert curve(USE_CURVE, -1) == USE_CURVE[0][1]
    assert curve(USE_CURVE, 10_000) == USE_CURVE[-1][1]
    assert curve(USE_CURVE, 200) != curve(USE_CURVE, 600)
    assert curve(UNSEEN_CURVE, 100) < curve(UNSEEN_CURVE, 500)


def test_parse_srcinfo_and_build_deps_keep_installed_builds_only(tmp_path: Path):
    srcinfo = "pkgbase = foo\n\tmakedepends = meson>=1\n\tcheckdepends_x86_64 = python-pytest\n"
    text = srcinfo + "\tdepends = glib2\npkgname = foo\n"
    assert drop_build.parse_srcinfo(text) == (["foo"], ["meson", "python-pytest"])
    for clone, body in (("foo", text), ("gone", "pkgname = gone\n\tmakedepends = mold\n")):
        (tmp_path / clone).mkdir()
        (tmp_path / clone / ".SRCINFO").write_text(body)
    packages = {n: Package(n) for n in ("foo", "meson", "mold")}
    packages["muon"] = Package("muon", provides=["python-pytest"])
    assert drop_build.build_deps(packages, (tmp_path,)) == {"meson": ["foo"], "muon": ["foo"]}


def test_tool_programs_reads_links_cargo_and_entry_points(tmp_path: Path):
    bin_dir = tmp_path / ".local/bin"
    bin_dir.mkdir(parents=True)
    os.symlink(str(tmp_path / ".local/share/pipx/venvs/git-filter-repo/bin/git-filter-repo"), bin_dir / "gfr")
    os.symlink(str(tmp_path / ".local/share/uv/tools/ruff/bin/ruff"), bin_dir / "ruff")
    (tmp_path / ".cargo").mkdir()
    installs = {"installs": {"counts 1.0 (registry+x)": {"bins": ["counts"]}}}
    (tmp_path / ".cargo/.crates2.json").write_text(json.dumps(installs))
    dist = tmp_path / ".local/lib/python3.14/site-packages/Py_Virtual.Display-3.0.dist-info"
    dist.mkdir(parents=True)
    (dist / "entry_points.txt").write_text("[console_scripts]\npvd = x:main\n[other]\nno = y\n")
    found = drop_tools.tool_programs(tmp_path)
    assert found["pipx:git-filter-repo"] == ["gfr"]
    assert found["uv-tool:ruff"] == ["ruff"]
    assert found["cargo:counts"] == ["counts"]
    assert found["pip-user:py-virtual-display"] == ["pvd"]


def test_project_activity_reads_the_head_log(tmp_path: Path):
    logs = tmp_path / "repo/.git/logs"
    logs.mkdir(parents=True)
    (logs / "HEAD").write_text(
        "a b K <k@x> 1700000000 +0100\tcommit: one\na b K <k@x> 1750000000 +0100\tcommit\n"
    )
    (tmp_path / "bare/.git").mkdir(parents=True)
    (tmp_path / "bare/.git/index").write_text("")
    (tmp_path / "file").write_text("")
    found = drop_tools.project_activity(tmp_path)
    assert found["~/src/repo"] == 1750000000.0
    assert "~/src/bare" in found and "~/src/file" not in found


def test_conda_dependents_per_env(tmp_path: Path):
    for env_meta in (tmp_path / "conda-meta", tmp_path / "envs/copo/conda-meta"):
        env_meta.mkdir(parents=True)
    (tmp_path / "conda-meta/requests.json").write_text(
        json.dumps({"name": "requests", "depends": ["certifi >=1"]})
    )
    (tmp_path / "envs/copo/conda-meta/xz.json").write_text(
        json.dumps({"name": "xz", "depends": ["xz-tools"]})
    )
    (tmp_path / "conda-meta/bad.json").write_text("{")
    assert drop_tools.conda_dependents((tmp_path,)) == {
        "certifi [base]": ["requests"],
        "xz-tools [copo]": ["xz"],
    }


def test_mentioned_skips_own_state_and_dictionary_words_in_config(tmp_path: Path):
    words = tmp_path / "words"
    words.write_text("Counts\nmold\n")
    f = facts(
        words=dictionary(words),
        mentions={
            "joplin": ["~/.config/joplin-desktop/x.json", "~/.config/i3/config"],
            "counts": ["~/.config/systemd/user/a.slice"],
            "mold": ["~/src/x/PKGBUILD"],
        },
    )
    assert mentioned(["joplin"], f) == ("joplin", "~/.config/i3/config")
    assert mentioned(["counts"], f) is None
    assert mentioned(["mold"], f) == ("mold", "~/src/x/PKGBUILD")
    assert dictionary(tmp_path / "missing") == frozenset()


def test_pacman_build_dependency_and_launcher_lower_the_score():
    leaf = Item(name="meson", source="pacman", verdict="foss")
    pkg = Package("meson", installed=int(NOW - 400 * DAY), bins=["meson"])
    base = score(leaf, pkg, facts())[0]
    built = score(leaf, pkg, facts(build_for={"meson": ["a", "b", "c", "d"]}))
    assert built[0] < base and "building a, b, c …" in built[1]
    gui = Package("meson", installed=pkg.installed, bins=["meson"], desktops=["meson"])
    assert "menu launcher" in score(leaf, gui, facts())[1]


def test_caches_are_safe_and_manifest_edits_follow_the_project():
    assert (
        drop_other.score(other("nuget-cache", removeCommand="rm -rf x"), facts())[0] == drop_other.CACHE_FREE
    )
    refetched = drop_other.score(
        other("pub-cache", requiredBy=["~/src/a"], removeCommand="rm -rf x"), facts()
    )
    assert refetched[0] == drop_other.CACHE_REFETCHED and "~/src/a" in refetched[1]
    edit = {"requiredBy": ["~/src/a"], "removeCommand": "(cd ~/src/a && pnpm remove x)"}
    live = drop_other.score(other("npm-cache", **edit), facts(projects={"~/src/a": NOW - DAY}))
    dormant = drop_other.score(other("npm-cache", **edit), facts(projects={"~/src/a": NOW - 900 * DAY}))
    assert live[0] < dormant[0] and "last change" in dormant[1]
    assert drop_other.score(other("project-deps", requiredBy=["~/src/b"]), facts())[0] == 5
    assert drop_other.score(other("project-deps"), facts())[0] == drop_other.CACHE_REFETCHED


def test_a_cache_item_the_scan_keeps_has_no_command_and_is_not_safe():
    why = "kept, comes with the Android Gradle Plugin (drops 2 ~/src projects)"
    kept = other("maven-cache", removeCommand=None, removeVia=f"{why}: ~/src/a via x")
    got = drop_other.score(kept, facts())
    assert got == (drop_other.DEPENDENCY_LIMIT, f"no remove command: {why}")


def test_conda_core_and_dependents_are_pinned():
    assert drop_other.score(other("conda", "python [base]"), facts())[0] == 3
    needed = drop_other.score(
        other("conda", "certifi [base]"), facts(conda_needed={"certifi [base]": ["req"]})
    )
    assert needed[0] == 3 and "req" in needed[1]
    assert "not visible" in drop_other.score(other("conda", "zlib [base]"), facts())[1]


def test_tools_weigh_use_running_mentions_and_own():
    assert drop_other.score(other("desktop", dangling=True), facts())[0] == drop_other.DANGLING
    assert drop_other.score(other("pipx", requiredBy=["app"]), facts())[0] == drop_other.DEPENDENCY_LIMIT
    unused = drop_other.score(other("local-bin", "mytool"), facts())
    assert unused[0] > 80 and "no run seen" in unused[1]
    used = drop_other.score(
        other("local-bin", "mytool"), facts(uses={"mytool": Use(NOW - DAY, "zsh history")})
    )
    assert used[0] < 20
    assert (
        drop_other.score(other("cargo", "c"), facts(running={"cnt"}, tool_programs={"cargo:c": ["cnt"]}))[0]
        == 2
    )
    named = drop_other.score(other("uv-tool", "mcp-x"), facts(mentions={"mcp-x": ["~/.claude.json"]}))
    assert named[0] < unused[0] and "~/.claude.json" in named[1]
    assert drop_other.score(other("local-bin", "mytool", own=True), facts())[0] < unused[0]
    assert drop_other.score(other("pip-user", "lib"), facts())[1] == "its use is not visible"


def test_bracketed_names_and_toolchains():
    image = other("waydroid", "LineageOS (Waydroid)")
    used = drop_other.score(image, facts(uses={"waydroid": Use(NOW - 3 * DAY, "zsh history")}))
    assert "waydroid" in used[1]
    toolchain = other("toolchain", "python (pyenv)")
    assert not drop_other.score(toolchain, facts(running={"python"}))[1].startswith("running")


def test_a_cache_item_a_project_reaches_through_another_dependency_is_not_free():
    edit = "${EDITOR:-vi} +85 ~/src/app/build.gradle.kts; rm -rf ~/.gradle/x"
    item = other("maven-cache", removeCommand=edit, removeVia="~/src/app via a:b → a:logger")
    got, why = drop_other.score(item, facts(projects={"~/src/app": NOW - DAY}))
    assert got < 15
    assert why.startswith("~/src/app needs it")
    via = "stale: no ~/src project reaches it"
    stale = other("maven-cache", removeCommand="rm -rf ~/.gradle/x", removeVia=via)
    assert drop_other.score(stale, facts())[0] == drop_other.CACHE_FREE
