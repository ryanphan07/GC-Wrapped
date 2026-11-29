"""What the classifier reads from the warehouse, in one read-only transaction.

Eligibility, order, sessions and windows come from the same SQL `make embed` uses
(retrieval.window), so a message is eligible here exactly when it is everywhere else (D88, D95).

A message's vector counts only if it is current: made with this embed version and model, over
exactly the window the message has now (the same test `make embed` applies). That matters for the
split (D145): the window the leakage rules check is then the window whose text shaped the vector.

Message text lives only in memory.
"""

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import psycopg

from gcwrapped.classifier.split import Session
from gcwrapped.labeling.schema import TAG_CONTEXT_MESSAGES
from gcwrapped.labeling.source import ELIGIBLE_SQL, EligibleIndex, Message
from gcwrapped.retrieval.window import SOURCE_SQL, SourceMessage, build_windows, embed_version
from gcwrapped.tagging.model import EMBED_MODEL_ID

# The prompt version of the model's newest tag, in fct_message_tags' order (D92).
LATEST_VERSION_SQL = (
    "SELECT prompt_version FROM enrich.message_tags WHERE model_id = %s "
    "ORDER BY tagged_at DESC, prompt_version LIMIT 1"
)
TAGS_SQL = (
    "SELECT message_key, topic, sentiment FROM enrich.message_tags "
    "WHERE model_id = %s AND prompt_version = %s"
)
VECTORS_SQL = (
    "SELECT message_key, window_message_keys, embedding::text FROM enrich.message_embeddings "
    "WHERE embed_version = %s AND model_id = %s"
)

Vector = npt.NDArray[np.float64]
Labels = dict[str, tuple[str, str]]  # message_id -> (topic, sentiment)
# Makes teacher labels from the eligible messages, for SYNTHETIC runs (see `standin`).
StandIn = Callable[[EligibleIndex], Labels]


class NoTeacherTagsError(Exception):
    """The promoted model has tagged no eligible message: run make tag first."""


class StaleWarehouseError(Exception):
    """An eligible message has no session yet: rebuild the dbt models first."""


@dataclass(frozen=True)
class Teacher:
    model_id: str
    prompt_version: str


@dataclass(frozen=True)
class Corpus:
    index: EligibleIndex
    order: tuple[str, ...]  # every eligible message, by thread then sent time
    sessions: dict[str, Session]
    windows: dict[str, tuple[str, ...]]  # the window each message has now (D103)
    contexts: dict[str, tuple[str, ...]]  # the tagger input: earlier context plus itself (D85)
    teacher: Teacher
    labels: Labels  # the teacher's labels of eligible messages
    vectors: dict[str, Vector]  # current vectors only
    embed_version: str


def _teacher_labels(conn: psycopg.Connection, model_id: str) -> tuple[Teacher, Labels]:
    row = conn.execute(LATEST_VERSION_SQL, (model_id,)).fetchone()
    if row is None:
        raise NoTeacherTagsError
    teacher = Teacher(model_id, str(row[0]))
    found = conn.execute(TAGS_SQL, (model_id, teacher.prompt_version))
    return teacher, {str(key): (str(topic), str(sentiment)) for key, topic, sentiment in found}


def tagger_contexts(index: EligibleIndex, ids: Iterable[str]) -> dict[str, tuple[str, ...]]:
    """The messages in each ID's tagger input: the earlier context, then the message (D85, D89)."""
    return {m: (*(p.message_id for p in index.before(m, TAG_CONTEXT_MESSAGES)), m) for m in ids}


def load_corpus(url: str, model_id: str, stand_in: tuple[Teacher, StandIn] | None = None) -> Corpus:
    """Read the corpus. With `stand_in`, the teacher labels come from it and no tag is read."""
    version = embed_version(EMBED_MODEL_ID)
    with psycopg.connect(url) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        rows = conn.execute(SOURCE_SQL).fetchall()
        source = [SourceMessage(*(str(value) for value in row)) for row in rows]
        # SOURCE_SQL joins a dbt table. A message it lacks would silently leave E and the
        # contexts, so require it to cover everything that is eligible.
        eligible = {str(row[1]) for row in conn.execute(ELIGIBLE_SQL)}
        if eligible != {m.message_id for m in source}:
            raise StaleWarehouseError
        index = EligibleIndex(Message(m.message_id, m.thread_id, m.text) for m in source)
        windows = {w.message_id: w.member_ids for w in build_windows(source)}
        if stand_in is None:
            teacher, labels = _teacher_labels(conn, model_id)
        else:
            teacher, labels = stand_in[0], stand_in[1](index)
        vectors: dict[str, Vector] = {}
        for key, members, embedding in conn.execute(VECTORS_SQL, (version, EMBED_MODEL_ID)):
            if windows.get(str(key)) == tuple(str(m) for m in members):
                vectors[str(key)] = np.asarray(json.loads(embedding), dtype=np.float64)
    order = tuple(m.message_id for m in source)
    return Corpus(
        index=index,
        order=order,
        sessions={m.message_id: (m.thread_id, m.session_id) for m in source},
        windows=windows,
        contexts=tagger_contexts(index, order),
        teacher=teacher,
        labels={m: tag for m, tag in labels.items() if m in index},
        vectors=vectors,
        embed_version=version,
    )
