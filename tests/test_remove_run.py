"""foss_audit.remove_run: yes-flags, the pacman transaction and its fallback, per-item results."""

from __future__ import annotations

from foss_audit.remove_run import Removal, unattended


class Fake:
    """A runner: `fails` maps a command substring to its output; anything else succeeds."""

    def __init__(self, fails: dict[str, str] | None = None) -> None:
        self.ran: list[str] = []
        self.fails = dict(fails or {})

    def __call__(self, command: str) -> tuple[int, str]:
        self.ran.append(command)
        for needle, output in self.fails.items():
            if needle in command:
                return 1, output
        return 0, "ok"


def run(commands: dict[str, str | None], fake: Fake, ids: list[str] | None = None) -> dict[str, object]:
    done: list[bool] = []
    removal = Removal(runner=fake, on_done=lambda: done.append(True))
    assert removal.start(ids or list(commands), commands) is not None
    removal.wait()
    snap = removal.snapshot()
    assert snap is not None and done == [True]
    return snap


def test_unattended_answers_every_prompt_once():
    assert unattended("sudo pacman -Rns a b") == "sudo pacman -Rns --noconfirm a b"
    assert (
        unattended("PYTHONPATH=~/a pip uninstall --break-system-packages x")
        == "PYTHONPATH=~/a pip uninstall -y --break-system-packages x"
    )
    assert unattended("(cd ~/src/a && uv pip uninstall x)") == "(cd ~/src/a && uv pip uninstall x)"
    assert unattended("micromamba remove -p ~/env x") == "micromamba remove -y -p ~/env x"
    assert unattended("flatpak uninstall org.x") == "flatpak uninstall -y org.x"
    assert unattended("gem uninstall rake") == "gem uninstall -x rake"
    assert unattended("pipx uninstall mypy; rm -rf ~/x") == "pipx uninstall mypy; rm -rf ~/x"
    assert unattended(unattended("sudo pacman -Rns a") or "") == "sudo pacman -Rns --noconfirm a"


def test_steps_a_person_must_do_are_not_run():
    assert unattended("${EDITOR:-vi} +3 ~/src/a/build.gradle; rm -rf x") is None
    assert unattended("steam steam://uninstall/1") is None


def test_pacman_names_share_one_transaction_and_the_rest_run_one_by_one():
    fake = Fake()
    snap = run(
        {"pacman:a": "sudo pacman -Rns a", "pipx:m": "pipx uninstall m", "aur:b": "sudo pacman -Rns b"}, fake
    )
    assert fake.ran == ["sudo pacman -Rns --noconfirm a b", "pipx uninstall m"]
    results = snap["results"]
    assert isinstance(results, list)
    assert [(r["id"], r["ok"]) for r in results] == [("pacman:a", True), ("aur:b", True), ("pipx:m", True)]
    assert snap["running"] is False and snap["done"] == snap["total"] == 3 and snap["finishedAt"]


def results(removal: Removal) -> dict[str, tuple[bool, str]]:
    removal.wait()
    snap = removal.snapshot()
    assert snap is not None
    return {r["id"]: (r["ok"], r["output"]) for r in snap["results"]}


def test_a_refused_transaction_retries_each_name_in_rounds():
    ran: list[str] = []

    def runner(command: str) -> tuple[int, str]:
        ran.append(command)
        if command.endswith(" a b c"):
            return 1, "breaks dependency"
        if command.endswith(" a") and not any(r.endswith(" b") for r in ran):
            return 1, "a is required by b"  # until b is gone
        if command.endswith(" c"):
            return 1, "c is required by z"  # z is not in the selection
        return 0, "ok"

    commands: dict[str, str | None] = {f"pacman:{n}": f"sudo pacman -Rns {n}" for n in "abc"}
    removal = Removal(runner=runner)
    removal.start(list(commands), commands)
    got = results(removal)
    assert got == {
        "pacman:a": (True, "ok"),
        "pacman:b": (True, "ok"),
        "pacman:c": (False, "c is required by z"),
    }
    assert [r.rsplit(" ", 1)[1] for r in ran[1:]] == ["a", "b", "c", "a", "c", "c"]


def test_a_name_an_earlier_one_took_along_counts_as_removed():
    ran: list[str] = []

    def runner(command: str) -> tuple[int, str]:
        ran.append(command)
        if command.endswith(" b a"):
            return 1, "breaks"
        if command.endswith(" b"):
            return (1, "error: target not found: b") if len(ran) > 2 else (1, "b is required by a")
        return 0, "ok"

    commands: dict[str, str | None] = {"pacman:b": "sudo pacman -Rns b", "pacman:a": "sudo pacman -Rns a"}
    removal = Removal(runner=runner)
    removal.start(list(commands), commands)
    assert {k: v[0] for k, v in results(removal).items()} == {"pacman:a": True, "pacman:b": True}


def test_a_failure_never_stops_the_rest_and_unrunnable_items_are_reported():
    fake = Fake({"rm -rf ~/x": "permission denied"})
    commands: dict[str, str | None] = {
        "nuget-cache:x": "rm -rf ~/x",
        "maven-cache:k": None,
        "npm-cache:blank": "",
        "maven-cache:e": "${EDITOR:-vi} +1 ~/src/a/pom.xml",
        "pipx:m": "pipx uninstall m",
    }
    snap = run(commands, fake)
    got = {r["id"]: (r["ok"], r["output"]) for r in snap["results"]}  # type: ignore[union-attr]
    assert got == {
        "nuget-cache:x": (False, "permission denied"),
        "maven-cache:k": (False, "no remove command"),
        "npm-cache:blank": (False, "no remove command"),
        "maven-cache:e": (False, "needs a person: run it by hand"),
        "pipx:m": (True, "ok"),
    }
    assert fake.ran == ["rm -rf ~/x", "pipx uninstall m"]


def test_one_job_at_a_time_and_duplicate_ids_run_once():
    import threading

    gate = threading.Event()

    def slow(command: str) -> tuple[int, str]:
        assert gate.wait(5)
        return 0, command

    removal = Removal(runner=slow)
    assert removal.snapshot() is None
    first = removal.start(["pipx:m", "pipx:m"], {"pipx:m": "pipx uninstall m"})
    assert first is not None and first["total"] == 1 and first["running"] is True
    assert removal.start(["pipx:n"], {"pipx:n": "pipx uninstall n"}) is None
    gate.set()
    removal.wait()
    assert removal.start(["pipx:n"], {"pipx:n": "pipx uninstall n"}) is not None
    removal.wait()


def test_the_default_runner_is_looked_up_per_call(no_real_removal: list[str]):
    removal = Removal()
    removal.start(["pipx:m"], {"pipx:m": "pipx uninstall m"})
    assert results(removal) == {"pipx:m": (False, "not run in tests")}  # the suite's stand-in
    assert no_real_removal == ["pipx uninstall m"]
