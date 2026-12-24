"""`make redeploy`: the preflight, the order of the steps, where it stops and what it then says.

The commands it runs have their own tests; here they are stand-ins that print what theirs print.
Git is real, on a throwaway repo and origin, and the tunnel code runs against a stub `tailscale`.
test_redeploy_integration.py runs the real commands against a warehouse.
"""

import csv
import io
import os
import re
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from gcwrapped import consent_coverage, docker, real_ingest
from gcwrapped.config import get_database_settings
from gcwrapped.ledger import REAL_DATABASE
from gcwrapped.serve import commands, links, redeploy, usage
from tailscale_stub import FakeTailscale

REPO = Path(__file__).resolve().parents[1]
SENTINEL = "SENTINELNAME said SENTINELTEXT"
END = datetime(2026, 2, 1, 3, 4, 5, tzinfo=UTC)
END_TEXT = "2026-02-01T03:04:05Z"


def _git(directory: Path, *arguments: str) -> None:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(
        ["git", "-C", str(directory), *identity, *arguments], check=True, capture_output=True
    )


class World:
    """Everything outside the redeploy, and a record of what it was asked to do."""

    def __init__(self, tmp_path: Path, tailscale: FakeTailscale) -> None:
        self.tmp = tmp_path
        self.tailscale = tailscale
        self.calls: list[str] = []
        self.consent = {"consent local": 0, "consent blank": 0, "missing": 0}
        self.fail = ""  # the step whose command fails
        self.fail_after_up = False  # go-live fails after it has replaced the container
        self.member_used_a_link = False
        self.window: usage.Window | None = usage.Window(END, END, False)
        self.working = 3
        self.pages = "ok"
        self.serving = True
        self.container = "old"
        self.answers: list[str] = []

        self.origin = tmp_path / "origin"
        self.checkout = tmp_path / "checkout"
        self.origin.mkdir()
        _git(self.origin, "init", "--quiet", "--bare", "--initial-branch=main")
        _git(tmp_path, "clone", "--quiet", str(self.origin), str(self.checkout))
        _git(self.checkout, "commit", "--quiet", "--allow-empty", "-m", "first")
        _git(self.checkout, "push", "--quiet", "origin", "main")

        (tmp_path / "logs").mkdir()
        (tmp_path / "labels").mkdir()
        self.env_file = tmp_path / "live.env"
        self.env(
            COMPOSE_PROJECT_NAME="gcw-synthetic-realtest",
            POSTGRES_HOST_PORT="5544",
            DASHBOARD_PORT="8599",
            GCW_DB_NAME="gcw_ci",
            GCW_THREAD_ALLOWLIST="111,222",
            GCW_LOG_DIR=str(tmp_path / "logs"),
        )

    def env(self, **values: str) -> None:
        lines = self.env_file.read_text().splitlines() if self.env_file.exists() else []
        current = dict(line.split("=", 1) for line in lines)
        current.update(values)
        self.env_file.write_text("".join(f"{k}={v}\n" for k, v in current.items()))

    # --- the commands, as stand-ins ---------------------------------------------------------------

    def coverage(self, start_db: Callable[[], None] | None = None) -> int:
        self.calls.append("consent-coverage")
        if self.fail == "consent-coverage":
            print(f"consent-coverage: failed at warehouse (RuntimeError)\n{SENTINEL}")
            return 1
        print(SENTINEL)
        print("consent yes: 4")
        print(f"consent local: {self.consent['consent local']}")
        print(f"consent blank: {self.consent['consent blank']}")
        print(f"senders in the warehouse missing from the ledger: {self.consent['missing']}")
        print("consent-coverage: ok")
        return 0

    def ingest(self, env_file: str, *, show: Callable[[str], None]) -> int:
        self.calls.append("ingest")
        for line in ("== step: e2e ==", SENTINEL, f"rows inserted: 7 {SENTINEL}"):
            show(line)
        if self.fail == "ingest":
            show("real-ingest: failed at e2e; full log in GCW_LOG_DIR")
            return 2
        show("rows inserted: 7")
        show("real-ingest: ok")
        return 0

    def reset_window(self, synthetic: bool = False) -> int:
        self.calls.append("reset-window")
        if self.fail == "reset-window":
            print("reset-window: refused: GCW_OWNER_MEMBER matches no member")
            return 1
        if self.member_used_a_link:
            print(f"usage rows of members: 2\nreset-window: refused: {commands.MEMBERS_USED}")
            return 1
        print(f"{SENTINEL}\nwindow: reset\nreset-window: ok")
        return 0

    def go_live(self, synthetic: bool = False, use_tunnel: bool = True) -> int:
        self.calls.append("go-live")
        print(SENTINEL)
        if self.fail == "go-live" and not self.fail_after_up:
            print("go-live: failed at build (CalledProcessError)")
            return 1
        self.container, self.serving = "new", True
        if use_tunnel:
            self.tailscale.published(self.tailscale.funnel(8602))
        if self.fail == "go-live":
            print("go-live: failed at page check (RuntimeError)")
            return 1
        print("serve-up: ok\ngo-live: ok")
        return 0

    def compose(self, *arguments: str, env: dict[str, str] | None = None) -> str:
        if arguments[0] == "exec":
            return f"{self.pages}\n"
        if "-q" in arguments:
            return f"{self.container}\n" if self.serving else ""
        return "serve\n" if self.serving else ""

    def status(self, url: str) -> tuple[int, datetime | None]:
        if self.fail == "check":
            raise RuntimeError(SENTINEL)
        return self.working, None

    # --- running it -------------------------------------------------------------------------------

    def run(self, **arguments: object) -> int:
        return redeploy.run(**arguments)  # type: ignore[arg-type]

    def input(self, prompt: str) -> str:
        print(prompt, end="")
        answer = self.answers.pop(0)  # an unexpected question is an IndexError, so a failure
        print(answer)
        return answer


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    stub = tmp_path / "tailscale-bin"
    stub.mkdir()
    tailscale = FakeTailscale(stub)
    tailscale.published(tailscale.funnel(8602))
    monkeypatch.setenv("PATH", f"{stub}{os.pathsep}{os.environ['PATH']}")
    fake = World(tmp_path, tailscale)
    for name, value in {
        "ENV_FILE": str(fake.env_file),
        "GCW_DB_NAME": "gcw_ci",
        "POSTGRES_USER": "gcw",
        "POSTGRES_PASSWORD": "not-used",
        "DATABASE_URL": "",
        "GCW_SERVE_PORT": "8602",
        "GCW_INVITE_FILE": str(tmp_path / "invites.csv"),
        "GCW_PUBLIC_URL": "",
        "GCW_OWNER_MEMBER": "0" * 32,
        "GCW_LABEL_DIR": str(tmp_path / "labels"),
    }.items():
        monkeypatch.setenv(name, value)
    get_database_settings.cache_clear()
    monkeypatch.setattr(redeploy, "GIT_ROOT", fake.checkout)
    monkeypatch.setattr(redeploy, "_docker_free_bytes", lambda: 10**12)
    monkeypatch.setattr(docker, "require_docker", lambda: None)
    monkeypatch.setattr(consent_coverage, "run", fake.coverage)
    monkeypatch.setattr(real_ingest, "run", fake.ingest)
    monkeypatch.setattr(commands, "run_reset_window", fake.reset_window)
    monkeypatch.setattr(commands, "run_go_live", fake.go_live)
    monkeypatch.setattr(commands, "_compose", fake.compose)
    monkeypatch.setattr(links, "status", fake.status)
    monkeypatch.setattr(usage, "window", lambda url: fake.window)
    monkeypatch.setattr("builtins.input", fake.input)
    return fake


