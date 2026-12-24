"""Dashboard tests against the built warehouse (synthetic data only).

These need gcw_dev after `gcw migrate`, `gcw ingest`, `dbt build`, `gcw consent-load` and a second
`dbt build` (the reader-visible marts hold opted-in senders only, D128), the gcw_reader role and
GCW_ASK_PASSWORD, so they carry the `warehouse` marker instead of `integration` (which runs before
dbt in CI).
"""

import re
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
import pytest
import streamlit as st
from psycopg import errors
from psycopg.conninfo import make_conninfo
from streamlit import net_util
from streamlit.testing.v1 import AppTest

from ask_permissions import assert_reads_only_the_listed_relations, assert_writes_nothing
from gcwrapped.config import get_dashboard_settings
from gcwrapped.dashboard import ask, ask_role, queries
from gcwrapped.db import database_url
from gcwrapped.load import member_key_sql
from gcwrapped.serve import role as serve_role
from synthetic.instagram import SYNTHETIC_THREAD_IDS, THREADS
from test_serve_integration import ALLOWED_COLUMNS

pytestmark = pytest.mark.warehouse

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "dashboard" / "app.py"
WRAPPED_PAGE = ROOT / "dashboard" / "views" / "wrapped.py"
SENTINEL = "sentinel-pw-7f3a9c"


@pytest.fixture(scope="module")
def reader_url() -> str:
    return get_dashboard_settings().dashboard_database_url.get_secret_value()


@pytest.fixture(scope="module")
def thread_id(reader_url: str) -> str:
    threads = queries.list_threads(reader_url)
    assert not threads.empty, "run ingest, dbt build, consent-load and dbt build first"
    return str(threads["thread_id"].iloc[0])


def test_list_threads(reader_url: str) -> None:
    threads = queries.list_threads(reader_url)
    assert list(threads.columns) == ["thread_id", "messages"]
    assert not threads.empty


def test_daily_activity(reader_url: str, thread_id: str) -> None:
    frame = queries.daily_activity(thread_id, reader_url)
    assert list(frame.columns) == [
        "activity_date",
        "messages",
        "active_members",
        "sessions_started",
    ]
    assert not frame.empty


def test_member_leaderboard(reader_url: str, thread_id: str) -> None:
    frame = queries.member_leaderboard(thread_id, reader_url)
    assert list(frame.columns) == [
        "member_name",
        "messages",
        "words",
        "median_reply_seconds",
        "p90_reply_seconds",
        "top_reaction_given",
        "top_reaction_received",
    ]
    assert not frame.empty


def test_sessions(reader_url: str, thread_id: str) -> None:
    frame = queries.sessions(thread_id, reader_url)
    assert list(frame.columns) == [
        "session_index",
        "started_at",
        "ended_at",
        "duration_seconds",
        "message_count",
        "turn_count",
        "participant_count",
    ]
    assert not frame.empty


def test_hour_of_day_covers_all_hours(reader_url: str, thread_id: str) -> None:
    frame = queries.hour_of_day(thread_id, reader_url)
    assert list(frame.columns) == ["hour_of_day", "messages"]
    assert frame["hour_of_day"].tolist() == list(range(24))
    assert frame["messages"].sum() > 0


def test_median_reply_seconds(reader_url: str, thread_id: str) -> None:
    value = queries.median_reply_seconds(thread_id, reader_url)
    assert value is not None
    assert value >= 0


def test_unknown_thread_is_empty_not_an_error(reader_url: str) -> None:
    assert queries.daily_activity("no-such-thread", reader_url).empty
    assert queries.median_reply_seconds("no-such-thread", reader_url) is None


@pytest.mark.parametrize(
    ("schema", "relation"),
    [
        ("raw", "raw.messages"),
        ("staging", "staging.stg_instagram__messages"),
        ("staging", "staging.int_messages_sessionized"),
        ("enrich", "enrich.message_tags"),
    ],
)
def test_reader_is_denied_the_text_bearing_schemas(
    reader_url: str, schema: str, relation: str
) -> None:
    # A fresh connection per case: a failed statement aborts the transaction.
    with (
        psycopg.connect(reader_url) as conn,
        pytest.raises(errors.InsufficientPrivilege, match=f"permission denied for schema {schema}"),
    ):
        conn.execute(f"SELECT 1 FROM {relation} LIMIT 1")


def test_reader_has_usage_on_analytics_only(reader_url: str) -> None:
    with psycopg.connect(reader_url) as conn:
        rows = conn.execute(
            "SELECT s, has_schema_privilege(s, 'USAGE') "
            "FROM unnest(ARRAY['analytics', 'staging', 'raw']) AS s"
        ).fetchall()
    assert dict(rows) == {"analytics": True, "staging": False, "raw": False}


