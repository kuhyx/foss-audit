"""Steam manifests (Subscriber Agreement, EULAs, root LICENSE files, bundled parts) and compat tools."""

from __future__ import annotations

from pathlib import Path

import pytest
from vdf_builder import Builder, eula_app

from foss_audit import scan_steam, steam_appinfo

MIT = "Permission is hereby granted, free of charge, to any person...\n"
BSD = "Copyright Valve. All rights reserved.\nRedistribution and use in source and binary forms\n"


def acf(appid: str, name: str, installdir: str | None) -> str:
    install = f'\t"installdir"\t\t"{installdir}"\n' if installdir else ""
    return f'"AppState"\n{{\n\t"appid"\t\t"{appid}"\n\t"name"\t\t"{name}"\n\t"buildid"\t\t"42"\n{install}}}\n'


@pytest.fixture
def steam(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(scan_steam, "STEAM_APPS", tmp_path)
    monkeypatch.setattr(steam_appinfo, "APPINFO", tmp_path / "appinfo.vdf")
    monkeypatch.setattr(scan_steam, "COMPAT_TOOLS", tmp_path / "compatibilitytools.d")
    monkeypatch.setattr(scan_steam, "CLIENT_DIRS", (tmp_path / "client-root", tmp_path / "dot-steam"))
    monkeypatch.setattr(scan_steam, "PACMAN_DB", tmp_path / "no-pacman")
    return tmp_path


def test_licenses_eula_and_bundled_parts(steam: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scan_steam, "steam_client", lambda: True)
    (steam / "appmanifest_7.acf").write_text(acf("7", "Game", "Game"))
    (steam / "appmanifest_8.acf").write_text(acf("8", "Proton", "Proton"))
    (steam / "appmanifest_9.acf").write_text(acf("9", "Gone", "Gone"))
    (steam / "appmanifest_1.acf").write_text("garbage")
    url = "https://store.steampowered.com//eula/7_eula_0"
    (steam / "appinfo.vdf").write_bytes(Builder().file({7: eula_app(7, ("Game EULA", url))}))
    game = steam / "common/Game"
    (game / "licenses/sub").mkdir(parents=True)
    (game / "licenses/allegro.txt").write_text(BSD)
    (game / "licenses/fonts.txt").write_text("Fonts under the SIL Open Font License")
    (game / "licenses/icons.txt").write_text("Icons licensed under CC BY 4.0.")
    (game / "licenses/blob.txt").write_text("Proprietary. All rights reserved.")
    (game / "data").mkdir()
    proton = steam / "common/Proton"
    proton.mkdir(parents=True)
    (proton / "LICENSE").write_text(BSD + "Wine: Mozilla Public License\n")
    (proton / "LICENSE.OFL").write_text("SIL Open Font License\n" + MIT)
    (proton / "LICENSE.custom").write_text("Do what you like\n")
    (proton / "licenses").mkdir()
    (proton / "files").mkdir()
    by = {i.name: i for i in scan_steam.scan_steam()}
    assert set(by) == {"Game", "Proton", "Gone", "appmanifest_1"}
    g = by["Game"]
    assert (g.version, g.verdict, g.removeCommand) == ("42", "nonfree", "steam steam://uninstall/7")
    assert g.license == "LicenseRef-Steam-Subscriber-Agreement LicenseRef-EULA-7"
    assert g.note == (
        "EULA: Game EULA <https://store.steampowered.com/eula/7_eula_0>; bundled components: "
        "BSD: allegro; OFL-1.1: fonts; not free: blob; other free: icons"
    )
    assert by["Proton"].license == "LicenseRef-Steam-Subscriber-Agreement BSD OFL-1.1"
    assert by["Proton"].note == ""
    assert (by["Gone"].license, by["Gone"].note) == ("LicenseRef-Steam-Subscriber-Agreement", "")
    assert by["appmanifest_1"].license == "LicenseRef-Steam-Subscriber-Agreement"


def test_without_the_client_remove_deletes_what_its_uninstall_would(
    steam: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scan_steam.shutil, "which", lambda _: None)
    (steam / "appmanifest_7.acf").write_text(acf("7", "Game", "My Game"))
    (steam / "appmanifest_7.acf.bak").write_text("")
    (steam / "appmanifest_8.acf").write_text(acf("8", "Bare", None))
    (steam / "appmanifest_x.acf").write_text("garbage")
    for sub in ("common/My Game", "compatdata/7", "shadercache/7", "workshop/content/7"):
        (steam / sub).mkdir(parents=True)
    (steam / "workshop/appworkshop_7.acf").write_text("")
    by = {i.name: i.removeCommand for i in scan_steam.scan_steam()}
    assert by["Game"] == (
        f"rm -rf {steam}/appmanifest_7.acf {steam}/appmanifest_7.acf.bak '{steam}/common/My Game' "
        f"{steam}/compatdata/7 {steam}/shadercache/7 {steam}/workshop/content/7 "
        f"{steam}/workshop/appworkshop_7.acf"
    )
    assert by["Bare"] == f"rm -rf {steam}/appmanifest_8.acf"
    assert by["appmanifest_x"] == f"rm -rf {steam}/appmanifest_x.acf"


def test_steam_client_is_looked_up_on_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scan_steam.shutil, "which", lambda name: f"/usr/bin/{name}")
    assert scan_steam.steam_client()


