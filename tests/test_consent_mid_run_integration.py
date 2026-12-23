"""A consent change while `make tag` or `make embed` is running, against gcw_test.

The runs, the SQL, the locks and consent-prune are real. The fakes stand in for the model only:
they change the ledger (or delete a message) over a second connection during a model call, which is
what `consent-load` or `purge-unlisted` in another terminal does to a run in progress.
"""

import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
import pytest

from embedding_stub import vector_for
from gcwrapped import consent_prune
from gcwrapped.retrieval import report as embed_report
from gcwrapped.retrieval.embed import run_embed, vector_literal
from gcwrapped.retrieval.window import embed_version
from gcwrapped.tagging import report as tag_report
from gcwrapped.tagging.provider import ProviderUnavailable, Tag
from gcwrapped.tagging.runner import run_tagging
from test_retrieval_integration import EMBED_ID, ID, _revoke, _stored
from test_retrieval_integration import warehouse as embed_warehouse  # noqa: F401  (a fixture)
from test_tagging_integration import SENTINEL, Fake, _key, _rows
from test_tagging_integration import warehouse as tag_warehouse  # noqa: F401  (a fixture)

pytestmark = pytest.mark.integration

# The tagging order: Ana's three, then Eve's two. BO is declined until a test says otherwise.
A1, BO, A2, A3 = _key("111", 0), _key("111", 1), _key("111", 2), _key("111", 4)
E1, E2 = _key("333", 8), _key("333", 9)
# What a run must hold while it checks and stores. Written out, not imported: consent-prune relies
# on this exact mode.
WRITER_LOCK = "LOCK TABLE {} IN ROW EXCLUSIVE MODE"
PRUNE_LOCK = "LOCK TABLE {} IN SHARE ROW EXCLUSIVE MODE"
TAGS, EMBEDDINGS = "enrich.message_tags", "enrich.message_embeddings"
WAIT_SECONDS = 20.0

Hook = Callable[[int], None]


@pytest.fixture
def tagging(request: pytest.FixtureRequest) -> str:
    return str(request.getfixturevalue("tag_warehouse"))


@pytest.fixture
def embedding(request: pytest.FixtureRequest) -> str:
    return str(request.getfixturevalue("embed_warehouse"))


class HookedTagger(Fake):
    """Calls `hook(n)` during the n-th model call (from 1), after recording the prompt."""

    def __init__(self, hook: Hook) -> None:
        super().__init__()
        self.hook = hook

    def tag(self, system: str, user: str) -> Tag:
        tag = super().tag(system, user)
        self.hook(len(self.prompts))
        return tag


class HookedEmbedder:
    """Calls `hook(n)` during the n-th request (from 1), after recording its texts."""

    model_id = EMBED_ID

    def __init__(self, hook: Hook = lambda n: None) -> None:
        self.hook = hook
        self.requests: list[list[str]] = []

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.requests.append(list(texts))
        self.hook(len(self.requests))
        return [vector_for(text) for text in texts]


def _execute(url: str, statement: str, *params: object) -> None:
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(statement.encode(), params)


def _on_call(n: int, action: Callable[[], None]) -> Hook:
    def hook(call: int) -> None:
        if call == n:
            action()

    return hook


def _wait_for_blocked_lock(url: str, table: str, mode: str) -> None:
    """Until another connection is seen waiting for `mode` on `table`; fails after a while."""
    deadline = time.monotonic() + WAIT_SECONDS
    with psycopg.connect(url, autocommit=True) as conn:
        while time.monotonic() < deadline:
            row = conn.execute(
                "SELECT count(*) FROM pg_locks "
                "WHERE NOT granted AND mode = %s AND relation = %s::regclass",
                (mode, table),
            ).fetchone()
            if row is not None and row[0]:
                return
            time.sleep(0.02)
    raise AssertionError(f"nothing waited for {mode} on {table}")


def _idle_in_transaction(url: str) -> int:
    """Other connections to this database that sit in an open transaction (the run's, here)."""
    with psycopg.connect(url, autocommit=True) as conn:
        row = conn.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE state = 'idle in transaction' "
            "AND datname = current_database() AND pid <> pg_backend_pid()"
        ).fetchone()
    assert row is not None
    return int(row[0])


# --- tagging -------------------------------------------------------------------------------------


def test_a_sender_revoked_during_a_tagging_batch_gets_no_row_and_is_not_sent_again(
    tagging: str,
) -> None:
    fake = HookedTagger(_on_call(1, lambda: _revoke(tagging, "SENDERANA")))
    result = run_tagging(tagging, fake, batch_size=2)
    assert {r[0] for r in _rows(tagging)} == {E1, E2}  # a1 and a2 were sent, neither is stored
    assert len(fake.prompts) == 4  # a1 and a2 (the batch in progress), then e1 and e2; never a3
    assert not any(f"{SENTINEL} a" in user for _, user in fake.prompts[2:])
    assert (result.tagged, result.failures, result.consent_changed) == (2, 0, 3)
    assert sum(result.topics.values()) == sum(result.sentiments.values()) == 2
    lines = tag_report.render_tag("gcw_test", result)
    assert lines[lines.index("failures: 0") + 1] == "skipped, no longer eligible: 3"


