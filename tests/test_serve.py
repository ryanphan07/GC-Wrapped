"""Serve mode without a database or Streamlit (D154, D155): the Tailscale wrapper against a fake
CLI, the targets' refusals, and what compose, make and dbt are told.
"""

import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from gcwrapped import cli
from gcwrapped.config import get_database_settings
from gcwrapped.serve import access, commands, role, tunnel
from tailscale_stub import HOST, RAN, FakeTailscale, Guard

pytest_plugins = ["pytester"]

REPO = Path(__file__).resolve().parents[1]
TARGETS = tuple(cli._SERVE_TARGETS)


# --- tailscale (an external binary, faked) -------------------------------------------------------


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeTailscale:
    monkeypatch.setenv("PATH", str(tmp_path))
    return FakeTailscale(tmp_path)


def test_the_host_is_the_machines_tailscale_name(fake: FakeTailscale) -> None:
    assert tunnel.host() == HOST


@pytest.mark.parametrize(
    ("backend", "name"),
    [("NeedsLogin", HOST), ("Stopped", HOST), ("Running", ""), ("Running", "evil.example.com.")],
)
def test_a_logged_out_or_nameless_tailscale_is_refused(
    fake: FakeTailscale, backend: str, name: str
) -> None:
    fake.state(backend, name)
    with pytest.raises(tunnel.NotLoggedIn):
        tunnel.host()


def test_up_publishes_the_port_on_https_in_the_background(fake: FakeTailscale) -> None:
    fake.after_up(fake.funnel(8601))
    tunnel.up(8601)
    assert "funnel --bg --https=443 8601" in fake.calls()
    assert tunnel.is_up(8601) and not tunnel.is_up(8501) and not tunnel.is_up(601)


@pytest.mark.parametrize(
    ("code", "config"),
    [
        (1, None),  # Funnel not enabled
        (0, None),  # said yes, published nothing
        (0, FakeTailscale.funnel(8601, funnel=False)),  # tailnet only, not Funnel
    ],
)
def test_an_unconfirmed_funnel_is_turned_off_and_refused(
    fake: FakeTailscale, code: int, config: dict[str, object] | None
) -> None:
    fake.exit("up", code)
    if config is not None:
        fake.after_up(config)
    with pytest.raises(tunnel.FunnelNotUp):
        tunnel.up(8601)
    assert "funnel --https=443 off" in fake.calls()


def test_a_funnel_that_cannot_be_turned_off_is_what_up_reports(fake: FakeTailscale) -> None:
    fake.published(fake.funnel(8601))
    fake.exit("up", 1)
    fake.exit("off", 1)
    with pytest.raises(tunnel.FunnelStillUp):
        tunnel.up(8601)


def test_down_succeeds_when_nothing_is_published_whatever_off_said(fake: FakeTailscale) -> None:
    fake.exit("off", 1)  # the CLI refuses to turn off what is not on
    assert tunnel.down(8601)


@pytest.mark.parametrize("code", [0, 1])
def test_down_fails_while_something_is_still_published(fake: FakeTailscale, code: int) -> None:
    fake.exit("off", code)
    fake.published(fake.funnel(8601))
    if code == 0:  # `off` would clear it; make the status disagree
        status = json.dumps(fake.funnel(8601))
        (fake.directory / "tailscale").write_text(
            f"#!/bin/sh\n[ \"$*\" = 'funnel status --json' ] && printf '%s' '{status}'\nexit 0\n",
            encoding="utf-8",
        )
    with pytest.raises(tunnel.FunnelStillUp):
        tunnel.down(8601)


def test_an_unreadable_status_is_not_read_as_off(fake: FakeTailscale) -> None:
    fake.published({"AllowFunnel": {f"{HOST}:443": True}})  # published, with no handler listed
    with pytest.raises(tunnel.TunnelError):
        tunnel.is_up(8601)


# --- whose Funnel it is (D160) -------------------------------------------------------------------

OWN, OTHER = 8601, 8700


def _handlers(*proxies: str) -> dict[str, object]:
    address = f"{HOST}:443"
    handlers = {f"/{n}": {"Proxy": proxy} for n, proxy in enumerate(proxies)}
    return {"Web": {address: {"Handlers": handlers}}, "AllowFunnel": {address: True}}