def test_no_staging_relation_lives_in_analytics(reader_url: str) -> None:
    # pg_class is readable by every role, so this sees relations the reader cannot select from.
    with psycopg.connect(reader_url) as conn:
        rows = conn.execute(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'analytics' AND c.relname ~ '^(stg|int)_'"
        ).fetchall()
    assert rows == []


def test_reader_can_read_marts(reader_url: str) -> None:
    with psycopg.connect(reader_url) as conn:
        row = conn.execute("SELECT count(*) FROM analytics.fct_consented_messages").fetchone()
    assert row is not None
    assert row[0] > 0


# D128: each of these is checked by dbt/tests/reader_relations_are_consented.sql (the tag
# aggregates through fct_message_tags). A new reader grant needs its check there and its name here.
READER_RELATIONS = {
    "analytics.agg_activity_daily",
    "analytics.agg_member_activity",
    "analytics.agg_tags_by_sender",
    "analytics.agg_tags_by_thread",
    "analytics.fct_consented_messages",
    "analytics.fct_sessions",
    "analytics.mart_member_wrapped",
}


def test_the_reader_can_read_exactly_the_consent_gated_relations(reader_url: str) -> None:
    with psycopg.connect(reader_url) as conn:
        rows = conn.execute(
            "SELECT n.nspname || '.' || c.relname FROM pg_class AS c "
            "JOIN pg_namespace AS n ON n.oid = c.relnamespace "
            "WHERE c.relkind IN ('r', 'v', 'm', 'p', 'f') "
            "AND n.nspname !~ '^pg_' AND n.nspname <> 'information_schema' "
            "AND has_any_column_privilege(c.oid, 'SELECT')"
        ).fetchall()
    assert {name for (name,) in rows} == READER_RELATIONS


@pytest.mark.parametrize("relation", ["fct_messages", "dim_members", "fct_reactions"])
def test_the_reader_is_denied_the_relations_that_hold_every_sender(
    reader_url: str, relation: str
) -> None:
    denied = f"permission denied for table {relation}"
    with (
        psycopg.connect(reader_url) as conn,
        pytest.raises(errors.InsufficientPrivilege, match=denied),
    ):
        conn.execute(f"SELECT 1 FROM analytics.{relation} LIMIT 1")


def test_a_dbt_build_alone_grants_gcw_ask_its_dbt_relations() -> None:
    # In CI nothing else has granted anything in gcw_dev when this runs: these grants are dbt's.
    with psycopg.connect(database_url()) as conn:
        for relation in ask_role.RELATIONS:
            if relation.startswith("analytics."):
                row = conn.execute(
                    "SELECT has_table_privilege('gcw_ask', %s, 'SELECT'), "
                    "has_schema_privilege('gcw_ask', 'analytics', 'USAGE')",
                    (relation,),
                ).fetchone()
                assert row == (True, True), relation


@pytest.mark.parametrize("view", ["ask_messages", "ask_message_embeddings"])
def test_the_views_gcw_ask_reads_filter_with_their_owners_rights(view: str) -> None:
    # D131: security_barrier set, security_invoker not (gcw_ask would need the tables behind)
    with psycopg.connect(database_url()) as conn:
        row = conn.execute(
            "SELECT c.relkind::text, c.reloptions, pg_get_userbyid(c.relowner) = current_user "
            "FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'analytics' AND c.relname = %s",
            (view,),
        ).fetchone()
    assert row == ("v", ["security_barrier=true"], True)


def test_gcw_ask_on_the_built_warehouse_reads_the_listed_relations_and_writes_nothing() -> None:
    ask_role.ensure(database_url(), ask_role.require_password())
    assert_reads_only_the_listed_relations(database_url(), ask.database_url())
    assert_writes_nothing(database_url(), ask.database_url())


def test_reader_reads_the_wrapped_mart(reader_url: str) -> None:
    # The real mart, through the role the page uses. It is empty until a consent ledger is loaded.
    frame = queries.wrapped_profiles(reader_url)
    assert tuple(frame.columns) == queries.WRAPPED_COLUMNS


