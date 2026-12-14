"""drop_safety and its fact readers: local db parsing, history, live state, references, the score."""

from pathlib import Path

from foss_audit import drop_live, drop_refs, drop_safety, drop_usage
from foss_audit.drop_pacman_db import Package, closure, optional_for, parse_entry, read_local_db
from foss_audit.drop_safety import Facts, score
from foss_audit.drop_usage import Use
from foss_audit.model import Item

DAY = 86400.0
NOW = 1_800_000_000.0

DESC = """%NAME%
gimp

%INSTALLDATE%
1700000000

%GROUPS%
graphics

%DEPENDS%
gtk3>=3.0
babl

%OPTDEPENDS%
ghostscript: postscript support

%PROVIDES%
gimp-app=2.10
"""
FILES = """%FILES%
usr/
usr/bin/
usr/bin/gimp
usr/share/applications/org.gimp.GIMP.desktop
usr/lib/systemd/user/gimp-helper.service
usr/lib/libgimp.so.2
"""


def item(name: str = "gimp", **kw: object) -> Item:
    return Item(name=name, source="pacman", verdict="foss", **kw)  # type: ignore[arg-type]


def pkg(name: str = "gimp", **kw: object) -> Package:
    return Package(name=name, installed=int(NOW - 400 * DAY), **kw)  # type: ignore[arg-type]


def facts(**kw: object) -> Facts:
    base: dict[str, object] = {"packages": {}, "now": NOW, "history_start": NOW - 300 * DAY}
    base.update(kw)
    return Facts(**base)  # type: ignore[arg-type]


def test_parse_entry_reads_every_field():
    p = parse_entry(DESC, FILES)
    assert p is not None
    assert (p.name, p.installed, p.groups) == ("gimp", 1700000000, ["graphics"])
    assert p.depends == ["gtk3", "babl"] and p.optdepends == ["ghostscript"] and p.provides == ["gimp-app"]
    assert p.bins == ["gimp"] and p.desktops == ["org.gimp.GIMP"]
    assert p.units == ["gimp-helper.service"] and p.libs == ["/usr/lib/libgimp.so.2"]


def test_parse_entry_without_a_name_is_skipped():
    assert parse_entry("", "") is None


def test_read_local_db_skips_broken_entries(tmp_path: Path):
    good = tmp_path / "gimp-1"
    good.mkdir()
    (good / "desc").write_text(DESC)
    (good / "files").write_text(FILES)
    empty = tmp_path / "libklvanc-git-1"
    empty.mkdir()
    (empty / "desc").write_text("")
    (tmp_path / "ALPM_DB_VERSION").write_text("9")
    assert list(read_local_db(tmp_path)) == ["gimp"]


def test_closure_follows_provides_and_optional_for_maps_back():
    packages = {
        "base": Package("base", depends=["sh"]),
        "bash": Package("bash", provides=["sh"], optdepends=["bash-completion"]),
        "bash-completion": Package("bash-completion"),
        "gimp": Package("gimp"),
    }
    assert closure(["base"], packages) == {"base", "bash"}
    assert optional_for(packages) == {"bash-completion": ["bash"]}


def test_command_words_skips_wrappers_flags_and_assignments():
    words = drop_usage.command_words("sudo -E FOO=1 nice -n 5 gparted && timeout 5 htop | /usr/bin/rg x; ls")
    assert words == ["gparted", "htop", "rg", "ls"]


def test_zsh_history_keeps_the_latest_run_and_the_start(tmp_path: Path):
    hist = tmp_path / "h"
    hist.write_bytes(b": 100:0;gimp a.png\n: 300:0;sudo gimp\ncontinued line\n: 200:0;krita\n")
    uses, start = drop_usage.zsh_history(hist)
    assert start == 100.0
    assert uses["gimp"].when == 300.0 and uses["krita"].when == 200.0


def test_recently_used_reads_the_exec_word(tmp_path: Path):
    xbel = tmp_path / "r.xbel"
    xbel.write_text(
        '<bookmark:application name="GIMP" exec="&apos;gimp-2.10 %u&apos;" '
        'modified="2026-01-02T03:04:05Z" count="1"/>'
    )
    assert "gimp-2.10" in drop_usage.recently_used(xbel)


def test_state_dirs_and_newest_mtime(tmp_path: Path):
    app = tmp_path / ".config" / "GIMP" / "2.10"
    app.mkdir(parents=True)
    (tmp_path / ".gimp").mkdir()
    (tmp_path / ".cache").mkdir(exist_ok=True)
    found = drop_usage.state_dirs(tmp_path)
    assert {p.name for p in found["gimp"]} == {"GIMP", ".gimp"}
    assert "cache" not in found
    assert drop_usage.newest_mtime(tmp_path / ".config" / "GIMP") >= app.stat().st_mtime


