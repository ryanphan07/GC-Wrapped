"""Stand-ins for SYNTHETIC=1 on gcw_dev: teacher tags and LLM predictions made in memory.

A synthetic run starts the database only, so it neither needs nor overwrites tags in the warehouse
or a stored tag-eval file. The stand-ins exercise the whole pipeline; the numbers they produce mean
nothing about any model.

The teacher's label is a function of the message text alone, so a vector made from the text carries
some of it. The stand-in LLM answers the hand label, except for one message in three (by message
ID), and every answer "takes" one second.
"""

import hashlib
from collections.abc import Mapping, Sequence

from gcwrapped.classifier.data import Labels, Teacher
from gcwrapped.labeling.schema import SENTIMENTS, TOPICS
from gcwrapped.labeling.source import EligibleIndex
from gcwrapped.tagging.evaluation import PredictionRow

TEACHER = Teacher("synthetic-stand-in", "0" * 12)  # no prompt: visibly not a real version
LLM_SECONDS = 1.0
WRONG_ONE_IN = 3


def _number(value: str) -> int:
    return int.from_bytes(hashlib.sha256(value.encode("utf-8")).digest()[:8], "big")


def teacher_labels(index: EligibleIndex) -> Labels:
    labels: Labels = {}
    for ids in index.ids_by_thread().values():
        for message_id in ids:
            n = _number(index.get(message_id).text)
            labels[message_id] = (TOPICS[n % len(TOPICS)], SENTIMENTS[n % len(SENTIMENTS)])
    return labels


def llm_predictions(
    gold: Mapping[str, tuple[str, str]], ids: Sequence[str]
) -> dict[str, PredictionRow]:
    rows: dict[str, PredictionRow] = {}
    for message_id in ids:
        topic, sentiment = gold[message_id]
        if _number(message_id) % WRONG_ONE_IN == 0:
            topic = TOPICS[(TOPICS.index(topic) + 1) % len(TOPICS)]
            sentiment = SENTIMENTS[(SENTIMENTS.index(sentiment) + 1) % len(SENTIMENTS)]
        rows[message_id] = PredictionRow(message_id, topic, sentiment, LLM_SECONDS)
    return rows