def test_a_revoked_neighbor_is_absent_from_the_context_of_later_requests(tagging: str) -> None:
    _execute(
        tagging, "UPDATE raw.sender_consent SET consent = 'yes' WHERE sender_name = 'SENDERBO'"
    )
    fake = HookedTagger(_on_call(2, lambda: _revoke(tagging, "SENDERBO")))
    result = run_tagging(tagging, fake, batch_size=2)  # a1 bo | a2 a3 | e1 e2
    assert "declined" in fake.prompts[1][1]  # Bo's own message, sent before the revocation
    a2, a3 = fake.prompts[2][1], fake.prompts[3][1]
    assert f"- {SENTINEL} a1" in a2 and f"- {SENTINEL} a1" in a3  # Ana's lines are still context
    assert not any("declined" in user for _, user in fake.prompts[2:])
    assert {r[0] for r in _rows(tagging)} == {A1, A2, A3, E1, E2}
    assert (result.tagged, result.consent_changed) == (5, 1)


def test_a_batch_cut_short_by_an_unreachable_server_is_checked_before_it_is_stored(
    tagging: str,
) -> None:
    def hook(call: int) -> None:
        if call == 1:
            _revoke(tagging, "SENDERANA")
        else:
            raise ProviderUnavailable

    with pytest.raises(ProviderUnavailable):
        run_tagging(tagging, HookedTagger(hook))
    assert _rows(tagging) == []


def test_a_message_deleted_during_a_tagging_run_is_skipped(tagging: str) -> None:
    def purge() -> None:  # one message of the batch in progress, one of a later batch
        _execute(tagging, "DELETE FROM raw.messages WHERE message_key = ANY(%s)", [A2, E1])

    result = run_tagging(tagging, HookedTagger(_on_call(1, purge)), batch_size=2)
    assert {r[0] for r in _rows(tagging)} == {A1, A3, E2}
    assert (result.tagged, result.failures, result.consent_changed) == (3, 0, 2)


def test_a_tagging_run_that_cannot_check_stops_and_stores_nothing(tagging: str) -> None:
    def rebuild() -> None:  # the moment a dbt build has dropped a relation it replaces
        _execute(tagging, "DROP VIEW analytics.fct_message_eligibility")

    with pytest.raises(psycopg.errors.UndefinedTable):
        run_tagging(tagging, HookedTagger(_on_call(1, rebuild)), batch_size=2)
    assert _rows(tagging) == []


# --- embedding -----------------------------------------------------------------------------------


def test_a_sender_revoked_during_an_embedding_batch_is_in_no_stored_window(embedding: str) -> None:
    fake = HookedEmbedder(_on_call(1, lambda: _revoke(embedding, "SENDERCY")))
    result = run_embed(embedding, fake, batch_size=2)  # a1 d1 | cy a2 | a3 d2 | e1 e2
    stored = _stored(embedding)
    assert set(stored) == {"a3", "d2", "e1", "e2"}
    assert not any("cy" in members for members in stored.values())
    assert len(fake.requests) == 3  # the second batch had nothing left to send
    assert not any("charlie" in text for texts in fake.requests[1:] for text in texts)
    assert (result.embedded, result.failures, result.consent_changed) == (4, 0, 4)
    lines = embed_report.render_embed("gcw_test", result)
    assert lines[lines.index("failures: 0") + 1] == "skipped, no longer eligible: 4"

    again = run_embed(embedding, HookedEmbedder())
    assert (again.embedded, again.already_current, again.consent_changed) == (3, 4, 0)
    stored = _stored(embedding)
    assert {name: stored[name] for name in ("a1", "d1", "a2")} == {
        name: ["a1", "d1", "a2"] for name in ("a1", "d1", "a2")
    }


def test_a_message_deleted_during_an_embedding_run_is_skipped(embedding: str) -> None:
    def purge() -> None:
        _execute(embedding, "DELETE FROM raw.messages WHERE message_key = %s", ID["a1"])

    result = run_embed(embedding, HookedEmbedder(_on_call(1, purge)), batch_size=2)
    assert set(_stored(embedding)) == {"a2", "a3", "d2", "e1", "e2"}  # d1 and cy held a1's text
    assert (result.embedded, result.failures, result.consent_changed) == (5, 0, 3)


