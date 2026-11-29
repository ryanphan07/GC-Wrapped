"""Serve mode against gcw_test (D154, D155): the role, the views, the access function, the links,
consent-prune, the usage counts and every target's output. Docker and Tailscale are faked: they are
the external boundaries. The pages are in test_serve_pages_integration.py.
"""

import csv
import re
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest
from psycopg import errors, sql
from psycopg.conninfo import make_conninfo

from gcwrapped import consent_prune, docker
from gcwrapped.config import ServeSettings, get_database_settings
from gcwrapped.serve import access, commands, links, role, tunnel
from serve_support import (
    ANA,
    BO,
    CY,
    LEE,
    NIA,
    OWNER,
    SENTINEL,
    T1,
    T2,
    TEXT,
    ZED,
    Warehouse,
    member_key,
    served,
)

__all__ = ["served"]  # a fixture, used by name

pytestmark = pytest.mark.integration

BASE = "https://sentinelhost.tail1234.ts.net"
# The columns serve mode may read (D154). A new column is a decision: add it here deliberately.
ALLOWED_COLUMNS = {
    "serve_daily": {"thread_id", "activity_date", "messages"},
    "serve_hours": {"thread_id", "hour_of_day", "messages"},
    "serve_leaderboard": {
        "thread_id",
        "member_name",
        "is_others",
        "messages",
        "words",
        "median_reply_seconds",
        "p90_reply_seconds",
        "top_reaction_given",
        "top_reaction_received",
    },
    "serve_links": {"link_id", "token_sha256", "member_key", "thread_id"},
    "serve_thread": {"thread_id", "messages", "members", "sessions", "median_reply_seconds"},
    "serve_wrapped": {
        "member_key",
        "thread_id",
        "member_name",
        "messages_sent",
        "thread_share",
        "most_active_hour",
        "most_active_weekday",
        "median_reply_seconds",
        "first_message_date",
        "last_message_date",
        "top_topic_1",
        "top_topic_2",
        "top_topic_3",
        "positive_share",
        "neutral_share",
        "negative_share",
    },
}
ELIGIBLE = {
    member_key(thread, name)
    for thread, name in ((T1, OWNER), (T1, ANA), (T1, BO), (T2, OWNER), (T2, ANA), (T2, CY))
}


def _serve_url() -> str:
    return ServeSettings().serve_database_url()


def _issue(warehouse: Warehouse, path: Path) -> dict[str, str]:
    """invite-links, then member id -> token from the file."""
    links.invite(warehouse.url, BASE, path)
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["member_id"]: row["link"].split("?k=")[1] for row in csv.DictReader(handle)}


def _hash(token: str) -> str:
    hashed = access.token_hash(token)
    assert hashed is not None
    return hashed


# --- the views ----------------------------------------------------------------------------------


def test_serving_view_columns_are_the_allowlist(served: Warehouse) -> None:
    assert set(ALLOWED_COLUMNS) == set(role.VIEWS) == {*access.SCOPES, "serve_links"}
    for view, columns in ALLOWED_COLUMNS.items():
        rows = served.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'serve' AND table_name = %s",
            view,
        )
        assert {name for (name,) in rows} == columns, view


def test_activity_names_consent_yes_only_and_groups_local_as_others(served: Warehouse) -> None:
    rows = served.execute(
        "SELECT member_name, is_others, messages, top_reaction_given, top_reaction_received "
        "FROM serve.serve_leaderboard WHERE thread_id = %s ORDER BY messages DESC",
        T1,
    )
    assert rows == [
        (ANA, False, 5, "😂", "👍"),  # ties go to the lower emoji, as in agg_member_activity
        ("Others", True, 4, "🔥", "😂"),
        (BO, False, 3, "👍", None),
        (OWNER, False, 2, None, None),
    ]
    # no and blank senders are in no count (D128): 2 + 5 + 3 + 4
    assert served.execute(
        "SELECT messages, members FROM serve.serve_thread WHERE thread_id = %s", T1
    ) == [(14, 4)]
    for view in ("serve_daily", "serve_hours"):
        total = f"SELECT sum(messages) FROM serve.{view} WHERE thread_id = %s"
        assert served.execute(total, T1) == [(14,)]
    everything = "".join(str(served.execute(f"SELECT * FROM serve.{view}")) for view in role.VIEWS)
    for hidden in (LEE, NIA, ZED, TEXT, "💀"):
        assert hidden not in everything


