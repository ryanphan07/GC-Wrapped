"""Run one classifier arm: train on both splits, then predict E one message at a time.

An arm's predictions are the same rows tag-eval stores (message_id, topic, sentiment, seconds), so
they are scored by the same code and pruned by consent-prune like any other predictions file.
"""

import hashlib
import json
import time
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from threadpoolctl import threadpool_limits

from gcwrapped.classifier import logreg
from gcwrapped.classifier.data import Corpus
from gcwrapped.classifier.split import Split, Training
from gcwrapped.tagging.evaluation import PredictionRow

ARM_A = "a"


@dataclass(frozen=True)
class ArmRun:
    arm: str  # "a"
    version: str  # 12 hex: what shaped this arm's predictions
    primary: tuple[PredictionRow, ...]  # one per eval message, in the order given
    secondary: tuple[PredictionRow, ...]
    training_seconds: float  # the primary split's training, both tasks
    details: tuple[str, ...]  # the arm's own report lines, shape-checked with the rest


def model_id(arm: str, secondary: bool = False) -> str:
    """The name of an arm's predictions file (with its version)."""
    return f"classifier-{arm}-secondary" if secondary else f"classifier-{arm}"


def version_of(*material: object) -> str:
    encoded = json.dumps(material, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:12]


def _fit_logreg(corpus: Corpus, training: Training) -> tuple[logreg.Head, logreg.Head]:
    """(topic head, sentiment head) fitted on one training set against the teacher's labels."""
    x = np.stack([corpus.vectors[m] for m in training.ids])
    groups = [corpus.sessions[m][1] for m in training.ids]  # session ids already name the thread
    topic, sentiment = (
        logreg.fit_head(x, [corpus.labels[m][task] for m in training.ids], groups)
        for task in (0, 1)
    )
    return topic, sentiment


def _predict_logreg(
    corpus: Corpus, heads: tuple[logreg.Head, logreg.Head], eval_ids: Sequence[str]
) -> tuple[PredictionRow, ...]:
    """Times inference only: the vectors already exist for retrieval (D103, D147)."""
    topic, sentiment = heads
    rows: list[PredictionRow] = []
    for message_id in eval_ids:
        vector = corpus.vectors[message_id]
        began = time.perf_counter()
        predicted = (topic.predict(vector), sentiment.predict(vector))
        rows.append(PredictionRow(message_id, *predicted, time.perf_counter() - began))
    return tuple(rows)


def _head_lines(task: str, head: logreg.Head) -> list[str]:
    choice = head.choice
    return [
        f"arm a {task} C: {choice.c:g}",
        f"arm a {task} class weight: {choice.class_weight or 'none'}",
        f"arm a {task} CV macro-F1 against the teacher: {choice.cv_macro_f1:.3f}",
        f"arm a {task} CV accuracy against the teacher: {choice.cv_accuracy:.3f}",
    ]


def run_arm_a(corpus: Corpus, split: Split, eval_ids: Sequence[str]) -> ArmRun:
    with threadpool_limits(limits=logreg.BLAS_THREADS):
        began = time.perf_counter()
        heads = _fit_logreg(corpus, split.primary)
        seconds = time.perf_counter() - began
        primary = _predict_logreg(corpus, heads, eval_ids)
        secondary = _predict_logreg(corpus, _fit_logreg(corpus, split.secondary), eval_ids)
    stopped = sum(head.hit_max_iter for head in heads)
    return ArmRun(
        arm=ARM_A,
        version=version_of(
            ARM_A,
            corpus.embed_version,
            corpus.teacher.model_id,
            corpus.teacher.prompt_version,
            logreg.C_GRID,
            logreg.CLASS_WEIGHTS,
            logreg.MAX_ITER,
            logreg.FOLDS,
        ),
        primary=primary,
        secondary=secondary,
        training_seconds=seconds,
        details=(
            *_head_lines("topic", heads[0]),
            *_head_lines("sentiment", heads[1]),
            f"arm a fits that stopped at the iteration limit: {stopped}",
        ),
    )
