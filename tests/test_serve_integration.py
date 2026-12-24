"""Serve mode against gcw_test (D154, D155): the role, the views, the access function, the links,
consent-prune, the usage counts and every target's output. Docker and Tailscale are faked: they are
the external boundaries. The pages are in test_serve_pages_integration.py.
"""

import csv
import re
import stat
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest
from psycopg import errors, sql
from psycopg.conninfo import make_conninfo

from gcwrapped import consent_prune, docker
from gcwrapped.config import ServeSettings, get_database_settings
from gcwrapped.serve import access, commands, links, role, tunnel, usage
from serve_support import (
    ANA,
    BO,
    CY,
    LEE,
    MODELS,
    NIA,
    OWNER,
    REFERENCES,
    SENTINEL,
    T1,
    T2,
    TEXT,
    TITLES,
    ZED,
    Warehouse,
    member_key,
    model_sql,
    served,
)
from tailscale_stub import FakeTailscale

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
    "serve_thread": {
        "thread_id",
        "messages",
        "members",
        "sessions",
        "median_reply_seconds",
        "thread_title",
    },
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


def _titles(warehouse: Warehouse) -> dict[object, object]:
    return dict(warehouse.execute("SELECT thread_id, thread_title FROM serve.serve_thread"))  # type: ignore[arg-type]


def test_each_thread_has_its_own_chat_name(served: Warehouse) -> None:
    assert _titles(served) == TITLES


def test_the_chat_name_is_the_newest_counted_messages_that_has_one(served: Warehouse) -> None:
    def retitle(title: str | None, where: str, *params: object) -> None:
        query = f"UPDATE analytics.fct_messages SET thread_title = %s {where}"
        served.execute(query, title, *params)

    def newest(title: str | None, sender: str) -> None:
        """Retitle one of the sender's messages in T1 and make it the thread's newest."""
        served.execute(
            "UPDATE analytics.fct_messages SET thread_title = %s, sent_at = "
            "(SELECT max(sent_at) + interval '1 minute' FROM analytics.fct_messages) "
            "WHERE message_key = (SELECT max(message_key) FROM analytics.fct_messages "
            "WHERE thread_id = %s AND sender_name = %s)",
            title,
            T1,
            sender,
        )

    newest("SENTINELCHAT renamed", LEE)  # consent local is counted
    assert _titles(served)[T1] == "SENTINELCHAT renamed"
    newest("  ", ANA)  # a blank title is passed over
    assert _titles(served)[T1] == "SENTINELCHAT renamed"
    newest("SENTINELCHAT declined", NIA)  # never read from an excluded sender's rows
    newest("SENTINELCHAT unanswered", ZED)
    assert _titles(served) == {T1: "SENTINELCHAT renamed", T2: TITLES[T2]}
    retitle(None, "WHERE thread_id = %s", T1)
    assert _titles(served)[T1] is None
    assert served.execute("SELECT count(*) FROM serve.serve_thread") == [(2,)]


def test_the_dbt_check_rejects_another_chats_name(served: Warehouse) -> None:
    check = (MODELS.parent / "tests" / "serve_relations_are_consented.sql").read_text("utf-8")
    check = check.replace(
        "{{ member_key('thread_id', 'sender_name') }}", "md5(thread_id || '-' || sender_name)"
    )
    for reference, relation in REFERENCES.items():
        check = check.replace("{{ " + reference + " }}", relation)
    assert served.execute(check.replace("%", "%%")) == []
    # a view that served every thread the other thread's name
    served.execute(
        "CREATE OR REPLACE VIEW serve.serve_thread AS "
        + model_sql("serve/serve_thread").replace(
            "c.thread_id = totals.thread_id", "c.thread_id <> totals.thread_id"
        )
    )
    assert sorted(served.execute(check.replace("%", "%%"))) == [
        ("serve_thread title", T1),
        ("serve_thread title", T2),
    ]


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
        assert handle.readline() == "member_name,member_id,chat,link\n"
        handle.seek(0)
        rows = list(csv.DictReader(handle))
    assert {row["member_id"] for row in rows} == ELIGIBLE
    # each member's own chat; a formula-like title is neutralised
    chats = {T1: TITLES[T1], T2: f"'{TITLES[T2]}"}
    assert {row["member_id"]: row["chat"] for row in rows} == {
        key: chats[T1 if key in {member_key(T1, n) for n in (OWNER, ANA, BO)} else T2]
        for key in ELIGIBLE
    }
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