# --- no transaction is open while the model works ------------------------------------------------


def test_a_tagging_run_holds_no_open_transaction_during_a_model_call(tagging: str) -> None:
    idle: list[int] = []

    def hook(call: int) -> None:
        idle.append(_idle_in_transaction(tagging))
        if call == 1:
            _revoke(tagging, "SENDERANA")

    result = run_tagging(tagging, HookedTagger(hook), batch_size=1)
    assert idle == [0, 0, 0]  # a1, then e1 and e2 after a check that dropped a row
    assert result.consent_changed == 3


def test_an_embedding_run_holds_no_open_transaction_during_a_model_call(embedding: str) -> None:
    idle: list[int] = []

    def hook(call: int) -> None:
        idle.append(_idle_in_transaction(embedding))
        if call == 1:
            _revoke(embedding, "SENDERCY")

    result = run_embed(embedding, HookedEmbedder(hook), batch_size=2)
    assert idle == [0, 0, 0]
    assert result.consent_changed == 4


# --- the locks -----------------------------------------------------------------------------------


def _insert_tag(conn: psycopg.Connection) -> None:
    conn.execute(
        "INSERT INTO enrich.message_tags (message_key, topic, sentiment, model_id, "
        "prompt_version, run_id) VALUES (%s, 'food', 'neutral', 'm', 'p', 'r')",
        (A1,),
    )


def _insert_embedding(conn: psycopg.Connection) -> None:
    conn.execute(
        "INSERT INTO enrich.message_embeddings (message_key, window_message_keys, embed_version, "
        "model_id, embedding, window_tsv) VALUES (%s, %s, %s, %s, %s::vector, ''::tsvector)",
        (ID["a1"], [ID["a1"]], embed_version(), EMBED_ID, vector_literal(vector_for("x"))),
    )


@pytest.mark.parametrize(
    ("fixture", "table", "insert"),
    [("tagging", TAGS, _insert_tag), ("embedding", EMBEDDINGS, _insert_embedding)],
)
def test_prune_waits_for_a_batch_being_stored_and_removes_its_rows(
    request: pytest.FixtureRequest,
    tmp_path: Path,
    fixture: str,
    table: str,
    insert: Callable[[psycopg.Connection], None],
) -> None:
    url = str(request.getfixturevalue(fixture))
    # The pool is outermost: if an assertion fails, the writer lets go before the pool waits.
    with ThreadPoolExecutor(1) as pool, psycopg.connect(url) as writer:
        writer.execute(WRITER_LOCK.format(table).encode())
        insert(writer)
        _revoke(url, "SENDERANA")
        pruning = pool.submit(consent_prune.prune, url, tmp_path, apply=True)
        _wait_for_blocked_lock(url, table, "ShareRowExclusiveLock")
        assert not pruning.done()
        writer.commit()
        result = pruning.result(timeout=WAIT_SECONDS)
    assert result.tags + result.embeddings == 1
    with psycopg.connect(url) as conn:
        assert conn.execute(f"SELECT count(*) FROM {table}".encode()).fetchone() == (0,)


def _run_tags(url: str, hook: Hook) -> int:
    return run_tagging(url, HookedTagger(hook)).consent_changed


def _run_embeddings(url: str, hook: Hook) -> int:
    return run_embed(url, HookedEmbedder(hook)).consent_changed


@pytest.mark.parametrize(
    ("fixture", "table", "run", "dropped", "kept"),
    [
        ("tagging", TAGS, _run_tags, 3, 2),  # Ana's three; Eve's two stay
        ("embedding", EMBEDDINGS, _run_embeddings, 6, 2),  # every window of thread 111 holds Ana
    ],
)
def test_a_run_that_waited_for_a_prune_checks_consent_after_the_wait(
    request: pytest.FixtureRequest,
    fixture: str,
    table: str,
    run: Callable[[str, Hook], int],
    dropped: int,
    kept: int,
) -> None:
    """The lock comes before the check. The other way round, the check would read the old ledger,
    the insert would wait for the prune, and the row would land just after it."""
    url = str(request.getfixturevalue(fixture))
    with ThreadPoolExecutor(1) as pool, psycopg.connect(url) as pruner:

        def hold() -> None:
            pruner.execute(PRUNE_LOCK.format(table).encode())
            pruner.execute(
                "UPDATE raw.sender_consent SET consent = 'no' WHERE sender_name = 'SENDERANA'"
            )

        running = pool.submit(run, url, _on_call(1, hold))
        _wait_for_blocked_lock(url, table, "RowExclusiveLock")
        pruner.commit()
        assert running.result(timeout=WAIT_SECONDS) == dropped
    with psycopg.connect(url) as conn:
        assert conn.execute(f"SELECT count(*) FROM {table}".encode()).fetchone() == (kept,)
