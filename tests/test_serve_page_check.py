"""The page check behind go-live and serve-status: can the served pages read their data and record
a visit? Docker and Tailscale are faked as in test_serve_integration; the check itself runs against
gcw_test as gcw_serve.
"""

import subprocess

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from gcwrapped import docker
from gcwrapped.config import ServeSettings
from gcwrapped.serve import access, check, commands, tunnel
from serve_support import SENTINEL, Warehouse, served
from test_serve_integration import Fakes, fakes, host

__all__ = ["fakes", "host", "served"]  # fixtures, used by name

pytestmark = pytest.mark.integration

USAGE_ROWS = "SELECT count(*) FROM serve.usage"
BREAKAGES = (
    "DROP VIEW serve.serve_wrapped CASCADE",  # what a failed dbt build leaves
    "REVOKE ALL ON serve.usage FROM gcw_serve",
)


def _lines(capsys: pytest.CaptureFixture[str]) -> list[str]:
    return capsys.readouterr().out.splitlines()


def _secrets(fake: Fakes) -> list[str]:
    settings = ServeSettings()
    password = settings.gcw_serve_password.get_secret_value()
    return [SENTINEL, password, *([fake.password] if fake.password else []), "gcw_serve",
            settings.postgres_host, "Error", "denied", "does not exist"]  # fmt: skip


def _assert_clean(text: str, fake: Fakes) -> None:
    for secret in _secrets(fake):
        assert secret.lower() not in text.lower()


def test_a_healthy_warehouse_is_ok_and_keeps_its_usage_rows(
    served: Warehouse, capsys: pytest.CaptureFixture[str]
) -> None:
    served.execute("INSERT INTO serve.usage (outcome) VALUES ('refused')")
    check.main()
    assert capsys.readouterr().out == "ok\n"
    assert served.execute(USAGE_ROWS) == [(1,)]


@pytest.mark.parametrize("statement", BREAKAGES)
def test_serve_status_says_when_the_pages_stop_working(
    served: Warehouse,
    fakes: Fakes,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    statement: str,
) -> None:
    assert commands.run_serve_up() == 0
    assert commands.run_serve_status() == 0
    assert _lines(capsys)[-2] == "pages: ok"
    assert served.execute(USAGE_ROWS) == [(0,)]

    served.execute(statement)
    assert commands.run_serve_status() == 0
    printed = _lines(capsys)
    assert printed[-2:] == ["pages: failed", "serve-status: ok"]
    _assert_clean("\n".join(printed) + caplog.text, fakes)


def test_a_wrong_password_is_failed(
    served: Warehouse, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GCW_SERVE_PASSWORD", "SENTINELWRONG")
    check.main()
    out = capsys.readouterr()
    assert (out.out, out.err) == ("failed\n", "")


def test_a_database_that_hangs_is_failed(
    served: Warehouse, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(access, "CHECK_TIMEOUT_SECONDS", 2)
    with psycopg.connect(served.url) as conn:
        conn.execute("LOCK TABLE serve.usage IN ACCESS EXCLUSIVE MODE")
        check.main()
        conn.rollback()
    assert capsys.readouterr().out == "failed\n"


@pytest.mark.parametrize(
    "answer",
    [
        subprocess.CalledProcessError(1, "docker", stderr=SENTINEL),  # a container without it
        subprocess.TimeoutExpired("docker", 1, stderr=SENTINEL),
        "",
        f"{SENTINEL} warning\nok\n",
    ],
    ids=["compose error", "timeout", "nothing", "more than the word"],
)
def test_no_clear_answer_from_the_container_is_unknown(
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    answer: Exception | str,
) -> None:
    def compose(*arguments: str, env: dict[str, str] | None = None) -> str:
        if arguments[0] != "exec":
            return fakes.run_compose(*arguments, env=env)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(commands, "_compose", compose)
    fakes.serving = True
    assert commands.run_serve_status() == 0
    printed = _lines(capsys)
    assert printed[-2:] == ["pages: unknown", "serve-status: ok"]
    _assert_clean("\n".join(printed), fakes)


def test_a_container_that_is_not_running_is_down_and_is_not_asked(
    fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    assert commands.run_serve_status() == 0
    assert _lines(capsys)[-2] == "pages: down"
    assert not [call for call in fakes.compose if call[0] == "exec"]


@pytest.mark.parametrize("word", ["failed", "unknown"])
def test_go_live_stops_before_the_tunnel_and_the_window(
    served: Warehouse,
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    word: str,
) -> None:
    called: list[str] = []
    monkeypatch.setattr(docker, "start_database", lambda: None)
    for name in ("up", "down", "is_up"):
        monkeypatch.setattr(tunnel, name, lambda port, name=name: called.append(name))

    def compose(*arguments: str, env: dict[str, str] | None = None) -> str:
        if arguments[0] == "exec" and word == "unknown":
            raise subprocess.CalledProcessError(1, "docker", stderr=SENTINEL)
        if arguments[0] == "up" and word == "failed":
            served.execute(BREAKAGES[1])  # after `role.ensure` granted it
        return fakes.run_compose(*arguments, env=env)

    monkeypatch.setattr(commands, "_compose", compose)
    assert commands.run_go_live() == 1
    printed = _lines(capsys)
    assert printed == [f"go-live: refused: {commands.PAGES_NOT_OK}"]
    assert called == []
    assert served.execute("SELECT count(*) FROM serve.go_live") == [(0,)]
    assert served.execute("SELECT count(*) FROM serve.links") == [(0,)]
    _assert_clean("\n".join(printed).replace(commands.PAGES_NOT_OK, "") + caplog.text, fakes)


def test_the_check_reads_every_view_the_role_is_granted(served: Warehouse) -> None:
    url = make_conninfo(ServeSettings().serve_database_url())
    access.check(url)
    for view in ("serve_links", *access.SCOPES):
        served.execute(f"REVOKE SELECT ON serve.{view} FROM gcw_serve")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            access.check(url)
        served.execute(f"GRANT SELECT ON serve.{view} TO gcw_serve")
