"""A small warehouse for serve mode's integration tests (D154), in gcw_test, with no dbt build.

The serving views, the eligibility view and the Wrapped mart are the dbt models' own SQL with each
ref() and source() pointed at the test warehouse (as ask_view_support does), so a change to a view
is what these tests run. The tables under them are planted here. Every name and every stored text
carries a sentinel.
"""

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import psycopg
import pytest

from gcwrapped.serve import role

MODELS = Path(__file__).resolve().parents[1] / "dbt" / "models"
SENTINEL = "SENTINEL"
TEXT = "SENTINELTEXT never served"
T1, T2 = "111", "222"
# Chat names (D157). The first reads as Markdown and HTML, which the pages must not interpret.
TITLES = {T1: "**SENTINELCHAT** <b>One</b>", T2: "=SENTINELCHAT Two"}
OWNER = "SENTINELOWNER Olu"
ANA = "SENTINELANA Ana"
BO = "=SENTINELBO Bo"  # reads as a formula in a spreadsheet
CY = "SENTINELCY Cy"
LEE = "SENTINELLEE Lee"  # consent local: in no serve count
NIA = "SENTINELNIA Nia"  # no
ZED = "SENTINELZED Zed"  # blank
# (thread, sender, consent, messages)
SENDERS = (
    (T1, OWNER, "yes", 2),
    (T1, ANA, "yes", 5),
    (T1, BO, "yes", 3),
    (T1, LEE, "local", 4),
    (T1, NIA, "no", 7),
    (T1, ZED, "", 6),
    (T2, OWNER, "yes", 1),
    (T2, ANA, "yes", 2),  # the same display name in another thread: another member
    (T2, CY, "yes", 8),
)
START = datetime(2026, 1, 5, 9, 0)

# In dependency order: (model file, relation, view?)
VIEWS = (
    ("marts/fct_message_eligibility", "analytics.fct_message_eligibility"),
    ("marts/mart_member_wrapped", "analytics.mart_member_wrapped"),
    ("serve/serve_counted_messages", "serve.serve_counted_messages"),
    ("serve/serve_thread", "serve.serve_thread"),
    ("serve/serve_daily", "serve.serve_daily"),
    ("serve/serve_hours", "serve.serve_hours"),
    ("serve/serve_leaderboard", "serve.serve_leaderboard"),
    ("serve/serve_wrapped", "serve.serve_wrapped"),
    ("serve/serve_links", "serve.serve_links"),
)
REFERENCES = {
    "ref('stg_instagram__messages')": "analytics.fct_messages",
    "ref('stg_consent__sender_consent')": "raw.sender_consent",
    "ref('fct_messages')": "analytics.fct_messages",
    "ref('fct_message_text')": "analytics.fct_message_text",
    "ref('fct_message_tags')": "analytics.fct_message_tags",
    "ref('fct_reactions')": "analytics.fct_reactions",
    "source('serve', 'links')": "serve.links",
    **{f"ref('{relation.split('.')[1]}')": relation for _, relation in VIEWS},
}


def member_key(thread: str, name: str) -> str:
    return hashlib.md5(f"{thread}-{name}".encode()).hexdigest()


def model_sql(model: str) -> str:
    sql = (MODELS / f"{model}.sql").read_text(encoding="utf-8")
    sql = re.sub(r"\{\{ config\(.*\) \}\}\n", "", sql)
    for reference, relation in REFERENCES.items():
        sql = sql.replace("{{ " + reference + " }}", relation)
    assert "{{" not in sql, model  # a new reference needs its line above
    return sql


@dataclass(frozen=True)
class Warehouse:
    url: str

    def execute(self, query: str, *params: object) -> list[tuple[object, ...]]:
        with psycopg.connect(self.url) as conn:
            cursor = conn.execute(query, params)
            return cursor.fetchall() if cursor.description else []

    def consent(self, thread: str, name: str, value: str) -> None:
        self.execute(
            "UPDATE raw.sender_consent SET consent = %s WHERE thread_id = %s AND sender_name = %s",
            value,
            thread,
            name,
        )


_TABLES = """
CREATE TABLE analytics.fct_messages (
    message_key text PRIMARY KEY, member_key text, thread_id text, sender_name text,
    sent_at timestamp, sent_at_local timestamp, word_count int, session_id text,
    reply_seconds double precision, content text, thread_title text
);
CREATE TABLE analytics.fct_message_text (message_key text, has_user_text boolean);
CREATE TABLE analytics.fct_message_tags (message_key text, topic text, sentiment text);
CREATE TABLE analytics.fct_reactions (
    message_key text, reactor_member_key text, emoji text, is_self_reaction boolean
);
"""


def _plant(conn: psycopg.Connection) -> None:
    for number, (thread, name, consent, messages) in enumerate(SENDERS):
        conn.execute(
            "INSERT INTO raw.sender_consent (thread_id, sender_name, consent) VALUES (%s, %s, %s)",
            (thread, name, consent),
        )
        for i in range(messages):
            key = f"m{number}-{i}"
            at = START + timedelta(days=i % 2, hours=number, minutes=i)
            conn.execute(
                "INSERT INTO analytics.fct_messages VALUES "
                "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (key, member_key(thread, name), thread, name, at, at, 3, f"{thread}:s{i % 2}",
                 60.0 * (number + 1), TEXT, TITLES[thread]),
            )  # fmt: skip
            conn.execute("INSERT INTO analytics.fct_message_text VALUES (%s, true)", (key,))
            conn.execute(
                "INSERT INTO analytics.fct_message_tags VALUES (%s, 'plans', 'positive')", (key,)
            )
    reactions = (
        ("m1-0", BO, "👍"),  # Bo on Ana's message
        ("m1-1", LEE, "🔥"),  # local on Ana's: never counted
        ("m3-0", ANA, "😂"),  # on a local sender's message: never counted
        ("m1-2", NIA, "💀"),  # a declined sender's reaction: never counted
        ("m4-0", ANA, "💀"),  # on a declined sender's message: never counted
    )
    for message, reactor, emoji in reactions:
        conn.execute(
            "INSERT INTO analytics.fct_reactions VALUES (%s, %s, %s, false)",
            (message, member_key(T1, reactor), emoji),
        )


@pytest.fixture
def served(migrated_db: str, monkeypatch: pytest.MonkeyPatch) -> object:
    """The planted warehouse with its serving views, and gcw_serve as serve-up leaves it, its
    password in the environment the served app reads."""
    with psycopg.connect(migrated_db) as conn:
        conn.execute("DROP SCHEMA IF EXISTS analytics CASCADE")
        conn.execute("CREATE SCHEMA analytics")
        conn.execute(_TABLES)
        _plant(conn)
        for model, relation in VIEWS:
            conn.execute(f"CREATE VIEW {relation} AS {model_sql(model)}")
    password = role.new_password()
    role.ensure(migrated_db, password)
    monkeypatch.setenv("GCW_SERVE_PASSWORD", password)
    yield Warehouse(migrated_db)
    with psycopg.connect(migrated_db) as conn:
        conn.execute("DROP SCHEMA IF EXISTS analytics CASCADE")