@pytest.mark.parametrize(
    ("config", "elsewhere"),
    [
        (None, False),
        (FakeTailscale.funnel(OWN), False),
        (FakeTailscale.funnel(OTHER), True),
        (FakeTailscale.funnel(OTHER, funnel=False), True),  # tailnet only holds the address too
        (FakeTailscale.funnel(OWN, funnel=False), False),
        (FakeTailscale.foreground(FakeTailscale.funnel(OWN)), False),
        (FakeTailscale.foreground(FakeTailscale.funnel(OTHER)), True),
        (FakeTailscale.foreground(FakeTailscale.funnel(OTHER, funnel=False)), True),
        (FakeTailscale.tcp_forward(OWN), True),  # raw TCP is never this project's
        (FakeTailscale.tcp_forward(OTHER, funnel=True), True),
        (_handlers(f"http://127.0.0.1:{OWN}", f"http://127.0.0.1:{OTHER}"), True),
        (_handlers(""), True),  # serves a file or text, not a port
        (_handlers(), True),
    ],
)
def test_the_funnel_is_ours_only_if_all_it_serves_is_our_port(
    fake: FakeTailscale, config: dict[str, object] | None, elsewhere: bool
) -> None:
    fake.published(config)
    assert tunnel.points_elsewhere(OWN) is elsewhere


@pytest.mark.parametrize(
    ("config", "up"),
    [
        (FakeTailscale.foreground(FakeTailscale.funnel(OWN)), True),
        (FakeTailscale.foreground(FakeTailscale.funnel(OWN, funnel=False)), False),
        (FakeTailscale.foreground(FakeTailscale.funnel(OTHER)), False),
        (FakeTailscale.tcp_forward(OWN, funnel=True), False),
    ],
)
def test_a_foreground_funnel_counts_as_published(
    fake: FakeTailscale, config: dict[str, object], up: bool
) -> None:
    fake.published(config)
    assert tunnel.is_up(OWN) is up


def test_down_reports_a_foreground_funnel_that_off_leaves_in_place(fake: FakeTailscale) -> None:
    fake.published(fake.foreground(fake.funnel(OWN)))
    fake.exit("off", 1)  # nothing in the background config to turn off
    with pytest.raises(tunnel.FunnelStillUp):
        tunnel.down(OWN)
    assert fake.changes() == [OFF]


@pytest.mark.parametrize(
    "foreground",
    [
        None,
        [],
        "sentinel",
        {"s": None},
        {"s": {"Web": []}},
        {"s": {"Web": {f"{HOST}:443": {}}}},
        {"s": {"TCP": {"443": None}}},
        {"s": {"AllowFunnel": {f"{HOST}:443": True}}},
    ],
)
def test_a_foreground_config_that_cannot_be_read_is_not_read_as_off(
    fake: FakeTailscale, foreground: object
) -> None:
    fake.published({"Foreground": foreground})
    with pytest.raises(tunnel.StatusUnreadable):
        tunnel.down(OWN)
    assert fake.changes() == []


def test_a_funnel_that_moved_to_another_port_during_up_is_left_alone(fake: FakeTailscale) -> None:
    fake.after_up(fake.funnel(OTHER))
    with pytest.raises(tunnel.FunnelNotUp):
        tunnel.up(OWN)
    assert fake.changes() == [f"funnel --bg --https=443 {OWN}"]


def test_a_status_lost_during_up_still_turns_off_what_up_published(fake: FakeTailscale) -> None:
    (fake.directory / "after.json").write_text("not JSON", encoding="utf-8")
    with pytest.raises(tunnel.FunnelNotUp):
        tunnel.up(OWN)
    assert fake.changes()[-1] == "funnel --https=443 off"


# The four states every tunnel target is tried against.
STATES: dict[str, Callable[[FakeTailscale], None]] = {
    "off": lambda fake: fake.published(None),
    "own": lambda fake: fake.published(fake.funnel(OWN)),
    "other": lambda fake: fake.published(fake.funnel(OTHER)),
    "unreadable": lambda fake: fake.unreadable(),
    "tailnet": lambda fake: fake.published(fake.funnel(OTHER, funnel=False)),
    "foreground": lambda fake: fake.published(fake.foreground(fake.funnel(OTHER))),
    "tcp": lambda fake: fake.published(fake.tcp_forward(OTHER)),
}
OTHER_PORT = "the public HTTPS address already serves something else"
UNREADABLE = "the Funnel status could not be read"
ON, OFF = f"funnel --bg --https=443 {OWN}", "funnel --https=443 off"


