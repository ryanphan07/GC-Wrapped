"""Scoring the arms against the LLM on the same messages (D145, D147), with D92's bootstrap.

Scored messages: hand-labeled, still eligible and predicted by the stored LLM run. The LLM and
every arm are scored on exactly these, so each difference is paired.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from gcwrapped.classifier import verdict
from gcwrapped.classifier.arms import ArmRun
from gcwrapped.tagging import evaluation
from gcwrapped.tagging.scoring import nearest_rank


@dataclass(frozen=True)
class Scored:
    """One source's scores on the scored messages."""

    result: evaluation.EvalResult
    p50: float
    p95: float


@dataclass(frozen=True)
class ArmScore:
    run: ArmRun
    primary: Scored
    secondary: Scored
    minus_llm: evaluation.Difference  # topic accuracy, arm minus LLM
    verdict: verdict.ArmVerdict


@dataclass(frozen=True)
class Scores:
    llm: Scored
    arms: tuple[ArmScore, ...]
    winner: str  # an arm's name, or "none"


def _scored(
    labels: evaluation.Labels, rows: Mapping[str, evaluation.PredictionRow], ids: Sequence[str]
) -> Scored:
    kept = {m: labels[m] for m in ids}
    result = evaluation.evaluate(kept, rows, kept)
    p50, p95 = (nearest_rank(list(result.seconds), percent) for percent in (50, 95))
    assert p50 is not None and p95 is not None  # evaluate refuses an empty set
    return Scored(result, p50, p95)


def _topics(rows: Mapping[str, evaluation.PredictionRow], ids: Sequence[str]) -> list[str | None]:
    return [rows[m].topic for m in ids]


def score(
    labels: evaluation.Labels,
    llm_rows: Mapping[str, evaluation.PredictionRow],
    runs: Sequence[ArmRun],
    ids: Sequence[str],
) -> Scores:
    llm = _scored(labels, llm_rows, ids)
    gold = [labels[m][0] for m in ids]
    arms: list[ArmScore] = []
    for run in runs:
        rows = {r.message_id: r for r in run.primary}
        primary = _scored(labels, rows, ids)
        difference = evaluation.paired_difference(gold, _topics(llm_rows, ids), _topics(rows, ids))
        topic = primary.result.topic
        arms.append(
            ArmScore(
                run=run,
                primary=primary,
                secondary=_scored(labels, {r.message_id: r for r in run.secondary}, ids),
                minus_llm=difference,
                verdict=verdict.judge(
                    difference.interval[0],
                    topic.accuracy_interval[0],
                    topic.baseline,
                    primary.p50,
                    llm.p50,
                ),
            )
        )
    return Scores(
        llm=llm,
        arms=tuple(arms),
        winner=verdict.winner({a.run.arm: a.verdict for a in arms}),
    )