def test_a_consent_change_applies_to_the_views_at_once(served: Warehouse) -> None:
    served.consent(T1, ANA, "local")
    names = served.execute(
        "SELECT member_name FROM serve.serve_leaderboard WHERE thread_id = %s", T1
    )
    assert (ANA,) not in names
    assert served.execute(
        "SELECT messages FROM serve.serve_leaderboard WHERE thread_id = %s AND is_others", T1
    ) == [(9,)]
    keys = {key for (key,) in served.execute("SELECT member_key FROM serve.serve_wrapped")}
    assert keys == ELIGIBLE - {member_key(T1, ANA)}


# --- gcw_serve ----------------------------------------------------------------------------------


def _denied(conn: psycopg.Connection, statement: str | sql.Composed) -> None:
    with pytest.raises(errors.InsufficientPrivilege):
        conn.execute(statement)


def test_gcw_serve_reads_the_serving_views_and_nothing_else(served: Warehouse) -> None:
    found = served.execute(
        "SELECT n.nspname, c.relname FROM pg_class AS c "
        "JOIN pg_namespace AS n ON n.oid = c.relnamespace "
        "WHERE c.relkind IN ('r', 'v', 'm', 'p', 'f') "
        "AND n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'"
    )
    names = {f"{schema}.{name}" for schema, name in found}
    # what the refusals below are about must exist
    assert {"raw.messages", "raw.sender_consent", "enrich.message_tags", "serve.links"} <= names
    allowed = {f"serve.{view}" for view in role.VIEWS}
    with psycopg.connect(_serve_url(), autocommit=True) as conn:
        assert conn.execute("SELECT current_user").fetchone() == ("gcw_serve",)
        for schema, name in found:
            query = sql.SQL("SELECT * FROM {} LIMIT 0").format(
                sql.Identifier(str(schema), str(name))
            )
            if f"{schema}.{name}" in allowed:
                conn.execute(query)
            else:
                _denied(conn, query)


def test_gcw_serve_writes_only_usage_rows_without_choosing_their_time(served: Warehouse) -> None:
    with psycopg.connect(_serve_url(), autocommit=True) as conn:
        conn.execute("INSERT INTO serve.usage (outcome) VALUES ('refused')")
        for statement in (
            "INSERT INTO serve.usage (outcome, at) VALUES ('refused', '2000-01-01')",
            "UPDATE serve.usage SET outcome = 'ok'",
            "DELETE FROM serve.usage",
            "INSERT INTO serve.links (member_key, token_sha256) VALUES ('m', repeat('a', 64))",
            "UPDATE serve.serve_links SET revoked_at = now()",
            "INSERT INTO serve.go_live DEFAULT VALUES",
            "CREATE TABLE serve.probe (x int)",
            "CREATE TABLE public.probe (x int)",
            "CREATE SCHEMA probe",
            "CREATE TEMPORARY TABLE probe (x int)",
            "SELECT lo_create(0)",
            "CREATE ROLE gcw_probe",
        ):
            with pytest.raises((errors.InsufficientPrivilege, errors.UndefinedColumn)):
                conn.execute(statement)
        for wrong in (
            "INSERT INTO serve.usage (outcome) VALUES ('ok')",  # no link, no page
            "INSERT INTO serve.usage (outcome, page) VALUES ('refused', 'wrapped')",
        ):
            with pytest.raises(errors.CheckViolation):
                conn.execute(wrong)


def test_gcw_serve_has_no_way_into_another_database(served: Warehouse) -> None:
    reachable = served.execute(
        "SELECT datname FROM pg_database WHERE has_database_privilege('gcw_serve', datname, "
        "'CONNECT') OR has_database_privilege('gcw_serve', datname, 'TEMPORARY')"
    )
    assert reachable == [("gcw_test",)]
    assert served.execute(
        "SELECT count(*) FROM pg_auth_members WHERE member = 'gcw_serve'::regrole"
    ) == [(0,)]
    with pytest.raises(psycopg.OperationalError, match="permission denied for database"):
        psycopg.connect(make_conninfo(_serve_url(), dbname="postgres")).close()
    # the other roles keep the way in they had through PUBLIC
    for other in ("gcw_reader", "gcw_ask"):
        rows = served.execute(
            "SELECT has_database_privilege(oid, 'gcw_dev', 'CONNECT') FROM pg_roles "
            "WHERE rolname = %s",
            other,
        )
        assert rows in ([], [(True,)]), other