def test_the_wrapped_page_runs_against_the_real_mart(
    reader_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DASHBOARD_DATABASE_URL", reader_url)
    get_dashboard_settings.cache_clear()
    at = AppTest.from_file(str(WRAPPED_PAGE), default_timeout=60).run()
    assert not at.exception and not at.error
    get_dashboard_settings.cache_clear()


def test_reader_reads_the_tag_aggregates_but_not_per_message_tags(reader_url: str) -> None:
    with psycopg.connect(reader_url) as conn:
        for mart in ("agg_tags_by_thread", "agg_tags_by_sender"):
            assert conn.execute(f"SELECT count(*) FROM analytics.{mart}").fetchone() is not None
    with (
        psycopg.connect(reader_url) as conn,
        pytest.raises(errors.InsufficientPrivilege, match="permission denied for table"),
    ):
        conn.execute("SELECT 1 FROM analytics.fct_message_tags LIMIT 1")


def test_no_mart_the_reader_can_see_has_a_content_column(reader_url: str) -> None:
    with psycopg.connect(reader_url) as conn:
        rows = conn.execute(
            "SELECT table_name FROM information_schema.columns "
            "WHERE table_schema = 'analytics' AND column_name = 'content'"
        ).fetchall()
    assert rows == []


def test_the_only_urls_streamlit_requests_are_at_the_host_the_dashboard_blocks() -> None:
    # D132: compose maps that host to 127.0.0.1, so an upgrade that puts another URL in
    # net_util.py has to fail here. These three are text that nothing requests (D133).
    not_requested = {
        "http://www.apache.org/licenses/LICENSE-2.0",  # the licence comment
        "https://docs.streamlit.io/",  # a help link that a warning prints
        "https://stackoverflow.com/a/28950776",  # a source credit in a docstring
    }
    source = Path(net_util.__file__).read_text(encoding="utf-8")
    urls = re.findall(r"https?://[^\s\"'<>)]+", source)
    assert not_requested <= set(urls)
    hosts = [urlsplit(url).hostname for url in urls if url not in not_requested]
    assert hosts and set(hosts) == {"checkip.amazonaws.com"}
    requested = re.findall(r"(?<!def )_make_blocking_http_get\((\w+)", source)
    assert requested == ["_AWS_CHECK_IP", "_AWS_CHECK_IP_HTTPS"]


def test_error_details_are_disabled_in_streamlit_config() -> None:
    config = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert config["client"]["showErrorDetails"] is False


def _rendered_text(at: AppTest) -> str:
    """Everything the app put on the page, plus any exception element Streamlit would show."""
    elements = (*at.error, *at.exception, *at.info, *at.markdown, *at.caption)
    return " | ".join(str(el.value) for el in elements)


@pytest.fixture
def fresh_app_state(monkeypatch: pytest.MonkeyPatch) -> object:
    """No cached query results or settings from other tests, and none left behind."""
    for var in ("DASHBOARD_DATABASE_URL", "GCW_DB_NAME", "GCW_READER_PASSWORD"):
        monkeypatch.delenv(var, raising=False)
    st.cache_data.clear()
    get_dashboard_settings.cache_clear()
    yield None
    st.cache_data.clear()
    get_dashboard_settings.cache_clear()


@pytest.mark.usefixtures("fresh_app_state")
def test_invalid_config_shows_a_fixed_message_and_no_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The port is not an integer, so pydantic's validation error would quote the input value.
    monkeypatch.setenv("GCW_DB_NAME", "gcw_dev")
    monkeypatch.setenv("GCW_READER_PASSWORD", SENTINEL)
    monkeypatch.setenv("POSTGRES_PORT", f"{SENTINEL}-port")
    monkeypatch.setenv("DASHBOARD_DATABASE_URL", f"postgresql://gcw_reader:{SENTINEL}@h/other")

    at = AppTest.from_file(str(APP), default_timeout=60).run()

    assert not at.exception
    assert [e.value for e in at.error] == [
        "The dashboard could not load its data. Check the database settings and that the "
        "database is running, then reload. Details are in the server logs."
    ]
    assert SENTINEL not in _rendered_text(at)
    assert not at.metric


@pytest.mark.usefixtures("fresh_app_state")
def test_unreachable_database_shows_a_fixed_message_and_no_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GCW_DB_NAME", "gcw_dev")
    monkeypatch.setenv("GCW_READER_PASSWORD", SENTINEL)
    monkeypatch.setenv("POSTGRES_HOST", "127.0.0.1")
    monkeypatch.setenv("POSTGRES_PORT", "1")  # nothing listens here
    monkeypatch.setenv("PGCONNECT_TIMEOUT", "2")  # libpq: fail fast where refusals are slow

    at = AppTest.from_file(str(APP), default_timeout=60).run()

    assert not at.exception
    assert len(at.error) == 1
    assert SENTINEL not in _rendered_text(at)
    assert "127.0.0.1" not in _rendered_text(at)


def test_app_runs_without_exceptions(reader_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DASHBOARD_DATABASE_URL", reader_url)
    get_dashboard_settings.cache_clear()
    st.cache_data.clear()
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception
    assert at.title[0].value == "GC Wrapped"
    assert [m.label for m in at.metric] == ["Messages", "Members", "Sessions", "Median reply time"]
    assert len(at.selectbox) == 1
    get_dashboard_settings.cache_clear()


# --- serve mode (D154) on the built warehouse ----------------------------------------------------


def test_a_dbt_build_alone_grants_gcw_serve_its_views() -> None:
    # In CI nothing else has granted anything in gcw_dev when this runs: these grants are dbt's.
    with psycopg.connect(database_url()) as conn:
        for view in serve_role.VIEWS:
            row = conn.execute(
                "SELECT has_table_privilege('gcw_serve', %s, 'SELECT'), "
                "has_schema_privilege('gcw_serve', 'serve', 'USAGE')",
                (f"serve.{view}",),
            ).fetchone()
            assert row == (True, True), view


@pytest.fixture
def serve_url() -> str:
    password = serve_role.new_password()  # a running dev serve needs make serve-up again
    serve_role.ensure(database_url(), password)
    settings = get_dashboard_settings()
    return make_conninfo(
        settings.dashboard_database_url.get_secret_value(), user="gcw_serve", password=password
    )


def test_gcw_serve_reads_the_serving_views_only(serve_url: str) -> None:
    with psycopg.connect(serve_url) as conn:
        rows = conn.execute(
            "SELECT n.nspname || '.' || c.relname FROM pg_class AS c "
            "JOIN pg_namespace AS n ON n.oid = c.relnamespace "
            "WHERE c.relkind IN ('r', 'v', 'm', 'p', 'f') "
            "AND n.nspname !~ '^pg_' AND n.nspname <> 'information_schema' "
            "AND has_schema_privilege(n.oid, 'USAGE') "
            "AND has_any_column_privilege(c.oid, 'SELECT')"
        ).fetchall()
    assert {name for (name,) in rows} == {f"serve.{view}" for view in serve_role.VIEWS}
    for relation in ("raw.messages", "enrich.message_tags", "staging.stg_instagram__messages"):
        with psycopg.connect(serve_url) as conn, pytest.raises(errors.InsufficientPrivilege):
            conn.execute(f"SELECT 1 FROM {relation} LIMIT 1")


def test_each_built_thread_has_its_chats_name_with_its_encoding_fixed(serve_url: str) -> None:
    # The export writes titles mojibake-encoded (one synthetic title has an emoji); D157 shows them.
    expected = dict(zip(SYNTHETIC_THREAD_IDS, (title for _, title, _, _ in THREADS), strict=True))
    with psycopg.connect(serve_url) as conn:
        rows = conn.execute("SELECT thread_id, thread_title FROM serve.serve_thread").fetchall()
    found = {str(thread): title for thread, title in rows}
    assert found and found.items() <= expected.items()
    assert "Weekend Crew \u2615" in found.values()


def test_the_built_serving_views_have_the_allowed_columns_and_no_message_text(
    serve_url: str,
) -> None:
    with psycopg.connect(database_url()) as conn:
        columns = conn.execute(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = 'serve' AND table_name = ANY(%s)",
            (list(serve_role.VIEWS),),
        ).fetchall()
        texts = conn.execute(
            "SELECT DISTINCT content FROM staging.stg_instagram__messages "
            "WHERE length(content) >= 12"
        ).fetchall()
        members = conn.execute("SELECT count(*) FROM serve.serve_wrapped").fetchone()
    found = {view: {c for t, c in columns if t == view} for view in serve_role.VIEWS}
    assert found == ALLOWED_COLUMNS
    assert texts and members is not None and members[0] > 0
    with psycopg.connect(serve_url) as conn:
        shown = "".join(
            str(conn.execute(f"SELECT * FROM serve.{view}").fetchall()) for view in serve_role.VIEWS
        )
    assert not [1 for (text,) in texts if text in shown]


def test_purge_member_computes_the_warehouse_member_key() -> None:
    differs = f"member_key <> {member_key_sql('thread_id', 'member_name')}"
    with psycopg.connect(database_url()) as conn:
        row = conn.execute(
            f"SELECT count(*), count(*) FILTER (WHERE {differs}) FROM analytics.dim_members"
        ).fetchone()
    assert row is not None and row[0] > 0 and row[1] == 0