def test_program_names_sees_through_interpreters():
    assert drop_live.program_names(["/usr/bin/python3", "-O", "/usr/bin/terminator"]) == {
        "python3",
        "terminator",
    }
    assert drop_live.program_names(["i3bar", "--bar_id=bar-0"]) == {"i3bar"}
    assert drop_live.program_names([]) == set()


def test_enabled_units_normalises_templates(tmp_path: Path):
    wants = tmp_path / "multi-user.target.wants"
    wants.mkdir()
    (wants / "getty@tty1.service").symlink_to("/usr/lib/systemd/system/getty@.service")
    assert drop_live.enabled_units((tmp_path,)) >= {"getty@.service"}


def test_mentions_skip_binary_big_backup_and_profile_files(tmp_path: Path):
    (tmp_path / "i3.conf").write_text("exec terminator")
    (tmp_path / "old.bak").write_text("exec feh")
    (tmp_path / "blob").write_bytes(b"\0gparted")
    profile = tmp_path / "Slack"
    profile.mkdir()
    (profile / "Cookies").write_text("")
    (profile / "x.json").write_text("discord")
    found = drop_refs.mentions(drop_refs._files(tmp_path, 3, None))
    assert "terminator" in found
    assert not {"feh", "gparted", "discord"} & set(found)


def test_blockers_pin_the_score_low():
    f = facts(essential={"glibc"}, running={"gimp"}, enabled={"gimp-helper.service"})
    assert score(item(requiredBy=["a"]), pkg(), f)[0] == 3
    assert score(item("glibc"), pkg("glibc"), f)[0] == 0
    assert score(item(), pkg(bins=["gimp"]), f)[1].startswith("running now")
    assert score(item(), pkg(libs=["/usr/lib/x.so"]), facts(mapped={"/usr/lib/x.so"}))[0] == 4
    assert score(item(), pkg(units=["gimp-helper.service"]), facts(enabled={"gimp-helper.service"}))[0] == 3


def test_an_unused_old_leaf_scores_high_and_use_lowers_it():
    unused = score(item(), pkg(bins=["gimp"]), facts())
    assert 80 <= unused[0] <= 90 and "no run seen since" in unused[1]
    recent = score(item(), pkg(bins=["gimp"]), facts(uses={"gimp": Use(NOW - 2 * DAY, "zsh history")}))
    old = score(item(), pkg(bins=["gimp"]), facts(uses={"gimp": Use(NOW - 400 * DAY, "zsh history")}))
    assert recent[0] < old[0] < unused[0]
    assert "gimp, zsh history" in recent[1]


def test_each_soft_signal_lowers_the_score():
    base = score(item(), pkg(bins=["gimp"]), facts())[0]
    assert score(item(), pkg(bins=["gimp"]), facts(mentions={"gimp": ["~/.config/i3/config"]}))[0] < base
    assert score(item(), pkg(bins=["gimp"]), facts(optional={"gimp": ["x"]}))[0] < base
    assert score(item(), pkg(bins=["gimp"]), facts(toolchain={"gimp"}))[0] < base
    assert score(item(own=True), pkg(bins=["gimp"]), facts())[0] < base
    fresh = Package("gimp", installed=int(NOW - 2 * DAY), bins=["gimp"])
    assert score(item(), fresh, facts())[0] < base
    library = score(item(), pkg(), facts())
    assert library[0] < base and "not visible" in library[1]


def test_a_common_word_program_is_not_a_mention():
    f = facts(mentions={"import": ["~/src/x.sh"]})
    assert "named" not in score(item("imagemagick"), pkg("imagemagick", bins=["import"]), f)[1]


def test_state_dir_counts_as_use(tmp_path: Path):
    state = tmp_path / "gimp"
    state.mkdir()
    reason = score(
        item(), pkg(bins=["gimp"]), facts(state={"gimp": [str(state)]}, now=state.stat().st_mtime)
    )[1]
    assert "last used" in reason


def test_apply_scores_every_source_but_unknown_pacman_names():
    items = [item(), Item(name="gimp", source="pip-user", verdict="foss"), item("gone")]
    drop_safety.apply(items, facts(packages={"gimp": pkg(bins=["gimp"])}))
    assert items[0].dropSafety is not None and items[0].dropSafety >= 80
    assert items[1].dropSafety is not None and items[2].dropSafety is None
    assert items[0].to_json()["dropReason"].startswith("no run seen")