def test_serve_up_resets_what_gcw_serve_changed_about_itself(served: Warehouse) -> None:
    """PostgreSQL lets any role change its own settings and password; each serve-up undoes it."""
    with psycopg.connect(_serve_url(), autocommit=True) as conn:
        conn.execute("ALTER ROLE gcw_serve SET statement_timeout = 1")
        conn.execute("ALTER ROLE gcw_serve IN DATABASE gcw_test SET search_path = raw")
        conn.execute("ALTER ROLE gcw_serve PASSWORD 'changed'")
    password = role.new_password()
    role.ensure(served.url, password)
    assert served.execute(
        "SELECT count(*) FROM pg_db_role_setting WHERE setrole = 'gcw_serve'::regrole"
    ) == [(0,)]
    with psycopg.connect(make_conninfo(_serve_url(), password=password)) as conn:
        assert conn.execute("SELECT 1").fetchone() == (1,)


# --- links and access ----------------------------------------------------------------------------


def test_one_link_per_eligible_member_and_only_hashes_in_the_database(
    served: Warehouse, tmp_path: Path
) -> None:
    path = tmp_path / "invite.csv"
    first = links.invite(served.url, BASE, path)
    assert first == links.Invited(eligible=6, active_before=0, issued=6, without_token=0, in_file=6)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert {row["member_id"] for row in rows} == ELIGIBLE
    names = sorted(row["member_name"] for row in rows)
    # a shared name carries its thread; a formula-like one is neutralised
    assert names == sorted(
        [
            f"{ANA} (thread {T1})",
            f"{ANA} (thread {T2})",
            f"{OWNER} (thread {T1})",
            f"{OWNER} (thread {T2})",
            f"'{BO}",
            CY,
        ]
    )
    stored = str(served.execute("SELECT * FROM serve.links"))
    for row in rows:
        assert re.fullmatch(re.escape(BASE) + r"/\?k=[A-Za-z0-9_-]{43}", row["link"])
        token = row["link"].split("?k=")[1]
        assert token not in stored and _hash(token) in stored

    before = path.read_text(encoding="utf-8")
    again = links.invite(served.url, BASE, path)
    assert again == links.Invited(eligible=6, active_before=6, issued=0, without_token=0, in_file=6)
    assert path.read_text(encoding="utf-8") == before


def test_a_rerun_keeps_known_links_under_the_new_address(served: Warehouse, tmp_path: Path) -> None:
    path = tmp_path / "invite.csv"
    tokens = _issue(served, path)
    ana = member_key(T1, ANA)
    assert links.revoke(served.url, ana) == 1
    links.invite(served.url, "http://127.0.0.1:8601", path)
    text = path.read_text(encoding="utf-8")
    assert BASE not in text and tokens[ana] not in text
    assert all(token in text for key, token in tokens.items() if key != ana)

    path.unlink()  # tokens are nowhere else
    lost = links.invite(served.url, BASE, path)
    assert (lost.issued, lost.without_token, lost.in_file) == (0, 6, 0)


@pytest.mark.parametrize("content", ["name,link\n", "member_name,member_id,link\na,b,c\n", ""])
def test_a_file_invite_links_did_not_write_is_left_alone(
    served: Warehouse, tmp_path: Path, content: str
) -> None:
    path = tmp_path / "ledger.csv"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(links.InviteFileError):
        links.invite(served.url, BASE, path)
    assert path.read_text(encoding="utf-8") == content
    assert served.execute("SELECT count(*) FROM serve.links") == [(0,)]


def test_a_file_that_cannot_be_written_issues_nothing(served: Warehouse, tmp_path: Path) -> None:
    with pytest.raises(OSError):
        links.invite(served.url, BASE, tmp_path / "missing" / "invite.csv")
    assert served.execute("SELECT count(*) FROM serve.links") == [(0,)]


