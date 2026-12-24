"""The tagging run (D89): prune, skip what is already tagged, tag the rest, commit in batches.

Safe to stop and rerun: rows are committed every BATCH_SIZE attempted messages and on the way out of
any error or Ctrl-C, and a rerun skips every message that already has a row for this model and
prompt version. A message the model could not tag (a failure) gets no row, so a rerun retries it.

Pruning runs first: a tag whose message is no longer local_ok (consent revoked, D88) or no longer
user text (a placeholder pattern now matches it, D95) is deleted for every model and prompt
version, so revoking consent removes derived data, not just hides it.

A run stops early when the server cannot be reached, or when MAX_CONSECUTIVE_TIMEOUTS messages in
a row time out (ServerNotResponding), so a hung server cannot hold the job for a timeout per
remaining message.

A consent change also stops a run that is already going. The eligible messages are read again
before every batch, so a revoked sender's text is sent neither as a message nor as context, and
eligibility is checked once more in the transaction that stores a batch. At most the batch in
progress still reaches the local model after a revocation, and none of that sender's messages in
it are stored. The lock is taken before that check, so `consent-prune`, which takes a conflicting
one, either waits for the batch and sees its rows or runs before a check that sees the new ledger.
"""

import time
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

import psycopg

from gcwrapped.labeling.source import EligibleIndex, Message, eligible_among, load_eligible
from gcwrapped.tagging.prompt import PROMPT_VERSION, messages_for
from gcwrapped.tagging.provider import Tag, TagFailure, TagProvider, TagTimeout, TimeoutStreak
from gcwrapped.tagging.scoring import nearest_rank

BATCH_SIZE = 25

PRUNE_SQL = """
DELETE FROM enrich.message_tags AS t
WHERE NOT EXISTS (
    SELECT 1 FROM analytics.fct_message_eligibility AS e
    JOIN analytics.fct_message_text AS x USING (message_key)
    WHERE e.message_key = t.message_key AND e.local_ok AND x.has_user_text
)
"""
TAGGED_SQL = (
    "SELECT message_key FROM enrich.message_tags WHERE model_id = %s AND prompt_version = %s"
)
LOCK_SQL = "LOCK TABLE enrich.message_tags IN ROW EXCLUSIVE MODE"
INSERT_SQL = (
    "INSERT INTO enrich.message_tags "
    "(message_key, topic, sentiment, model_id, prompt_version, run_id) "
    "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING"
)


@dataclass
class Timings:
    """Seconds per message, for messages that were attempted (tagged or failed)."""

    seconds: list[float] = field(default_factory=list)

    def percentile(self, percent: int) -> float | None:
        """Nearest-rank percentile (1-100). None when nothing was timed."""
        return nearest_rank(self.seconds, percent)


@dataclass
class RunResult:
    model_id: str
    prompt_version: str
    eligible: int = 0
    already_tagged: int = 0
    tagged: int = 0
    failures: int = 0
    pruned: int = 0
    seconds: float = 0.0
    timings: Timings = field(default_factory=Timings)
    topics: Counter[str] = field(default_factory=Counter)
    sentiments: Counter[str] = field(default_factory=Counter)
    consent_changed: int = 0  # dropped by a re-check: no longer eligible, or deleted

    def count(self, tag: Tag) -> None:
        self.tagged += 1
        self.topics[tag.topic] += 1
        self.sentiments[tag.sentiment] += 1

    @property
    def messages_per_second(self) -> float:
        attempted = self.tagged + self.failures
        return attempted / self.seconds if self.seconds > 0 else 0.0


def tag_message(provider: TagProvider, index: EligibleIndex, message: Message) -> Tag:
    system, user = messages_for(index, message)
    return provider.tag(system, user)


def run_tagging(
    url: str,
    provider: TagProvider,
    *,
    limit: int | None = None,
    batch_size: int = BATCH_SIZE,
    prompt_version: str = PROMPT_VERSION,
    clock: Callable[[], float] = time.perf_counter,
) -> RunResult:
    """Tag every local-eligible message not yet tagged for (provider.model_id, prompt_version).

    `limit` caps how many messages are attempted this run. A ProviderUnavailable from the provider
    propagates after the pending batch is committed.
    """
    started = clock()
    run_id = uuid.uuid4().hex
    result = RunResult(model_id=provider.model_id, prompt_version=prompt_version)
    index = load_eligible(url)
    result.eligible = len(index)
    with psycopg.connect(url) as conn:
        with conn.transaction():
            result.pruned = conn.execute(PRUNE_SQL).rowcount
        done = {str(r[0]) for r in conn.execute(TAGGED_SQL, (provider.model_id, prompt_version))}
        conn.commit()
        wanted = [mid for ids in index.ids_by_thread().values() for mid in ids]
        result.already_tagged = sum(1 for mid in wanted if mid in done)
        todo = [mid for mid in wanted if mid not in done]
        if limit is not None:
            todo = todo[: max(limit, 0)]
        pending: list[tuple[str, Tag]] = []
        streak = TimeoutStreak()

        def flush() -> None:
            if not pending:
                return
            with conn.transaction():
                conn.execute(LOCK_SQL)  # first: the check below must see what is committed by now
                eligible = eligible_among(conn, [message_id for message_id, _ in pending])
                kept = [(message_id, tag) for message_id, tag in pending if message_id in eligible]
                conn.cursor().executemany(
                    INSERT_SQL,
                    [
                        (mid, tag.topic, tag.sentiment, provider.model_id, prompt_version, run_id)
                        for mid, tag in kept
                    ],
                )
            for _, tag in kept:
                result.count(tag)
            result.consent_changed += len(pending) - len(kept)
            pending.clear()

        try:
            for start in range(0, len(todo), batch_size):
                if start:
                    index = load_eligible(url)  # consent may have changed during the last batch
                for message_id in todo[start : start + batch_size]:
                    if message_id not in index:
                        result.consent_changed += 1
                        continue
                    began = clock()
                    try:
                        tag = tag_message(provider, index, index.get(message_id))
                    except TagTimeout:
                        result.failures += 1
                        streak.timed_out()
                    except TagFailure:
                        result.failures += 1
                        streak.reset()
                    else:
                        streak.reset()
                        pending.append((message_id, tag))
                    finally:
                        result.timings.seconds.append(clock() - began)
                flush()
        finally:
            flush()  # also on ProviderUnavailable and Ctrl-C: what is tagged stays tagged
    result.seconds = clock() - started
    return result