def _lines(capsys: pytest.CaptureFixture[str]) -> list[str]:
    return capsys.readouterr().out.splitlines()


def _continue(world: World, step: str) -> str:
    return f"continue: make redeploy ENV_FILE={world.env_file} FROM={step}"


# --- the order ------------------------------------------------------------------------------------


def test_the_steps_run_in_order_and_end_in_a_summary(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    assert world.run() == 0
    assert world.calls == ["consent-coverage", "ingest", "reset-window", "go-live"]
    lines = _lines(capsys)
    assert [x for x in lines if x.startswith("step ")] == [
        f"step {n} of 5: {name}" for n, name in enumerate(redeploy.STEPS, start=1)
    ]
    assert lines[-8:] == [
        "summary:",
        "rows inserted: 7",
        "links working: 3",
        f"window: new, ends {END_TEXT}",
        "pages: ok",
        "public: new pages",
        lines[-2],
        "redeploy: ok",
    ]
    assert re.fullmatch(r"redeploy seconds: \d+\.\d{2}", lines[-2])
    assert lines[lines.index("step 5 of 5: check") + 1 :][:4] == [
        "check: window open",
        "check: links working 3",
        "check: pages ok",
        "check: tunnel up",
    ]


# --- stopping -------------------------------------------------------------------------------------


_OLD = ["public: old pages"]
_NEW_DATA = [*_OLD, "public: the old pages already read the new data"]
_SOME_DATA = [*_OLD, "public: the old pages may already read some of the new data"]


@pytest.mark.parametrize(
    ("step", "ran", "public"),
    [
        ("consent-coverage", 1, _OLD),
        ("ingest", 2, _SOME_DATA),
        ("reset-window", 3, _NEW_DATA),
        ("go-live", 4, _NEW_DATA),
        ("check", 4, ["public: new pages"]),
    ],
)
def test_a_failed_step_stops_the_run_and_says_what_is_public(
    world: World, capsys: pytest.CaptureFixture[str], step: str, ran: int, public: list[str]
) -> None:
    world.fail = step
    assert world.run() == 1
    assert world.calls == ["consent-coverage", "ingest", "reset-window", "go-live"][:ran]
    number = redeploy.STEPS.index(step) + 1
    detail = " (RuntimeError)" if step == "check" else ""
    lines = _lines(capsys)
    assert lines[-len(public) - 2 :] == [
        f"redeploy: failed at step {number} of 5: {step}{detail}",
        *public,
        _continue(world, step),
    ]
    assert "redeploy: ok" not in lines


def test_go_live_failing_after_it_replaced_the_container_leaves_new_pages(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.fail, world.fail_after_up, world.pages = "go-live", True, "failed"
    assert world.run() == 1
    assert _lines(capsys)[-3:] == [
        "public: new pages",
        "public: those pages do not load right now",
        _continue(world, "go-live"),
    ]


@pytest.mark.parametrize("why", ["funnel off", "serve down"])
def test_nothing_is_public_without_both_the_funnel_and_the_container(
    world: World, capsys: pytest.CaptureFixture[str], why: str
) -> None:
    world.fail = "ingest"
    if why == "funnel off":
        world.tailscale.published(None)
    else:
        world.serving = False
    assert world.run() == 1
    assert _lines(capsys)[-2:] == ["public: nothing", _continue(world, "ingest")]


@pytest.mark.parametrize(
    ("change", "resume"),
    [
        ({"window": None}, "go-live"),
        ({"window": usage.Window(END, END, True)}, "reset-window"),
        ({"working": 0}, "go-live"),
        ({"pages": "failed"}, "go-live"),
    ],
)
def test_the_last_check_fails_on_a_result_that_would_not_serve(
    world: World,
    capsys: pytest.CaptureFixture[str],
    change: dict[str, object],
    resume: str,
) -> None:
    vars(world).update(change)
    assert world.run() == 1
    lines = _lines(capsys)
    assert "redeploy: failed at step 5 of 5: check" in lines
    assert lines[-1] == _continue(world, resume)


def test_from_runs_the_later_steps_only_after_the_same_checks(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    assert world.run(start="go-live") == 0
    assert world.calls == ["go-live"]
    lines = _lines(capsys)
    assert "step 4 of 5: go-live" in lines and "step 1 of 5: consent-coverage" not in lines
    assert f"window: open, ends {END_TEXT}" in lines  # reset-window did not run, so not "new"

    (world.checkout / "stray").write_text("x")
    assert world.run(start="check") == 1
    assert f"preflight: {redeploy.DIRTY}" in _lines(capsys)


def test_an_unknown_from_is_refused(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    assert world.run(start=SENTINEL) == 1
    lines = _lines(capsys)
    assert f"preflight: {redeploy.BAD_FROM}" in lines
    assert world.calls == [] and "SENTINEL" not in "".join(lines)


def test_interrupting_a_step_still_says_where_things_stand(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def interrupted(env_file: str, *, show: Callable[[str], None]) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr(real_ingest, "run", interrupted)
    assert world.run() == 130
    assert _lines(capsys)[-4:] == [
        "redeploy: interrupted at step 2 of 5: ingest",
        *_SOME_DATA,
        _continue(world, "ingest"),
    ]


# --- what it asks ---------------------------------------------------------------------------------


@pytest.mark.parametrize("who", ["consent local", "consent blank", "missing"])
@pytest.mark.parametrize("answer", ["y", "n"])
def test_senders_the_pages_will_not_name_are_counted_and_asked_about(
    world: World, capsys: pytest.CaptureFixture[str], who: str, answer: str
) -> None:
    world.consent[who], world.answers = 2, [answer]
    assert world.run() == (0 if answer == "y" else 1)
    local, silent = (2, 0) if who == "consent local" else (0, 2)
    lines = _lines(capsys)
    said = f"consent: answered local {local}, no answer {silent}; "
    assert any(line.startswith(said) for line in lines)
    assert f"Continue? [y/N] {answer}" in lines
    if answer == "n":
        assert world.calls == ["consent-coverage"]
        assert "redeploy: stopped at step 1 of 5: consent-coverage (answered no)" in lines
        assert lines[-1] == _continue(world, "consent-coverage")


@pytest.mark.parametrize("over", [False, True])
def test_a_friend_who_opened_a_link_keeps_the_old_window_if_the_owner_agrees(
    world: World, capsys: pytest.CaptureFixture[str], over: bool
) -> None:
    world.member_used_a_link, world.answers = True, ["yes"]
    world.window = usage.Window(END, END, over)
    assert world.run() == 0
    assert world.calls[-1] == "go-live"
    lines = _lines(capsys)
    asked = (
        f"window: the old one ended {END_TEXT}; page loads are no longer counted"
        if over
        else f"window: the old one is still open until {END_TEXT}"
    )
    assert lines.index(asked) < lines.index("Continue? [y/N] yes")
    assert (
        f"window: the old one is over since {END_TEXT}; page loads are not counted"
        if over
        else f"window: the old one runs on, ends {END_TEXT}"
    ) in lines


def test_a_friend_who_opened_a_link_and_a_no_stops_before_go_live(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.member_used_a_link, world.answers = True, [""]
    assert world.run() == 1
    assert "go-live" not in world.calls
    lines = _lines(capsys)
    assert "redeploy: stopped at step 3 of 5: reset-window (answered no)" in lines
    assert lines[-1] == _continue(world, "reset-window")


def test_nobody_at_the_keyboard_means_no(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def closed(prompt: str) -> str:
        raise EOFError

    monkeypatch.setattr("builtins.input", closed)
    world.consent["consent blank"] = 1
    assert world.run() == 1
    assert world.calls == ["consent-coverage"]


# --- the preflight --------------------------------------------------------------------------------


def _refused(world: World, capsys: pytest.CaptureFixture[str]) -> list[str]:
    """The problems of a run that must stop before its first step."""
    assert world.run() == 1
    lines = _lines(capsys)
    assert world.calls == []
    assert not [x for x in lines if x.startswith("step ")]
    assert lines[-1] == "redeploy: refused: nothing was started or changed"
    return [x.removeprefix("preflight: ") for x in lines if x.startswith("preflight: ")]


@pytest.mark.parametrize("state", ["changed", "untracked", "branch", "detached", "behind", "ahead"])
def test_a_checkout_that_is_not_main_as_origin_has_it_is_refused(
    world: World, capsys: pytest.CaptureFixture[str], state: str
) -> None:
    checkout = world.checkout
    expected = redeploy.DIRTY
    if state == "changed":
        (checkout / "kept").write_text("1")
        _git(checkout, "add", "kept")
        _git(checkout, "commit", "--quiet", "-m", "kept")
        _git(checkout, "push", "--quiet", "origin", "main")
        (checkout / "kept").write_text("2")
    elif state == "untracked":
        (checkout / "stray").write_text("x")
    elif state == "branch":
        _git(checkout, "switch", "--quiet", "-c", "side")
        expected = redeploy.NOT_MAIN
    elif state == "detached":
        _git(checkout, "switch", "--quiet", "--detach")
        expected = redeploy.NOT_MAIN
    elif state == "behind":
        other = world.tmp / "other"
        _git(world.tmp, "clone", "--quiet", str(world.origin), str(other))
        _git(other, "commit", "--quiet", "--allow-empty", "-m", "newer")
        _git(other, "push", "--quiet", "origin", "main")
        expected = redeploy.BEHIND
    else:
        _git(checkout, "commit", "--quiet", "--allow-empty", "-m", "local")
        expected = redeploy.AHEAD
    assert _refused(world, capsys) == [expected]


@pytest.mark.parametrize("answer", ["y", "n"])
def test_an_unreachable_origin_is_said_and_asked_about(
    world: World, capsys: pytest.CaptureFixture[str], answer: str
) -> None:
    _git(world.checkout, "remote", "set-url", "origin", str(world.tmp / "gone"))
    world.answers = [answer]
    assert world.run() == (0 if answer == "y" else 1)
    lines = _lines(capsys)
    assert redeploy.NO_ORIGIN in lines
    assert bool(world.calls) == (answer == "y")


def test_a_changed_port_is_refused_while_the_funnel_serves_the_old_one(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.tailscale.published(world.tailscale.funnel(8700))
    assert _refused(world, capsys) == [
        "the public HTTPS address already serves something else",
        redeploy.OTHER_PORT_HINT,
    ]
    assert world.tailscale.changes() == []


def test_real_data_on_the_dev_port_is_refused(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GCW_DB_NAME", REAL_DATABASE)
    monkeypatch.setenv("GCW_SERVE_PORT", "8601")
    get_database_settings.cache_clear()
    world.env(GCW_DB_NAME=REAL_DATABASE)
    assert commands.SHARED_PORT in _refused(world, capsys)


def test_every_problem_is_listed_at_once(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def stopped() -> None:
        raise docker.DockerUnavailableError

    (world.checkout / "stray").write_text("x")
    (world.tmp / "invites.csv").write_text(f"{SENTINEL}\n")
    world.tailscale.state("Stopped", "")
    monkeypatch.setattr(docker, "require_docker", stopped)
    monkeypatch.setattr(redeploy, "_docker_free_bytes", lambda: 10**9)
    monkeypatch.setenv("GCW_OWNER_MEMBER", "")
    monkeypatch.setenv("GCW_LABEL_DIR", "")
    world.env(GCW_LOG_DIR=str(world.tmp / "missing"))
    assert _refused(world, capsys) == [
        "GCW_LOG_DIR does not exist or is not a directory",
        redeploy.DIRTY,
        redeploy.NO_DOCKER,
        redeploy.NO_DISK,
        "tailscale is not running or not logged in",
        redeploy.BAD_INVITE_FILES,
        redeploy.NO_OWNER,
        "GCW_LABEL_DIR must name an existing directory outside the repository",
    ]


@pytest.mark.parametrize("name", ["", ".env", "no-such.env"])
def test_without_an_env_file_of_its_own_only_that_and_the_machine_are_checked(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    monkeypatch.setenv("ENV_FILE", name)
    monkeypatch.setenv("GCW_OWNER_MEMBER", "")
    problems = _refused(world, capsys)
    assert len(problems) == 1 and problems[0].startswith("ENV_FILE ")


@pytest.mark.parametrize(
    "overrides",
    [
        {"COMPOSE_PROJECT_NAME": ""},
        {"COMPOSE_PROJECT_NAME": "gc-wrapped"},
        {"POSTGRES_HOST_PORT": ""},
        {"POSTGRES_HOST_PORT": SENTINEL},
        {"DASHBOARD_PORT": "8501"},
        {"GCW_DB_NAME": ""},
        {"GCW_DB_NAME": "gcw_dev"},
        {"GCW_THREAD_ALLOWLIST": ""},
        {"GCW_THREAD_ALLOWLIST": f"1,{SENTINEL}"},
        {"GCW_LOG_DIR": ""},
        {"GCW_LOG_DIR": str(REPO / "docs")},
    ],
)
def test_every_real_ingest_guard_has_a_line_that_may_be_printed(
    world: World, capsys: pytest.CaptureFixture[str], overrides: dict[str, str]
) -> None:
    world.env(**overrides)
    with pytest.raises(real_ingest.GuardError) as refused:
        real_ingest.check_guards(str(world.env_file))
    assert str(refused.value) in _refused(world, capsys)


def test_the_tunnel_off_needs_synthetic(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    assert world.run(use_tunnel=False) == 1
    assert f"preflight: {commands.TUNNEL_OFF_NEEDS_SYNTHETIC}" in _lines(capsys)


def test_the_invite_files_that_go_live_would_refuse_are_refused_first(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    with (world.tmp / "invites.csv").open("w", newline="") as handle:
        csv.writer(handle, lineterminator="\n").writerow(links.HEADER)
    (world.tmp / "invites-messages.txt").write_text(f"{SENTINEL}\n")
    assert _refused(world, capsys) == [redeploy.BAD_INVITE_FILES]


# --- what may be printed --------------------------------------------------------------------------


@pytest.mark.parametrize("step", ["", *redeploy.STEPS])
def test_no_name_or_text_from_a_command_reaches_the_terminal(
    world: World,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    step: str,
) -> None:
    world.fail = step
    world.run()
    printed = capsys.readouterr()
    assert "SENTINEL" not in printed.out + printed.err + caplog.text


@pytest.mark.parametrize(
    ("module", "name"),
    [
        (consent_coverage, "run"),
        (real_ingest, "run"),
        (commands, "run_reset_window"),
        (commands, "run_go_live"),
    ],
)
def test_an_exception_out_of_a_command_prints_its_type_only(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    module: object,
    name: str,
) -> None:
    def broken(*args: object, **kwargs: object) -> int:
        raise ValueError(SENTINEL)

    monkeypatch.setattr(module, name, broken)
    assert world.run() == 1
    printed = capsys.readouterr()
    assert "(ValueError)" in printed.out
    assert "SENTINEL" not in printed.out + printed.err


def test_a_synthetic_run_ingests_with_make_e2e_and_filters_its_output(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`make` is the external boundary here: a fake one prints a pipeline's output."""
    binary = world.tmp / "make-bin"
    binary.mkdir()
    (binary / "make").write_text(
        f"#!/bin/sh\nprintf '%s\\n' \"$*\" > '{world.tmp}/make-args'\n"
        f"echo '{SENTINEL}'\necho 'rows inserted: 9'\n"
    )
    (binary / "make").chmod(0o755)
    monkeypatch.setenv("PATH", f"{binary}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(redeploy, "synthetic_dir", lambda: world.tmp)
    monkeypatch.setenv("GCW_DB_NAME", "gcw_dev")
    get_database_settings.cache_clear()
    (world.checkout / "stray").write_text("x")  # a synthetic run does not look at the checkout

    assert world.run(synthetic=True, use_tunnel=False) == 0
    out = capsys.readouterr().out
    assert (world.tmp / "make-args").read_text() == f"e2e ENV_FILE={world.env_file}\n"
    assert "checkout: not checked (SYNTHETIC=1)" in out
    assert "rows inserted: 9" in out and "SENTINEL" not in out
    assert "public: nothing (TUNNEL=0)" in out
    assert SENTINEL in (world.tmp / "redeploy-e2e.log").read_text()
    assert os.environ["GCW_LABEL_DIR"] == str(world.tmp / "labels")  # put back afterwards


def test_a_synthetic_run_refuses_any_database_but_the_dev_one(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    assert world.run(synthetic=True, use_tunnel=False) == 1
    assert f"preflight: {commands.SYNTHETIC_DEV_ONLY}" in _lines(capsys)
    assert world.calls == []


def test_the_disk_probe_uses_the_database_image_already_on_the_machine() -> None:
    compose = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
    db_service = compose.split("\n  db:\n", 1)[1]
    assert re.search(r"^    image: (\S+)$", db_service, re.M)[1] == redeploy.DB_IMAGE  # type: ignore[index]


def test_the_output_writer_hands_over_whole_lines_as_they_come() -> None:
    seen: list[str] = []
    out: io.StringIO = redeploy._Lines(seen.append)
    out.write("consent ")
    out.write("yes: 1\nrows")
    assert seen == ["consent yes: 1"]
    out.write(" inserted: 2\n")
    assert seen == ["consent yes: 1", "rows inserted: 2"]