def test_a_link_reads_only_its_members_rows(served: Warehouse, tmp_path: Path) -> None:
    tokens = _issue(served, tmp_path / "invite.csv")
    mine = access.read(_serve_url(), _hash(tokens[member_key(T2, CY)]), *access.SCOPES)
    assert [row["member_name"] for row in mine.rows["serve_wrapped"]] == [CY]
    for view in access.SCOPES:
        assert {row["thread_id"] for row in mine.rows[view]} == {T2}, view
    text = str(mine.rows)
    assert BO not in text and LEE not in text


def test_a_view_without_a_scope_is_not_read(served: Warehouse, tmp_path: Path) -> None:
    token = next(iter(_issue(served, tmp_path / "invite.csv").values()))
    for view in ("serve_links", "serve_counted_messages", "links"):
        with pytest.raises(KeyError):
            access.read(_serve_url(), _hash(token), view)


def test_unknown_revoked_and_no_longer_consented_links_are_refused(
    served: Warehouse, tmp_path: Path
) -> None:
    tokens = _issue(served, tmp_path / "invite.csv")
    ana, bo = member_key(T1, ANA), member_key(T1, BO)
    links.revoke(served.url, ana)
    served.consent(T1, BO, "local")  # no consent-prune has run: refused all the same
    for hashed in (_hash(tokens[ana]), _hash(tokens[bo]), "0" * 64, ana, ""):
        with pytest.raises(access.Refused):
            access.read(_serve_url(), hashed, "serve_wrapped")


@pytest.mark.parametrize("token", ["", "a" * 42, "a" * 44, "a" * 42 + "!", "a" * 43 + "\n"])
def test_a_malformed_token_has_no_hash(token: str) -> None:
    assert access.token_hash(token) is None


# --- consent-prune -------------------------------------------------------------------------------


def _usage(
    warehouse: Warehouse, member: str, at: datetime | None = None, page: str = "wrapped"
) -> None:
    warehouse.execute(
        "INSERT INTO serve.usage (link_id, page, outcome, at) "
        "SELECT link_id, %s, 'ok', coalesce(%s, now()) FROM serve.links WHERE member_key = %s",
        page,
        at,
        member,
    )


