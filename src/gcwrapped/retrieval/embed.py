"""The embedding run (D103): a vector for every eligible message, in committed batches.

A message is "already current" when its row has this embed version and model and lists exactly the
window the message has now. Anything else is embedded again and replaces the row: a new version, a
neighbour that became eligible or stopped being so, or newer messages joining the session. So a
rerun with nothing changed embeds nothing, and a stopped run resumes where it was.

This job deletes no row. A row whose centre or window includes an ineligible message is never
searched (see `search`) and is removed by `make consent-prune` (D105).

A run stops early when the server cannot be reached, or when MAX_CONSECUTIVE_TIMEOUTS requests in
a row time out (ServerNotResponding), batch and one-window requests alike.

A consent change also stops a run that is already going: a window with any member that is no longer
eligible is dropped before its batch is sent, and again in the transaction that stores the batch,
under a lock that conflicts with `consent-prune`'s (see `tagging.runner`). A dropped window is not
rebuilt here; the next run embeds it with its new neighbours.
"""

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import psycopg

from gcwrapped.labeling.source import eligible_among
from gcwrapped.retrieval.client import Embedder, EmbedFailure, EmbedTimeout
from gcwrapped.retrieval.window import Window, embed_version, load_windows
from gcwrapped.tagging.provider import TimeoutStreak

BATCH_SIZE = 16

CURRENT_SQL = (
    "SELECT message_key, window_message_keys FROM enrich.message_embeddings "
    "WHERE embed_version = %s AND model_id = %s"
)
LOCK_SQL = "LOCK TABLE enrich.message_embeddings IN ROW EXCLUSIVE MODE"
UPSERT_SQL = """
INSERT INTO enrich.message_embeddings
    (message_key, window_message_keys, embed_version, model_id, embedding, window_tsv)
VALUES (%s, %s, %s, %s, %s::vector, to_tsvector('simple', %s))
ON CONFLICT (message_key) DO UPDATE SET
    window_message_keys = excluded.window_message_keys,
    embed_version = excluded.embed_version,
    model_id = excluded.model_id,
    embedding = excluded.embedding,
    window_tsv = excluded.window_tsv,
    created_at = now()
"""


@dataclass
class EmbedResult:
    model_id: str
    version: str
    eligible: int = 0
    embedded: int = 0
    already_current: int = 0
    failures: int = 0
    seconds: float = 0.0
    consent_changed: int = 0  # windows dropped by a re-check: a member is no longer eligible

    @property
    def messages_per_second(self) -> float:
        attempted = self.embedded + self.failures
        return attempted / self.seconds if self.seconds > 0 else 0.0


def vector_literal(vector: Sequence[float]) -> str:
    """pgvector's text input form."""
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


def _still_eligible(conn: psycopg.Connection, windows: Sequence[Window]) -> list[Window]:
    """The windows whose every member is eligible now: each member's text shapes the vector."""
    eligible = eligible_among(conn, {m for w in windows for m in w.member_ids})
    return [w for w in windows if eligible.issuperset(w.member_ids)]


def _request(embedder: Embedder, texts: list[str], streak: TimeoutStreak) -> list[list[float]]:
    """One request, counted towards or resetting the run's timeouts in a row."""
    try:
        vectors = embedder.embed(texts)
    except EmbedTimeout:
        streak.timed_out()
        raise
    except EmbedFailure:
        streak.reset()
        raise
    streak.reset()
    return vectors


def _embed_batch(
    embedder: Embedder, batch: Sequence[Window], streak: TimeoutStreak
) -> list[tuple[Window, list[float]]]:
    """The batch's vectors. If the batch is refused, one request per window, so a single bad
    input costs one message and not sixteen. ProviderUnavailable propagates."""
    try:
        vectors = _request(embedder, [w.text for w in batch], streak)
        return list(zip(batch, vectors, strict=True))
    except EmbedFailure:
        done: list[tuple[Window, list[float]]] = []
        for window in batch:
            try:
                done.append((window, _request(embedder, [window.text], streak)[0]))
            except EmbedFailure:
                continue
        return done


def run_embed(
    url: str,
    embedder: Embedder,
    *,
    batch_size: int = BATCH_SIZE,
    clock: Callable[[], float] = time.perf_counter,
) -> EmbedResult:
    """Embed every eligible message that is not current. A ProviderUnavailable from the embedder
    propagates; the batches before it are already committed."""
    started = clock()
    result = EmbedResult(model_id=embedder.model_id, version=embed_version(embedder.model_id))
    with psycopg.connect(url) as conn:
        windows = load_windows(conn)
        current = {
            str(key): tuple(members)
            for key, members in conn.execute(CURRENT_SQL, (result.version, result.model_id))
        }
        conn.commit()
        result.eligible = len(windows)
        todo = [w for w in windows if current.get(w.message_id) != w.member_ids]
        result.already_current = len(windows) - len(todo)
        streak = TimeoutStreak()
        for start in range(0, len(todo), batch_size):
            planned = todo[start : start + batch_size]
            with conn.transaction():  # its own, so none is open while the model works
                batch = _still_eligible(conn, planned)
            result.consent_changed += len(planned) - len(batch)
            if not batch:
                continue
            done = _embed_batch(embedder, batch, streak)
            result.failures += len(batch) - len(done)
            if done:
                with conn.transaction():
                    conn.execute(LOCK_SQL)  # first: the check must see what is committed by now
                    kept = set(_still_eligible(conn, [w for w, _ in done]))
                    conn.cursor().executemany(
                        UPSERT_SQL,
                        [
                            (
                                w.message_id,
                                list(w.member_ids),
                                result.version,
                                result.model_id,
                                vector_literal(vector),
                                w.text,
                            )
                            for w, vector in done
                            if w in kept
                        ],
                    )
                result.embedded += len(kept)
                result.consent_changed += len(done) - len(kept)
    result.seconds = clock() - started
    return result