@pytest.fixture
def compose(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """docker compose, with the serve container running on OWN. Returns the calls."""
    calls: list[tuple[str, ...]] = []

    def run(*arguments: str, env: dict[str, str] | None = None) -> str:
        calls.append(arguments)
        return f"127.0.0.1:{OWN}\n" if arguments[0] == "port" else "serve\n"

    monkeypatch.setattr(commands, "_compose", run)
    return calls


@pytest.mark.parametrize(
    ("state", "line", "changes"),
    [
        ("off", "tunnel-up: ok", [ON]),
        ("own", "tunnel-up: ok", [ON]),
        ("other", f"tunnel-up: refused: {OTHER_PORT}", []),
        ("tailnet", f"tunnel-up: refused: {OTHER_PORT}", []),
        ("foreground", f"tunnel-up: refused: {OTHER_PORT}", []),
        ("tcp", f"tunnel-up: refused: {OTHER_PORT}", []),
        ("unreadable", f"tunnel-up: refused: {UNREADABLE}", []),
    ],
)
def test_tunnel_up_replaces_no_other_funnel(
    dev: Path,
    fake: FakeTailscale,
    compose: list[tuple[str, ...]],
    capsys: pytest.CaptureFixture[str],
    state: str,
    line: str,
    changes: list[str],
) -> None:
    STATES[state](fake)
    fake.after_up(fake.funnel(OWN))
    assert cli.main(["tunnel-up"]) == (0 if line.endswith(": ok") else 1)
    assert _output(capsys) == line + "\n"
    assert fake.changes() == changes


@pytest.mark.parametrize(
    ("state", "lines", "changes"),
    [
        ("off", ["tunnel-down: ok"], [OFF]),
        ("own", ["tunnel-down: ok"], [OFF]),
        ("other", ["tunnel: skipped (another port)", "tunnel-down: ok"], []),
        ("tailnet", ["tunnel: skipped (another port)", "tunnel-down: ok"], []),
        ("foreground", ["tunnel: skipped (another port)", "tunnel-down: ok"], []),
        ("tcp", ["tunnel: skipped (another port)", "tunnel-down: ok"], []),
        ("unreadable", [f"tunnel-down: refused: {UNREADABLE}"], []),
    ],
)
def test_tunnel_down_turns_off_no_other_funnel(
    dev: Path,
    fake: FakeTailscale,
    capsys: pytest.CaptureFixture[str],
    state: str,
    lines: list[str],
    changes: list[str],
) -> None:
    STATES[state](fake)
    assert cli.main(["tunnel-down"]) == (0 if lines[-1].endswith(": ok") else 1)
    assert _output(capsys).splitlines() == lines
    assert fake.changes() == changes


def test_tunnel_down_goes_by_this_env_files_port(
    dev: Path,
    fake: FakeTailscale,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake.published(fake.funnel(OTHER))
    monkeypatch.setenv("GCW_SERVE_PORT", str(OTHER))
    assert cli.main(["tunnel-down"]) == 0
    assert _output(capsys) == "tunnel-down: ok\n" and fake.changes() == [OFF]


@pytest.mark.parametrize(
    ("state", "lines", "changes"),
    [
        ("off", ["tunnel-down: ok"], [OFF]),
        ("own", ["tunnel-down: ok"], [OFF]),
        ("other", ["tunnel: skipped (another port)", "tunnel-down: ok"], []),
        ("tailnet", ["tunnel: skipped (another port)", "tunnel-down: ok"], []),
        ("foreground", ["tunnel: skipped (another port)", "tunnel-down: ok"], []),
        ("tcp", ["tunnel: skipped (another port)", "tunnel-down: ok"], []),
        ("unreadable", [f"tunnel-down: refused: {UNREADABLE}"], []),
    ],
)
def test_go_darks_tunnel_step_follows_the_same_rule_and_serve_is_always_removed(
    dev: Path,
    fake: FakeTailscale,
    compose: list[tuple[str, ...]],
    capsys: pytest.CaptureFixture[str],
    state: str,
    lines: list[str],
    changes: list[str],
) -> None:
    """No Docker or database here, so revoke-all fails; test_serve_integration revokes for real."""
    STATES[state](fake)
    assert cli.main(["go-dark", "--synthetic"]) == 1
    assert _output(capsys).splitlines() == [
        "revoke-all: failed at docker (DockerUnavailableError)",
        *lines,
        "serve-down: ok",
        "go-dark: failed",
    ]
    assert fake.changes() == changes
    assert compose == [("rm", "--stop", "--force", "serve")]


@pytest.mark.parametrize(
    ("state", "reason"),
    [("other", OTHER_PORT), ("tailnet", OTHER_PORT), ("unreadable", UNREADABLE)],
)
def test_go_live_refuses_another_funnel_before_anything_starts(
    dev: Path,
    fake: FakeTailscale,
    compose: list[tuple[str, ...]],
    capsys: pytest.CaptureFixture[str],
    state: str,
    reason: str,
) -> None:
    STATES[state](fake)
    assert cli.main(["go-live", "--synthetic"]) == 1
    assert _output(capsys) == f"go-live: refused: {reason}\n"
    assert fake.changes() == [] and compose == []


def test_go_dark_fails_while_a_foreground_funnel_publishes_this_port(
    dev: Path,
    fake: FakeTailscale,
    compose: list[tuple[str, ...]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake.published(fake.foreground(fake.funnel(OWN)))
    fake.exit("off", 1)
    assert cli.main(["go-dark", "--synthetic"]) == 1
    lines = _output(capsys).splitlines()
    assert f"tunnel-down: refused: {tunnel.FunnelStillUp.reason}" in lines
    assert lines[-2:] == ["serve-down: ok", "go-dark: failed"]
    assert fake.changes() == [OFF]


# --- no test runs the real CLI -------------------------------------------------------------------


def test_the_suites_tailscale_is_found_first_and_fails_a_test_that_runs_it(
    tailscale_guard: Guard,
) -> None:
    assert shutil.which("tailscale") == str(tailscale_guard.directory / "tailscale")
    with pytest.raises(tunnel.TunnelError):
        tunnel.is_up(OWN)
    with pytest.raises(pytest.fail.Exception, match=re.escape(RAN)):
        tailscale_guard.check()


def test_the_guard_runs_after_every_test(pytester: pytest.Pytester) -> None:
    """A test whose code swallows the failed command still ends in an error."""
    pytester.makeconftest("from tailscale_stub import _no_test_runs_tailscale, tailscale_guard")
    pytester.makepyfile(
        """
        import subprocess

        def test_runs_it():
            subprocess.run(["tailscale", "funnel", "status"], capture_output=True)

        def test_does_not():
            pass
        """
    )
    result = pytester.runpytest_inprocess()
    result.assert_outcomes(passed=2, errors=1)
    result.stdout.fnmatch_lines([f"*{RAN}*"])


# --- the targets' refusals -----------------------------------------------------------------------


@pytest.fixture
def dev(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Settings for the targets, with nothing behind them: no docker, tailscale or database."""
    monkeypatch.setenv("PATH", str(tmp_path))
    for name, value in (
        ("GCW_DB_NAME", "gcw_dev"),
        ("POSTGRES_USER", "u"),
        ("POSTGRES_PASSWORD", "p"),
        ("DATABASE_URL", ""),
        ("GCW_SERVE_PORT", "8601"),
        ("GCW_PUBLIC_URL", ""),
        ("GCW_INVITE_FILE", ""),
        ("GCW_OWNER_MEMBER", ""),
    ):
        monkeypatch.setenv(name, value)
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    get_database_settings.cache_clear()
    yield tmp_path
    get_database_settings.cache_clear()


def _output(capsys: pytest.CaptureFixture[str]) -> str:
    return capsys.readouterr().out


@pytest.mark.parametrize("command", ["tunnel-up", "tunnel-down", "tunnel-status"])
def test_tunnel_targets_refuse_without_the_cli(
    dev: Path, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    assert cli.main([command]) == 1
    assert _output(capsys) == f"{command}: refused: tailscale CLI not found\n"


@pytest.mark.parametrize(
    ("argv", "settings", "line"),
    [
        (["go-live", "--no-tunnel"], {}, "go-live: refused: TUNNEL=0 needs SYNTHETIC=1"),
        (["go-live"], {}, "go-live: refused: GCW_INVITE_FILE is not set"),
        (
            ["go-live"],
            {"GCW_INVITE_FILE": str(REPO / "invite.csv")},
            "go-live: refused: GCW_INVITE_FILE is inside the repo",
        ),
        (
            ["invite-links"],
            {"GCW_INVITE_FILE": "/nonexistent-sentinel/invite.csv"},
            "invite-links: refused: GCW_INVITE_FILE must name a file in an existing directory",
        ),
        (
            ["go-live", "--synthetic"],
            {},
            "go-live: refused: tailscale CLI not found",
        ),
        (
            ["go-live", "--synthetic", "--no-tunnel"],
            {"GCW_PUBLIC_URL": "https://sentinel.example.com"},
            "go-live: refused: GCW_PUBLIC_URL must be an https ts.net or a local http address",
        ),
        (
            ["go-live", "--synthetic", "--no-tunnel"],
            {"GCW_SERVE_PORT": "sentinel"},
            "go-live: refused: GCW_SERVE_PORT must be a port from 1024 to 65535",
        ),
        (
            ["revoke-link", "--member", "sentinel name"],
            {},
            "revoke-link: refused: MEMBER must be a member id from the invite file",
        ),
        (["usage-summary"], {}, "usage-summary: refused: GCW_OWNER_MEMBER is not set"),
        (["reset-window"], {}, "reset-window: refused: GCW_OWNER_MEMBER is not set"),
        (
            ["reset-window", "--synthetic"],
            {"GCW_DB_NAME": "gcw_test"},
            "reset-window: refused: SYNTHETIC=1 runs on gcw_dev only",
        ),
        (
            ["serve-up", "--synthetic"],
            {"GCW_DB_NAME": "gcw_test"},
            "serve-up: refused: SYNTHETIC=1 runs on gcw_dev only",
        ),
        *(
            (
                [target],
                {"GCW_DB_NAME": "gcw_real", "GCW_INVITE_FILE": "/tmp/invite.csv"},
                f"{target}: refused: real data needs its own GCW_SERVE_PORT, not the dev default",
            )
            for target in ("serve-up", "go-live")
        ),
        (
            ["revoke-all"],
            {"GCW_DB_NAME": "sentinel_db"},
            "revoke-all: refused: unexpected target database",
        ),
        (["serve-down"], {}, "serve-down: failed at docker (DockerUnavailableError)"),
    ],
)
def test_a_refusal_is_one_fixed_line_that_echoes_nothing(
    dev: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    settings: dict[str, str],
    line: str,
) -> None:
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    get_database_settings.cache_clear()
    assert cli.main(argv) == 1
    out = _output(capsys)
    assert out == line + "\n"
    assert "sentinel" not in out.lower()


@pytest.mark.parametrize(
    "url", ["http://example.com", "https://a.ts.net.evil.com", "https://a.ts.net/path", "ftp://a"]
)
def test_links_are_built_only_on_tailscale_or_this_machine(
    dev: Path, monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setenv("GCW_PUBLIC_URL", url)
    with pytest.raises(commands.Refusal):
        commands._base_url(local=False)


def test_the_link_address(dev: Path, fake: FakeTailscale, monkeypatch: pytest.MonkeyPatch) -> None:
    assert commands._base_url(local=False) == f"https://{HOST}"
    assert commands._base_url(local=True) == "http://127.0.0.1:8601"
    monkeypatch.setenv("GCW_PUBLIC_URL", "https://other.ts.net/")
    assert commands._base_url(local=False) == "https://other.ts.net"


def test_a_synthetic_invite_file_is_temporary_whatever_the_env_file_says(
    dev: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GCW_INVITE_FILE", "/nonexistent-sentinel/invite.csv")
    path = commands._invite_path(synthetic=True)
    assert path.parent.parent == dev.resolve() and path.name == "invite-links.csv"


def test_an_unexpected_line_is_never_printed(capsys: pytest.CaptureFixture[str]) -> None:
    for line in ("Ana Ruiz", "links issued: Ana", "serve: up at https://host.ts.net/?k=x"):
        with pytest.raises(commands.ShapeError):
            commands.emit(line)
    assert _output(capsys) == ""


def test_only_the_fixed_reasons_can_be_printed_as_a_refusal(
    capsys: pytest.CaptureFixture[str],
) -> None:
    for reason in commands.REASONS:
        commands.emit(f"go-live: refused: {reason}")
    assert len(_output(capsys).splitlines()) == len(commands.REASONS)
    with pytest.raises(commands.ShapeError):
        commands.emit(f"go-live: refused: https://{HOST}/?k=abc")


# --- configuration -------------------------------------------------------------------------------


def _service(name: str) -> str:
    compose = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
    return compose.split(f"\n  {name}:\n")[1].split("\n  # ")[0]


def test_the_serve_service_is_local_only_and_holds_one_password() -> None:
    service = _service("serve")
    assert 'profiles: ["serve"]' in service
    ports = service.split("ports:\n")[1].split("healthcheck:")[0].split()
    assert ports == ["-", '"127.0.0.1:${GCW_SERVE_PORT:-8601}:8501"']
    environment = service.split("environment:\n")[1].split("extra_hosts:")[0]
    assert re.findall(r"^      (\w+):", environment, re.M) == [
        "GCW_DB_NAME",
        "GCW_SERVE_PASSWORD",
        "POSTGRES_HOST",
        "POSTGRES_PORT",
    ]
    assert "dashboard/serve.py" in service and "env_file" not in service
    assert '- "checkip.amazonaws.com:127.0.0.1"' in service  # D132


def test_the_serve_service_cannot_take_the_machines_memory() -> None:
    assert "\n    mem_limit: 1g\n" in _service("serve")


def test_the_serve_service_comes_back_when_docker_restarts() -> None:
    assert "\n    restart: unless-stopped\n" in _service("serve")


def test_the_db_service_comes_back_when_docker_restarts() -> None:
    assert "\n    restart: unless-stopped\n" in _service("db")


@pytest.mark.parametrize("target", ["serve-down", "go-dark"])
def test_serve_down_and_go_dark_remove_the_container(
    dev: Path, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    """Removing it, not only stopping it, is what ends the restart policy. go-dark has no Docker or
    Tailscale behind it here: its earlier steps fail, and the container is still removed."""
    calls: list[tuple[str, ...]] = []

    def compose(*arguments: str, env: dict[str, str] | None = None) -> str:
        calls.append(arguments)
        return ""

    monkeypatch.setattr(commands, "_compose", compose)
    cli.main([target, "--synthetic"] if target == "go-dark" else [target])
    assert calls == [("rm", "--stop", "--force", "serve")]


@pytest.mark.parametrize(
    "flag",
    [
        "--server.headless=true",
        "--server.enableXsrfProtection=true",
        "--server.enableCORS=true",
        "--server.allowedHosts=*.ts.net",
        "--client.showErrorDetails=none",
        "--client.showErrorLinks=false",
        "--client.toolbarMode=minimal",
        "--browser.gatherUsageStats=false",
    ],
)
def test_the_serve_service_is_configured_for_a_public_address(flag: str) -> None:
    assert f"      - {flag}\n" in _service("serve")


def test_the_serve_app_names_two_pages_and_no_model_code() -> None:
    sources = [REPO / "dashboard" / "serve.py", *(REPO / "dashboard" / "serve_views").glob("*.py")]
    assert {p.name for p in sources} == {"serve.py", "activity.py", "wrapped.py"}
    sources += [Path(access.__file__), Path(access.__file__).parent / "session.py"]
    for path in sources:
        imports = re.findall(r"^(?:from|import) (gcwrapped\S*)(.*)$", path.read_text("utf-8"), re.M)
        for module, names in imports:
            for banned in ("answers", "retrieval", "tagging", "classifier", "ask", "queries"):
                assert banned not in module.split(".") and banned not in names, path.name


def test_dbt_grants_gcw_serve_the_views_the_role_grants_and_no_other() -> None:
    project = (REPO / "dbt" / "dbt_project.yml").read_text(encoding="utf-8")
    (anchor,) = re.findall(
        r"^      (\w+): &serve_grant\n        \+grants:\n          select: \['gcw_serve'\]$",
        project,
        re.M,
    )
    granted = {anchor, *re.findall(r"^      (\w+): \*serve_grant$", project, re.M)}
    assert granted == set(role.VIEWS) == {*access.SCOPES, "serve_links"}
    assert '"grant usage on schema serve to gcw_serve"' in project


@pytest.mark.parametrize("target", TARGETS)
def test_each_make_target_runs_its_command(target: str) -> None:
    env = {k: v for k, v in os.environ.items() if k not in ("MAKEFLAGS", "MAKELEVEL")}
    arguments = ["MEMBER=abc"] if target == "revoke-link" else []
    shown = subprocess.run(
        ["make", "-n", target, "SYNTHETIC=1", "TUNNEL=0", *arguments],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    command = shown[-1].replace('"', "").split()
    assert command[:4] == ["uv", "run", "gcw", target]
    parsed = cli.build_parser().parse_args(command[3:])
    assert getattr(parsed, "synthetic", True) is True
    assert getattr(parsed, "no_tunnel", True) is True


def test_make_down_stops_serve_too() -> None:
    makefile = (REPO / "Makefile").read_text(encoding="utf-8")
    assert "$(COMPOSE) --profile serve --profile llm --profile embed down\n" in makefile


# --- the session gate. Marked integration because only that CI job has streamlit; no database -----

TOKEN, OTHER_TOKEN = "a" * 43, "b" * 43


class _Stopped(Exception):
    pass


def _stop() -> None:
    raise _Stopped


@pytest.fixture
def gate(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """`session.gate` with stand-ins for Streamlit and for the database: TOKEN and OTHER_TOKEN
    open a link, nothing else does."""
    pytest.importorskip("streamlit")
    from gcwrapped.serve import session

    fake = SimpleNamespace(query_params={}, session_state={}, stop=_stop)
    fake.title = fake.text = lambda text: None
    opens = {access.token_hash(t) for t in (TOKEN, OTHER_TOKEN)}

    def read(url: str, hashed: str, *views: str) -> None:
        if hashed not in opens:
            raise access.Refused

    monkeypatch.setattr(session, "st", fake)
    monkeypatch.setattr(session, "_url", lambda: "unused")
    monkeypatch.setattr(access, "read", read)
    monkeypatch.setattr(access, "record", lambda *args: None)
    return SimpleNamespace(st=fake, run=session.gate, link=session.LINK, page=session.PAGE)


@pytest.mark.integration
def test_the_gate_keeps_the_token_on_the_address_so_a_refresh_loads(gate: SimpleNamespace) -> None:
    gate.st.query_params["k"] = TOKEN
    for _ in range(2):  # the second time as a refresh: the same address, an empty session
        gate.st.session_state.clear()
        gate.run()
        assert gate.st.query_params == {"k": TOKEN}
        assert gate.st.session_state == {gate.link: access.token_hash(TOKEN)}


@pytest.mark.integration
def test_only_a_changed_token_forgets_the_counted_page(gate: SimpleNamespace) -> None:
    gate.st.query_params["k"] = TOKEN
    gate.run()
    gate.st.session_state[gate.page] = "wrapped"
    gate.run()
    assert gate.st.session_state[gate.page] == "wrapped"
    gate.st.query_params.clear()  # a page switch drops the query string
    gate.run()
    assert gate.st.session_state[gate.page] == "wrapped"
    gate.st.query_params["k"] = OTHER_TOKEN
    gate.run()
    assert gate.st.session_state == {gate.link: access.token_hash(OTHER_TOKEN)}


@pytest.mark.integration
@pytest.mark.parametrize("bad", ["", "short", "x" * 43])
def test_an_empty_or_invalid_token_ends_the_session(gate: SimpleNamespace, bad: str) -> None:
    gate.st.query_params["k"] = TOKEN
    gate.run()
    gate.st.session_state[gate.page] = "wrapped"
    gate.st.query_params["k"] = bad
    with pytest.raises(_Stopped):
        gate.run()
    assert gate.link not in gate.st.session_state and gate.page not in gate.st.session_state