def test_consent_prune_removes_a_revoked_members_links_and_usage(
    served: Warehouse,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    labels = tmp_path / "labels"
    labels.mkdir()
    monkeypatch.setenv("GCW_LABEL_DIR", str(labels))
    _issue(served, tmp_path / "invite.csv")
    ana, cy = member_key(T1, ANA), member_key(T2, CY)
    links.revoke(served.url, ana)  # an old, revoked link goes too
    links.invite(served.url, BASE, tmp_path / "invite.csv")
    _usage(served, ana)
    _usage(served, cy)
    links.revoke(served.url, cy)  # revoked but still consented: stays
    served.consent(T1, ANA, "no")
    count = "SELECT (SELECT count(*) FROM serve.links), (SELECT count(*) FROM serve.usage)"
    before = served.execute(count)
    assert before == [(7, 3)]  # Ana has a usage row on each of the two links

    for apply, mode in ((False, "dry run"), (True, "applied")):
        get_database_settings.cache_clear()
        assert consent_prune.run(apply=apply, start_db=lambda: None) == 0
        out = capsys.readouterr().out
        assert "invite links to prune: 2\nusage rows to prune: 2\n" in out
        assert f"mode: {mode}\n" in out and SENTINEL not in out
        assert served.execute(count) == (before if not apply else [(5, 1)])
    assert served.execute("SELECT count(*) FROM serve.links WHERE member_key = %s", ana) == [(0,)]


def test_consent_prune_without_links_needs_no_serving_view(served: Warehouse) -> None:
    served.execute("DROP VIEW serve.serve_links")
    served.execute("DROP VIEW serve.serve_wrapped")
    with psycopg.connect(served.url) as conn:
        assert links.prune(conn) == (0, 0)


# --- the targets ---------------------------------------------------------------------------------


class Fakes:
    """Docker compose and Tailscale, as the commands see them."""

    def __init__(self) -> None:
        self.compose: list[tuple[str, ...]] = []
        self.serving = False
        self.tunnel = False
        self.password = ""
        self.published = "127.0.0.1:8601\n"

    def run_compose(self, *arguments: str, env: dict[str, str] | None = None) -> str:
        self.compose.append(arguments)
        if arguments[0] == "up":
            assert env is not None
            self.serving, self.password = True, env["GCW_SERVE_PASSWORD"]
        elif arguments[0] == "rm":
            self.serving = False
        elif arguments[0] == "port":
            return self.published
        return "serve\n" if self.serving else ""

    def up(self, port: int) -> None:
        assert port == 8601
        self.tunnel = True

    def down(self) -> None:
        self.tunnel = False


@pytest.fixture
def fakes(served: Warehouse, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fakes:
    fake = Fakes()
    monkeypatch.setattr(commands, "_compose", fake.run_compose)
    monkeypatch.setattr(docker, "start_database", lambda: None)
    monkeypatch.setattr(tunnel, "require_cli", lambda: None)
    monkeypatch.setattr(tunnel, "host", lambda: BASE.removeprefix("https://"))
    monkeypatch.setattr(tunnel, "up", fake.up)
    monkeypatch.setattr(tunnel, "down", fake.down)
    monkeypatch.setattr(tunnel, "is_up", lambda port: fake.tunnel)
    monkeypatch.setenv("GCW_INVITE_FILE", str(tmp_path / "SENTINELPATH.csv"))
    monkeypatch.setenv("GCW_PUBLIC_URL", "")
    monkeypatch.setenv("GCW_SERVE_PORT", "8601")
    monkeypatch.setenv("GCW_OWNER_MEMBER", member_key(T1, OWNER))
    get_database_settings.cache_clear()
    return fake


def _lines(capsys: pytest.CaptureFixture[str]) -> list[str]:
    return capsys.readouterr().out.splitlines()


def test_go_live_then_go_dark_print_fixed_lines_only(
    served: Warehouse,
    fakes: Fakes,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert commands.run_go_live() == 0
    live = _lines(capsys)
    assert live == [
        "serve-up: ok",
        "eligible members: 6",
        "active links before: 0",
        "links issued: 6",
        "active links missing from the invite file: 0",
        "links in the invite file: 6",
        "invite-links: ok",
        "tunnel-up: ok",
        "serve: up",
        "tunnel: up",
        "links active: 6",
        "last usage event: none",
        "go-live: ok",
    ]
    assert fakes.compose[0] == ("up", "-d", "--build", "--wait", "serve")
    invite = (tmp_path / "SENTINELPATH.csv").read_text(encoding="utf-8")
    assert BASE in invite and fakes.password not in invite
    started = served.execute("SELECT started_at FROM serve.go_live")
    assert len(started) == 1

    _usage(served, member_key(T1, ANA), datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC))
    assert commands.run_serve_status() == 0
    assert "last usage event: 2026-01-02T03:04:05Z" in _lines(capsys)

    assert commands.run_revoke_link(member_key(T1, ANA)) == 0
    assert _lines(capsys) == ["links revoked: 1", "revoke-link: ok"]
    assert commands.run_revoke_link(member_key(T1, ANA)) == 1
    assert _lines(capsys) == [
        "links revoked: 0",
        "revoke-link: refused: that member has no active link",
    ]

    assert commands.run_go_dark() == 0
    dark = _lines(capsys)
    assert dark == [
        "links revoked: 5",
        "revoke-all: ok",
        "tunnel-down: ok",
        "serve-down: ok",
        "go-dark: ok",
    ]
    assert not fakes.serving and not fakes.tunnel

    # a later go-live leaves the window where the first one put it (D155)
    assert commands.run_go_live() == 0
    assert served.execute("SELECT started_at FROM serve.go_live") == started

    printed = "\n".join(live + dark + _lines(capsys)) + caplog.text
    tokens = re.findall(r"\?k=([A-Za-z0-9_-]{43})", invite)
    secrets_seen = [SENTINEL, "sentinelhost", ".ts.net", str(tmp_path), fakes.password, *tokens]
    for secret in (*secrets_seen, *ELIGIBLE):
        assert secret.lower() not in printed.lower()


def test_a_failed_tunnel_starts_no_window(
    served: Warehouse,
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail(port: int) -> None:
        raise tunnel.FunnelNotUp

    monkeypatch.setattr(tunnel, "up", fail)
    assert commands.run_go_live() == 1
    assert _lines(capsys)[-1] == f"go-live: refused: {tunnel.FunnelNotUp.reason}"
    assert served.execute("SELECT count(*) FROM serve.go_live") == [(0,)]


def test_go_dark_goes_on_when_a_step_fails(
    served: Warehouse,
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def broken() -> None:
        raise RuntimeError(f"{SENTINEL} detail")

    monkeypatch.setattr(docker, "start_database", broken)
    fakes.serving = fakes.tunnel = True
    assert commands.run_go_dark() == 1
    assert _lines(capsys) == [
        "revoke-all: failed at docker (RuntimeError)",
        "tunnel-down: ok",
        "serve-down: ok",
        "go-dark: failed",
    ]
    assert not fakes.serving and not fakes.tunnel


def test_tunnel_up_refuses_while_serve_is_not_running(
    fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    assert commands.run_tunnel_up() == 1
    assert _lines(capsys) == [
        "tunnel-up: refused: the serve container is not running (make serve-up)"
    ]
    assert not fakes.tunnel


def test_tunnel_up_publishes_only_the_port_serve_holds(
    fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes.serving = True
    fakes.published = "127.0.0.1:8700\n"  # started under another GCW_SERVE_PORT
    assert commands.run_tunnel_up() == 1
    assert not fakes.tunnel
    fakes.published = "127.0.0.1:8601\n"
    capsys.readouterr()
    assert commands.run_tunnel_up() == 0
    assert fakes.tunnel and _lines(capsys) == ["tunnel-up: ok"]


def test_a_tailscale_error_does_not_hide_the_rest_of_the_status(
    fakes: Fakes, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(port: int) -> bool:
        raise tunnel.TunnelError

    monkeypatch.setattr(tunnel, "is_up", broken)
    assert commands.run_serve_status() == 0
    assert _lines(capsys)[:3] == ["serve: down", "tunnel: unknown", "links active: 0"]


# --- usage-summary -------------------------------------------------------------------------------


def test_usage_summary_counts_a_planted_log(
    served: Warehouse, fakes: Fakes, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert commands.run_usage_summary() == 1
    assert _lines(capsys) == ["usage-summary: refused: no go-live has started the usage window"]

    _issue(served, tmp_path / "invite.csv")
    start = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
    served.execute("INSERT INTO serve.go_live (started_at) VALUES (%s)", start)
    served.execute("UPDATE serve.links SET created_at = %s", start - timedelta(days=1))
    day = timedelta(days=1)
    second = timedelta(seconds=1)
    for member, at, page in (
        (member_key(T1, ANA), start, "wrapped"),  # the first instant counts
        (member_key(T2, ANA), start + 8 * day, "activity"),  # the same person, second week
        (member_key(T1, BO), start + 7 * day - second, "wrapped"),  # still days 1-7
        (member_key(T2, CY), start + 7 * day, "wrapped"),  # days 8-14
        (member_key(T2, CY), start + 14 * day - second, "activity"),
        (member_key(T2, CY), start + 14 * day, "wrapped"),  # after the window
        (member_key(T1, BO), start - second, "activity"),  # before it
        (member_key(T1, OWNER), start + day, "wrapped"),  # the owner, under either link
        (member_key(T2, OWNER), start + 9 * day, "activity"),
    ):
        _usage(served, member, at, page)
    for at in (start + day, start + 13 * day, start + 15 * day):
        served.execute("INSERT INTO serve.usage (outcome, at) VALUES ('refused', %s)", at)

    assert commands.run_usage_summary() == 0
    assert _lines(capsys) == [
        "links issued: 4",  # six made, the owner's two left out
        "active members, total: 3",  # Ana, Bo, Cy
        "active members, days 1-7: 2",  # Ana, Bo
        "active members, days 8-14: 2",  # Ana, Cy
        "page loads, activity: 2",
        "page loads, wrapped: 3",
        "refused requests: 2",
        "usage-summary: ok",
    ]


@pytest.mark.parametrize(
    ("owner", "reason"),
    [
        ("", "GCW_OWNER_MEMBER is not set"),
        ("f" * 32, "GCW_OWNER_MEMBER matches no member"),
    ],
)
def test_usage_summary_refuses_without_a_known_owner(
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    owner: str,
    reason: str,
) -> None:
    monkeypatch.setenv("GCW_OWNER_MEMBER", owner)
    assert commands.run_usage_summary() == 1
    assert _lines(capsys) == [f"usage-summary: refused: {reason}"]