def _old_form(path: Path) -> str:
    """Rewrite the invite file as invite-links wrote it before D157, with no chat column."""
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(("member_name", "member_id", "link"))
        writer.writerows((r["member_name"], r["member_id"], r["link"]) for r in rows)
    return path.read_text(encoding="utf-8")


def test_an_old_invite_file_is_upgraded_with_the_same_links(
    served: Warehouse, tmp_path: Path
) -> None:
    path = tmp_path / "invite.csv"
    tokens = _issue(served, path)
    new = path.read_text(encoding="utf-8")
    old = _old_form(path)
    assert "SENTINELCHAT" not in old
    stored = served.execute("SELECT * FROM serve.links ORDER BY link_id")

    upgraded = links.invite(served.url, BASE, path)
    assert upgraded == links.Invited(
        eligible=6, active_before=6, issued=0, without_token=0, in_file=6
    )
    assert path.read_text(encoding="utf-8") == new
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert served.execute("SELECT * FROM serve.links ORDER BY link_id") == stored
    for token in tokens.values():
        assert access.read(_serve_url(), _hash(token), "serve_wrapped").rows["serve_wrapped"]


def test_a_chat_name_with_line_breaks_leaves_a_file_that_reads_back(
    served: Warehouse, tmp_path: Path
) -> None:
    served.execute("UPDATE analytics.fct_messages SET thread_title = %s", 'a,"b"\r\nc\rd')
    path = tmp_path / "invite.csv"
    tokens = _issue(served, path)
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1 + len(tokens)
    assert links.invite(served.url, BASE, path).without_token == 0


def test_a_chat_without_a_name_has_an_empty_cell(served: Warehouse, tmp_path: Path) -> None:
    served.execute("UPDATE analytics.fct_messages SET thread_title = NULL")
    path = tmp_path / "invite.csv"
    _issue(served, path)
    with path.open(newline="", encoding="utf-8") as handle:
        assert {row["chat"] for row in csv.DictReader(handle)} == {""}


@pytest.mark.parametrize(
    "content",
    [
        "name,link\n",
        "member_name,member_id,link\na,b,c\n",
        "",
        # a row of the other form's width, under either header
        f"member_name,member_id,link\na,b,c,{BASE}/?k={'a' * 43}\n",
        f"member_name,member_id,chat,link\na,b,{BASE}/?k={'a' * 43}\n",
        f"member_name,member_id,link,chat\na,b,c,{BASE}/?k={'a' * 43}\n",
    ],
)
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
    assert [row["thread_title"] for row in mine.rows["serve_thread"]] == [TITLES[T2]]
    assert TITLES[T1] not in text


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
        elif arguments[0] == "exec":
            assert arguments[1:3] == ("-T", "serve")
            assert arguments[-2:] == ("-m", "gcwrapped.serve.check")
            try:
                access.check(make_conninfo(_serve_url(), password=self.password))
            except Exception:
                return "failed\n"
            return "ok\n"
        return "serve\n" if self.serving else ""

    def up(self, port: int) -> None:
        assert port == 8601
        self.tunnel = True

    def down(self, port: int) -> bool:
        assert port == 8601
        self.tunnel = False
        return True