def test_no_manifests_skips_the_cache(steam: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(_: set[int]) -> None:
        raise AssertionError("cache read without apps")

    monkeypatch.setattr(scan_steam, "eulas_for", boom)
    assert scan_steam.scan_steam() == []


def test_compat_tools_are_steam_items(steam: Path) -> None:
    tools = steam / "compatibilitytools.d"
    (tools / "GE-Proton11-7/licenses").mkdir(parents=True)
    (tools / "GE-Proton11-7/LICENSE").write_text(BSD)
    (tools / "GE-Proton11-7/LICENSE.OFL").write_text("SIL Open Font License\n")
    (tools / "GE-Proton11-7/licenses/fonts.txt").write_text("Fonts under the SIL Open Font License")
    (tools / "GE-Proton11-7/version").write_text("1762000000 GE-Proton11-7\n")
    (tools / "proton-cachyos-native").mkdir()
    (tools / "proton-cachyos-native/version").write_text("cachyos-11.0-20261015-native\n")
    (tools / "bare").mkdir()
    (tools / "stray.txt").write_text("x")
    by = {i.id: i for i in scan_steam.scan_steam()}
    assert sorted(by) == ["steam:GE-Proton11-7", "steam:bare", "steam:proton-cachyos-native"]
    ge = by["steam:GE-Proton11-7"]
    assert (ge.verdict, ge.license, ge.version) == ("foss", "BSD OFL-1.1", "GE-Proton11-7")
    assert ge.reason == "Steam compatibility tool; LICENSE files: BSD, OFL-1.1"
    assert ge.note == "bundled components: OFL-1.1: fonts"
    assert ge.removeCommand == f"rm -rf {tools / 'GE-Proton11-7'}"
    cachy = by["steam:proton-cachyos-native"]
    assert (cachy.verdict, cachy.license, cachy.version) == ("nonfree", "", "cachyos-11.0-20261015-native")
    assert cachy.reason == "Steam compatibility tool; no license file shipped (proprietary unless curated)"
    assert (by["steam:bare"].version, by["steam:bare"].url) == (None, None)


def test_bak_manifest_client_and_orphan_workshop(steam: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scan_steam, "steam_client", lambda: False)
    (steam / "appmanifest_5.acf.bak").write_text(acf("5", "Half Gone", None))
    (steam / "appmanifest_6.acf").write_text(acf("6", "Kept", None))
    (steam / "appmanifest_6.acf.bak").write_text(acf("6", "Kept", None))
    (steam / "workshop/content/6").mkdir(parents=True)
    (steam / "workshop/content/77").mkdir()
    (steam / "workshop/content/notes.txt").write_text("")
    (steam / "workshop/appworkshop_77.acf").write_text("")
    (steam / "workshop/content/88").mkdir()
    (steam / "dot-steam").symlink_to(steam / "missing")
    items = {i.name: i for i in scan_steam.scan_steam()}
    assert items["Half Gone"].note == "manifest only as .acf.bak (its .acf is gone)"
    assert items["Half Gone"].removeCommand == f"rm -rf {steam}/appmanifest_5.acf.bak"
    assert "acf.bak" not in items["Kept"].note
    assert items["workshop content 77"].removeCommand == (
        f"rm -rf {steam}/workshop/content/77 {steam}/workshop/appworkshop_77.acf"
    )
    assert items["workshop content 88"].verdict == "nonfree"
    assert "workshop content 6" not in items
    client = items["steam"]
    assert (client.verdict, client.license, client.removeCommand) == (
        "nonfree",
        scan_steam.SSA,
        f"rm -rf {steam}/dot-steam",
    )
    assert len(items) == 5


def test_client_version_is_the_newest_package_manifest(steam: Path) -> None:
    package = steam / "client-root/package"
    package.mkdir(parents=True)
    (package / "steam_client_ubuntu12.manifest").write_text('"ubuntu12"\n{\n\t"version"\t\t"1792618285"\n}\n')
    (package / "steam_client_steamrt64.manifest").write_text(
        '"steamrt64"\n{\n\t"version"\t\t"1797451042"\n}\n'
    )
    (package / "steam_client_broken.manifest").write_text("garbage")
    assert scan_steam.client_item()[0].version == "1797451042"


def test_client_without_package_manifests_has_no_version(steam: Path) -> None:
    (steam / "client-root").mkdir()
    assert scan_steam.client_item()[0].version is None


def test_client_with_only_the_symlink_farm_left_says_so(steam: Path) -> None:
    (steam / "dot-steam").mkdir()
    (client,) = scan_steam.client_item()
    assert client.version == scan_steam.LINKS_ONLY
    assert client.removeCommand == f"rm -rf {steam / 'dot-steam'}"


def test_no_client_tree(steam: Path) -> None:
    assert scan_steam.client_item() == []


def test_placeholder_after_uninstall_is_not_an_item(steam: Path) -> None:
    """Steam rewrites a 0-byte StateFlags-1026 manifest after uninstall; a running download still counts."""

    def state(appid: str, name: str, flags: str, size: str, got: str = "0") -> str:
        extra = f'\t"StateFlags"\t\t"{flags}"\n\t"SizeOnDisk"\t\t"{size}"\n\t"BytesDownloaded"\t\t"{got}"\n'
        return acf(appid, name, name).replace("}\n", extra + "}\n")

    (steam / "appmanifest_1.acf").write_text(state("1", "Uninstalled", "1026", "0"))
    (steam / "appmanifest_2.acf").write_text(state("2", "Installed", "4", "5"))
    (steam / "appmanifest_3.acf").write_text(state("3", "Downloading", "1026", "0", "99"))
    (steam / "appmanifest_4.acf").write_text(state("4", "Queued", "1026", "0"))
    (steam / "downloading" / "4").mkdir(parents=True)
    names = {i.name for i in scan_steam.scan_steam()}
    assert names == {"Installed", "Downloading", "Queued"}


def test_client_has_one_row_while_pacman_has_it(steam: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (steam / "client-root").mkdir()
    db = steam / "pacman"
    (db / "steam-native-runtime-1-1").mkdir(parents=True)
    monkeypatch.setattr(scan_steam, "PACMAN_DB", db)
    assert [i.name for i in scan_steam.client_item()] == ["steam"]
    (db / "steam-1.0.0.87-3").mkdir()
    assert scan_steam.client_item() == []
