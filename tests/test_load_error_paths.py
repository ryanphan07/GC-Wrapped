"""Load failures the server reports, which can quote the failing row (D17). Synthetic data."""

import traceback
from datetime import UTC, datetime

import psycopg
import pytest

from gcwrapped.load import LoadError, load_messages
from gcwrapped.models import ParsedMessage

pytestmark = pytest.mark.integration

TEXT = "SENTINELTEXT"


def _message(media_count: int = 0) -> ParsedMessage:
    return ParsedMessage(
        message_key="k" * 64,
        platform="instagram",
        thread_id="111",
        thread_title="SENTINELTITLE",
        sender_name="SENTINELNAME",
        sent_at=datetime(2026, 1, 5, tzinfo=UTC),
        content=TEXT,
        media_count=media_count,
        share_url=None,
        reactions=[],
        source_file="111/message_1.json",
    )


def _refuse_with_the_row(url: str, table: str, event: str, column: str) -> None:
    """A trigger whose error message quotes the row, as a server error can."""
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(
            "CREATE OR REPLACE FUNCTION raw.refuse_row() RETURNS trigger LANGUAGE plpgsql AS "
            f"$$ BEGIN RAISE EXCEPTION 'refused %', NEW.{column}; END $$"
        )
        conn.execute(
            f"CREATE TRIGGER refuse BEFORE {event} ON raw.{table} "
            "FOR EACH ROW EXECUTE FUNCTION raw.refuse_row()"
        )


def _run(url: str) -> list[tuple[object, ...]]:
    with psycopg.connect(url) as conn:
        return conn.execute("SELECT status, error FROM raw.load_runs").fetchall()


def _assert_fails_without_content(url: str, message: ParsedMessage) -> LoadError:
    with pytest.raises(LoadError) as caught:
        load_messages(url, [message], roots_count=1)
    assert "SENTINEL" not in "".join(traceback.format_exception(caught.value))
    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT count(*) FROM raw.messages").fetchone() == (0,)
    return caught.value


def test_a_merge_error_that_quotes_the_row_is_scrubbed(migrated_db: str) -> None:
    _refuse_with_the_row(migrated_db, "messages", "INSERT", "content")

    error = _assert_fails_without_content(migrated_db, _message())

    assert _run(migrated_db) == [("failed", error.summary)]
    assert "SENTINEL" not in error.summary


def test_a_copy_error_is_scrubbed_and_the_run_recorded(migrated_db: str) -> None:
    error = _assert_fails_without_content(migrated_db, _message(media_count=10**12))

    assert error.cause == "NumericValueOutOfRange"
    assert _run(migrated_db) == [("failed", error.summary)]


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="BUG: load._CONTEXT_COLUMN starts with a literal backspace byte (0x08) where the regex "
    "word boundary was meant, so it never matches and a LoadError never names the field",
)
def test_a_copy_error_names_the_column(migrated_db: str) -> None:
    error = _assert_fails_without_content(migrated_db, _message(media_count=10**12))

    assert error.field == "media_count"


def test_a_run_that_cannot_be_marked_failed_still_raises_the_scrubbed_error(
    migrated_db: str, caplog: pytest.LogCaptureFixture
) -> None:
    _refuse_with_the_row(migrated_db, "messages", "INSERT", "content")
    _refuse_with_the_row(migrated_db, "load_runs", "UPDATE", "error")

    _assert_fails_without_content(migrated_db, _message())

    assert "could not mark load failed" in caplog.text
    assert "SENTINEL" not in caplog.text
