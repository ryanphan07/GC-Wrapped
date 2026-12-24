"""purge-member against gcw_test with the synthetic exports: the delete, the dry run, what a later
ingest and consent-load can bring back. Only docker (the db start) is replaced."""

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import psycopg
import pytest

from gcwrapped import ledger, purge_member
from gcwrapped.cli import main
from gcwrapped.parsers.instagram import parse_export
from synthetic.instagram import consent_ledger_rows, generate_pair

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("synthetic_allowlist")]

NAME = "Sam Lee"  # consent yes; writes and reacts
TABLES = (
    "raw.messages",
    "raw.sender_consent",
    "raw.purged_members",
    "enrich.message_tags",
    "enrich.message_embeddings",
    "serve.links",
    "serve.usage",
)


def _no_start() -> None:
    return None


def _query(url: str, statement: str, params: tuple[object, ...] = ()) -> list[tuple[object, ...]]:
    with psycopg.connect(url) as conn:
        return conn.execute(statement, params).fetchall()


def _snapshot(url: str) -> dict[str, list[tuple[object, ...]]]:
    return {t: _query(url, f"SELECT t::text FROM {t} AS t ORDER BY 1") for t in TABLES}


def _theirs(url: str, thread: str) -> tuple[int, int]:
    """(messages, reactions on any message) of NAME in the thread."""
    row = _query(
        url,
        "SELECT (SELECT count(*) FROM raw.messages WHERE thread_id = %s AND sender_name = %s), "
        "(SELECT count(*) FROM raw.messages AS m, jsonb_array_elements(m.reactions) AS r "
        " WHERE m.thread_id = %s AND r ->> 'actor' = %s)",
        (thread, NAME, thread, NAME),
    )[0]
    return int(str(row[0])), int(str(row[1]))


def _others(url: str, thread: str) -> list[tuple[object, ...]]:
    """Everyone else's messages with their reactions, NAME's in `thread` left out of them."""
    return _query(
        url,
        "SELECT message_key, sender_name, content, "
        "(SELECT coalesce(jsonb_agg(r ORDER BY n), '[]') "
        " FROM jsonb_array_elements(m.reactions) WITH ORDINALITY AS e(r, n) "
        " WHERE NOT (m.thread_id = %s AND r ->> 'actor' = %s))::text "
        "FROM raw.messages AS m WHERE NOT (thread_id = %s AND sender_name = %s) ORDER BY 1",
        (thread, NAME, thread, NAME),
    )


@pytest.fixture
def exports(tmp_path: Path) -> tuple[Path, Path]:
    return generate_pair(tmp_path / "exports")


@pytest.fixture
def thread(exports: tuple[Path, Path]) -> str:
    return next(m.thread_id for m in parse_export([exports[0]]) if m.sender_name == NAME)


@pytest.fixture
def warehouse(migrated_db: str, exports: tuple[Path, Path], thread: str) -> str:
    """Export a ingested, the synthetic consent, tags, vectors, a link and a usage row."""
    assert main(["ingest", str(exports[0])]) == 0
    key = purge_member.member_key(thread, NAME)
    mine = str(
        _query(
            migrated_db,
            "SELECT min(message_key) FROM raw.messages WHERE thread_id = %s AND sender_name = %s",
            (thread, NAME),
        )[0][0]
    )
    near, far = (
        str(r[0])
        for r in _query(
            migrated_db,
            "SELECT message_key FROM raw.messages WHERE thread_id = %s AND sender_name <> %s "
            "ORDER BY 1 LIMIT 2",
            (thread, NAME),
        )
    )
    with psycopg.connect(migrated_db) as conn:
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO raw.sender_consent (thread_id, sender_name, consent) "
                "VALUES (%s, %s, %s)",
                [(r.thread_id, r.sender_name, r.consent) for r in consent_ledger_rows()],
            )
        for message in (mine, near):
            conn.execute(
                "INSERT INTO enrich.message_tags (message_key, topic, sentiment, model_id, "
                "prompt_version, run_id) VALUES (%s, 'food', 'neutral', 'm', 'p', 'r')",
                (message,),
            )
        # their own vector, another's whose window holds their message, and an untouched one
        for centre, window in ((mine, [mine]), (near, [near, mine]), (far, [far])):
            conn.execute(
                "INSERT INTO enrich.message_embeddings (message_key, window_message_keys, "
                "embed_version, model_id, embedding, window_tsv) VALUES (%s, %s, 'v', 'm', "
                "array_fill(1, ARRAY[1024])::vector, to_tsvector('simple', 'x'))",
                (centre, window),
            )
        conn.execute(
            "INSERT INTO serve.links (member_key, token_sha256) VALUES (%s, %s), (%s, %s)",
            (key, "a" * 64, "f" * 32, "b" * 64),
        )
        conn.execute(
            "INSERT INTO serve.usage (link_id, page, outcome) "
            "SELECT link_id, 'wrapped', 'ok' FROM serve.links"
        )
    return migrated_db