@pytest.fixture
def host(served: Warehouse, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fakes:
    """Docker faked and the targets' settings; Tailscale is left to the test."""
    fake = Fakes()
    monkeypatch.setattr(commands, "_compose", fake.run_compose)
    monkeypatch.setattr(docker, "start_database", lambda: None)
    monkeypatch.setenv("GCW_INVITE_FILE", str(tmp_path / "SENTINELPATH.csv"))
    monkeypatch.setenv("GCW_PUBLIC_URL", "")
    monkeypatch.setenv("GCW_SERVE_PORT", "8601")
    monkeypatch.setenv("GCW_OWNER_MEMBER", member_key(T1, OWNER))
    get_database_settings.cache_clear()
    return fake


@pytest.fixture
def fakes(host: Fakes, monkeypatch: pytest.MonkeyPatch) -> Fakes:
    fake = host
    monkeypatch.setattr(tunnel, "require_cli", lambda: None)
    monkeypatch.setattr(tunnel, "host", lambda: BASE.removeprefix("https://"))
    monkeypatch.setattr(tunnel, "require_off_or_own", lambda port: None)
    monkeypatch.setattr(tunnel, "up", fake.up)
    monkeypatch.setattr(tunnel, "down", fake.down)
    monkeypatch.setattr(tunnel, "is_up", lambda port: fake.tunnel)
    return fake


def _lines(capsys: pytest.CaptureFixture[str]) -> list[str]:
    return capsys.readouterr().out.splitlines()


def _window_lines(started: list[tuple[object, ...]], state: str) -> list[str]:
    start = started[0][0]
    assert isinstance(start, datetime)
    times = (start, start.astimezone(UTC) + timedelta(days=14))
    first, last = (at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") for at in times)
    return [f"window start: {first}", f"window end: {last}", f"window: {state}"]


def test_go_live_then_go_dark_print_fixed_lines_only(
    served: Warehouse,
    fakes: Fakes,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert commands.run_go_live() == 0
    live = _lines(capsys)
    started = served.execute("SELECT started_at FROM serve.go_live")
    assert len(started) == 1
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
        *_window_lines(started, "open"),
        "pages: ok",
        "go-live: ok",
    ]
    assert fakes.compose[:2] == [
        ("build", "serve"),
        ("up", "-d", "--no-build", "--wait", "serve"),
    ]
    invite = (tmp_path / "SENTINELPATH.csv").read_text(encoding="utf-8")
    assert BASE in invite and fakes.password not in invite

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


def test_a_failed_build_leaves_the_running_password_working(
    served: Warehouse,
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    password = role.new_password()
    role.ensure(served.url, password)
    called: list[str] = []

    def fail_build(*arguments: str, env: dict[str, str] | None = None) -> str:
        called.append(arguments[0])
        if arguments[0] == "build":
            raise subprocess.CalledProcessError(1, "docker", stderr=SENTINEL)
        return fakes.run_compose(*arguments, env=env)

    monkeypatch.setattr(commands, "_compose", fail_build)
    assert commands.run_serve_up() == 1
    assert _lines(capsys) == ["serve-up: failed at build (CalledProcessError)"]
    assert called == ["build"]
    with psycopg.connect(make_conninfo(_serve_url(), password=password)) as conn:
        assert conn.execute("SELECT current_user").fetchone() == ("gcw_serve",)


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


# --- whose Funnel it is (D160): the real tunnel module over a stubbed `tailscale` ----------------

OFF = "funnel --https=443 off"


@pytest.fixture
def funnel(host: Fakes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeTailscale:
    directory = tmp_path / "tailscale-stub"
    directory.mkdir()
    monkeypatch.setenv("PATH", str(directory))
    fake = FakeTailscale(directory)
    fake.after_up(fake.funnel(8601))
    return fake


@pytest.mark.parametrize("before", [None, FakeTailscale.funnel(8601)], ids=["off", "own"])
def test_go_live_and_go_dark_act_on_a_funnel_that_is_off_or_ours(
    host: Fakes,
    funnel: FakeTailscale,
    capsys: pytest.CaptureFixture[str],
    before: dict[str, object] | None,
) -> None:
    funnel.published(before)
    assert commands.run_go_live() == 0
    assert {"tunnel-up: ok", "tunnel: up"} <= set(_lines(capsys))
    assert funnel.changes() == ["funnel --bg --https=443 8601"]
    assert commands.run_go_dark() == 0
    assert "tunnel: skipped (another port)" not in _lines(capsys)
    assert funnel.changes()[-1] == OFF


@pytest.mark.parametrize(
    ("state", "code", "tunnel_lines", "last"),
    [
        ("other", 0, ["tunnel: skipped (another port)", "tunnel-down: ok"], "go-dark: ok"),
        (
            "unreadable",
            1,
            ["tunnel-down: refused: the Funnel status could not be read"],
            "go-dark: failed",
        ),
    ],
)
def test_go_dark_revokes_and_removes_serve_while_leaving_the_funnel(
    served: Warehouse,
    host: Fakes,
    funnel: FakeTailscale,
    capsys: pytest.CaptureFixture[str],
    state: str,
    code: int,
    tunnel_lines: list[str],
    last: str,
) -> None:
    assert commands.run_go_live() == 0
    capsys.readouterr()
    if state == "other":
        funnel.published(funnel.funnel(8700))
    else:
        funnel.unreadable()
    assert commands.run_go_dark() == code
    assert _lines(capsys) == [
        "links revoked: 6",
        "revoke-all: ok",
        *tunnel_lines,
        "serve-down: ok",
        last,
    ]
    assert OFF not in funnel.changes()
    assert not host.serving
    assert served.execute("SELECT count(*) FROM serve.links WHERE revoked_at IS NULL") == [(0,)]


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
        "window start: 2026-03-01T12:00:00Z",
        "window end: 2026-03-15T12:00:00Z",
        "window: over",
        "links issued: 4",  # six made, the owner's two left out
        "active members, total: 3",  # Ana, Bo, Cy
        "active members, days 1-7: 2",  # Ana, Bo
        "active members, days 8-14: 2",  # Ana, Cy
        "page loads, activity: 2",
        "page loads, wrapped: 3",
        "refused requests: 2",
        "usage-summary: ok",
    ]


@pytest.mark.parametrize(("age", "state"), [(0, "open"), (14, "over")])
def test_usage_summary_says_whether_the_window_is_over(
    served: Warehouse, fakes: Fakes, capsys: pytest.CaptureFixture[str], age: int, state: str
) -> None:
    served.execute(
        "INSERT INTO serve.go_live (started_at) VALUES (now() - make_interval(days => %s))", age
    )
    assert commands.run_usage_summary() == 0
    assert f"window: {state}" in _lines(capsys)


# --- the window in go-live and serve-status -------------------------------------------------------


def _plant_ended(warehouse: Warehouse) -> list[tuple[object, ...]]:
    warehouse.execute(
        "INSERT INTO serve.go_live (started_at) VALUES (now() - make_interval(days => 14))"
    )
    return warehouse.execute("SELECT started_at FROM serve.go_live")


def test_go_live_into_an_ended_window_says_so_until_the_window_is_reset(
    served: Warehouse, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    planted = _plant_ended(served)
    assert commands.run_go_live() == 0
    printed = _lines(capsys)
    assert printed[-6:] == [
        *_window_lines(planted, "over"),
        "pages: ok",
        commands.NOT_COUNTED,
        "go-live: ok",
    ]
    assert served.execute("SELECT started_at FROM serve.go_live") == planted

    assert commands.run_reset_window() == 0
    capsys.readouterr()
    assert commands.run_go_live() == 0
    printed = _lines(capsys)
    assert "window: open" in printed
    assert commands.NOT_COUNTED not in printed


def test_serve_status_on_an_ended_window_says_over_and_no_more(
    served: Warehouse, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    planted = _plant_ended(served)
    assert commands.run_serve_status() == 0
    assert _lines(capsys)[-5:] == [
        *_window_lines(planted, "over"),
        "pages: down",
        "serve-status: ok",
    ]


def test_serve_status_before_any_go_live(
    served: Warehouse, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    assert commands.run_serve_status() == 0
    printed = _lines(capsys)
    assert printed[-3:] == ["window: not started", "pages: down", "serve-status: ok"]
    assert not [line for line in printed if line.startswith(("window start", "window end"))]


def test_a_failed_window_read_does_not_hide_the_rest_of_the_status(
    served: Warehouse,
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    def broken(url: str) -> usage.Window | None:
        raise RuntimeError(f"{SENTINEL} detail")

    monkeypatch.setattr(usage, "window", broken)
    assert commands.run_serve_status() == 0
    printed = _lines(capsys)
    assert printed == [
        "serve: down",
        "tunnel: down",
        "links active: 0",
        "last usage event: none",
        "window: unknown",
        "pages: down",
        "serve-status: ok",
    ]
    assert SENTINEL not in "\n".join(printed) + caplog.text


# --- reset-window (D158) --------------------------------------------------------------------------


def _start(warehouse: Warehouse) -> list[tuple[object, ...]]:
    return warehouse.execute("SELECT started_at FROM serve.go_live")


def _refused(warehouse: Warehouse) -> None:
    warehouse.execute("INSERT INTO serve.usage (outcome) VALUES ('refused')")


def test_reset_window_passes_owner_and_refused_rows_and_the_next_go_live_starts_anew(
    served: Warehouse,
    fakes: Fakes,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert commands.run_go_live() == 0
    first = _start(served)
    for thread in (T1, T2):  # the owner, under either link
        _usage(served, member_key(thread, OWNER))
    _refused(served)
    stored = "SELECT (SELECT count(*) FROM serve.links), (SELECT count(*) FROM serve.usage)"
    before = served.execute(stored)
    capsys.readouterr()

    assert commands.run_reset_window() == 0
    reset = _lines(capsys)
    assert reset == ["usage rows of members: 0", "window: reset", "reset-window: ok"]
    assert _start(served) == [] and served.execute(stored) == before  # only the start goes
    assert commands.run_usage_summary() == 1
    assert _lines(capsys) == ["usage-summary: refused: no go-live has started the usage window"]

    assert commands.run_reset_window() == 0
    assert _lines(capsys) == ["usage rows of members: 0", "window: not started", "reset-window: ok"]

    assert commands.run_go_live() == 0
    second = _start(served)
    assert len(second) == 1 and second != first
    assert commands.run_go_live() == 0
    assert _start(served) == second

    printed = "\n".join(reset) + caplog.text
    for secret in (SENTINEL, *ELIGIBLE):
        assert secret not in printed


@pytest.mark.parametrize("case", ["now", "before the window", "revoked link"])
def test_reset_window_refuses_once_a_member_has_used_a_link(
    served: Warehouse,
    fakes: Fakes,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    case: str,
) -> None:
    _issue(served, tmp_path / "invite.csv")
    links.start_window(served.url)
    started = _start(served)
    ana = member_key(T1, ANA)
    at = datetime(2000, 1, 1, tzinfo=UTC) if case == "before the window" else None
    _usage(served, ana, at)
    _usage(served, member_key(T2, CY), at, "activity")
    _usage(served, member_key(T1, OWNER))
    _refused(served)
    if case == "revoked link":
        links.revoke(served.url)

    assert commands.run_reset_window() == 1
    assert _lines(capsys) == [
        "usage rows of members: 2",
        "reset-window: refused: a member has already used a link, so the window stays",
    ]
    assert _start(served) == started


@pytest.mark.parametrize(
    ("owner", "reason"),
    [
        ("", "GCW_OWNER_MEMBER is not set"),
        ("f" * 32, "GCW_OWNER_MEMBER matches no member"),
    ],
)
def test_reset_window_refuses_without_a_known_owner(
    served: Warehouse,
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    owner: str,
    reason: str,
) -> None:
    links.start_window(served.url)
    monkeypatch.setenv("GCW_OWNER_MEMBER", owner)
    assert commands.run_reset_window() == 1
    assert _lines(capsys) == [f"reset-window: refused: {reason}"]
    assert len(_start(served)) == 1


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