def _purge(key: str, *, confirm: bool) -> int:
    return purge_member.run(key, confirm=confirm, start_db=_no_start)


def _assert_no_chat_data(out: str, exports: tuple[Path, Path]) -> None:
    for message in parse_export(list(exports)):
        for secret in (message.sender_name, message.thread_title, message.content):
            if secret and len(secret) > 3:
                assert secret not in out


def test_a_dry_run_counts_and_changes_nothing(
    warehouse: str,
    exports: tuple[Path, Path],
    thread: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    messages, reactions = _theirs(warehouse, thread)
    on_others = int(
        str(
            _query(
                warehouse,
                "SELECT count(*) FROM raw.messages AS m, jsonb_array_elements(m.reactions) AS r "
                "WHERE m.thread_id = %s AND m.sender_name <> %s AND r ->> 'actor' = %s",
                (thread, NAME, NAME),
            )[0][0]
        )
    )
    assert messages > 0 and 0 < on_others <= reactions
    before = _snapshot(warehouse)
    capsys.readouterr()

    assert _purge(purge_member.member_key(thread, NAME), confirm=False) == 0

    out = capsys.readouterr().out
    lines = out.splitlines()
    assert lines[2:7] == [
        f"raw messages to delete: {messages}",
        "tags to delete: 1",
        "embeddings to delete: 2",
        f"reactions to scrub: {on_others}",
        "mode: dry run",
    ]
    assert lines[-1] == "purge-member: ok"
    assert _snapshot(warehouse) == before
    _assert_no_chat_data(out, exports)


def test_a_confirmed_run_deletes_them_and_leaves_everyone_else(
    warehouse: str,
    exports: tuple[Path, Path],
    thread: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    key = purge_member.member_key(thread, NAME)
    others = _others(warehouse, thread)
    capsys.readouterr()

    assert _purge(key, confirm=True) == 0

    captured = capsys.readouterr()
    assert "mode: confirmed" in captured.out
    _assert_no_chat_data(captured.out + captured.err, exports)
    assert _theirs(warehouse, thread) == (0, 0)
    assert _others(warehouse, thread) == others
    assert len(_query(warehouse, "SELECT 1 FROM enrich.message_tags")) == 1
    assert len(_query(warehouse, "SELECT 1 FROM enrich.message_embeddings")) == 1
    assert _query(
        warehouse,
        "SELECT consent FROM raw.sender_consent WHERE thread_id = %s AND sender_name = %s",
        (thread, NAME),
    ) == [("no",)]
    assert _query(warehouse, "SELECT member_key FROM raw.purged_members") == [(key,)]
    assert _query(
        warehouse, "SELECT member_key, revoked_at IS NULL FROM serve.links ORDER BY 1"
    ) == sorted([(key, False), ("f" * 32, True)])
    assert _query(
        warehouse, "SELECT l.member_key FROM serve.usage JOIN serve.links AS l USING (link_id)"
    ) == [("f" * 32,)]

    assert _purge(key, confirm=True) == 0  # a rerun finds nothing left
    assert "raw messages to delete: 0" in capsys.readouterr().out


@pytest.mark.parametrize("confirm", [False, True])
def test_an_unknown_member_is_refused(
    warehouse: str, confirm: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _snapshot(warehouse)
    capsys.readouterr()

    assert _purge("0" * 32, confirm=confirm) == 1

    assert capsys.readouterr().out == "purge-member: refused: member not found\n"
    assert _snapshot(warehouse) == before


def test_no_later_ingest_brings_them_back(
    warehouse: str,
    exports: tuple[Path, Path],
    thread: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _purge(purge_member.member_key(thread, NAME), confirm=True) == 0
    others = _others(warehouse, thread)
    capsys.readouterr()

    assert main(["ingest", str(exports[0])]) == 0

    out = capsys.readouterr().out
    assert "rows inserted: 0" in out and "rows left out (purged members): " in out
    assert _theirs(warehouse, thread) == (0, 0)
    assert _others(warehouse, thread) == others
    _assert_no_chat_data(out, exports)

    # new messages in another export, and then every message new: their reactions stay out too
    assert main(["ingest", str(exports[1])]) == 0
    assert _theirs(warehouse, thread) == (0, 0)
    with psycopg.connect(warehouse) as conn:
        conn.execute("DELETE FROM raw.messages")
    assert main(["ingest", str(exports[0])]) == 0
    assert _theirs(warehouse, thread) == (0, 0)
    assert _others(warehouse, thread) == others


# --- consent-load --------------------------------------------------------------------------------


@pytest.fixture
def members(warehouse: str) -> Iterator[None]:
    """A stand-in for analytics.dim_members: every synthetic sender, as before any rebuild."""
    with psycopg.connect(warehouse, autocommit=True) as conn:
        conn.execute("CREATE SCHEMA IF NOT EXISTS analytics")
        conn.execute("DROP TABLE IF EXISTS analytics.dim_members")
        conn.execute(
            "CREATE TABLE analytics.dim_members "
            "(thread_id text, member_name text, message_count integer)"
        )
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO analytics.dim_members VALUES (%s, %s, 1)",
                [r.key for r in consent_ledger_rows()],
            )
    yield
    with psycopg.connect(warehouse, autocommit=True) as conn:
        conn.execute("DROP TABLE IF EXISTS analytics.dim_members")


@pytest.fixture
def ledger_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "senders.csv"
    monkeypatch.setenv("GCW_CONSENT_LEDGER", str(path))
    return path


def _write_ledger(path: Path, thread: str, answer: str | None) -> None:
    """The synthetic ledger with NAME's row in `thread` set to `answer`, or removed (None)."""
    everyone = consent_ledger_rows()
    assert (thread, NAME) in {r.key for r in everyone}
    rows = [r for r in everyone if r.key != (thread, NAME)]
    if answer is not None:
        rows += [replace(r, consent=answer) for r in everyone if r.key == (thread, NAME)]
    ledger.write_ledger(path, rows)


@pytest.mark.parametrize("answer", ["yes", "local", ""])
def test_consent_load_refuses_a_ledger_that_would_bring_them_back(
    warehouse: str,
    members: None,
    ledger_path: Path,
    exports: tuple[Path, Path],
    thread: str,
    answer: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _purge(purge_member.member_key(thread, NAME), confirm=True) == 0
    _write_ledger(ledger_path, thread, answer)
    before = _snapshot(warehouse)
    capsys.readouterr()

    assert purge_member.consent_load(_no_start) == 1

    captured = capsys.readouterr()
    assert captured.out == "consent-load: failed at ledger (PurgedMember)\n"
    _assert_no_chat_data(captured.out + captured.err, exports)
    assert _snapshot(warehouse) == before


def test_consent_load_accepts_no_and_after_a_rebuild_only_a_removed_row(
    warehouse: str,
    members: None,
    ledger_path: Path,
    thread: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _purge(purge_member.member_key(thread, NAME), confirm=True) == 0
    _write_ledger(ledger_path, thread, "no")
    assert purge_member.consent_load(_no_start) == 0

    with psycopg.connect(warehouse) as conn:  # the rebuild: no messages, so no member
        conn.execute(
            "DELETE FROM analytics.dim_members WHERE thread_id = %s AND member_name = %s",
            (thread, NAME),
        )
    capsys.readouterr()
    assert purge_member.consent_load(_no_start) == 1
    assert "ledger error: unknown_sender" in capsys.readouterr().out

    _write_ledger(ledger_path, thread, None)
    assert purge_member.consent_load(_no_start) == 0
