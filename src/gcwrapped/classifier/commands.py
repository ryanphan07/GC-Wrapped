"""`make classifier-eval [SYNTHETIC=1]` (D144-D147).

The tagging commands' guards, in the same order: the database must be one of ALLOWED_DATABASES (a
SYNTHETIC=1 run: gcw_dev only), the label directory must resolve outside the repo, and no other GC
Wrapped stack's model containers may be running (inference is timed). Only the db service is
started. The warehouse is only read. Output is fixed lines (see `report`); a failure prints
`classifier-eval: failed at <step> (<exception type>)`, and nothing is stored.

What is stored, under GCW_LABEL_DIR (a temporary directory with SYNTHETIC=1), mode 0600:
  predictions/classifier-<arm>[-secondary]__<version>.csv   the tag-eval row format: IDs only,
                                                            so consent-prune covers it (D101)
  experiments/classifier-<UTC timestamp>.json               the D147 verdict: numbers only
No model is written to disk.
"""

import json
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

from gcwrapped.classifier import arms, data, report, scores, standin
from gcwrapped.classifier.split import split_training
from gcwrapped.docker import require_no_other_stack, start_database
from gcwrapped.labeling.files import read_tags
from gcwrapped.tagging import commands as tagging
from gcwrapped.tagging import evaluation, model

VERDICT_KIND = "classifier"

STEP_DATABASE = "database"
STEP_LABEL_DIR = "label directory"
STEP_LABELS = "labels"
STEP_DOCKER = "docker"
STEP_CORPUS = "corpus"
STEP_PREDICTIONS = "predictions"
STEP_SPLIT = "split"
STEP_VECTORS = "vectors"
STEP_TRAINING = "training"
STEP_SCORING = "scoring"
STEP_VERDICT = "verdict"
STEP_RENDER = "render"


class MissingVectorsError(Exception):
    """An eval or training message has no current vector: run make embed first."""


def _verdict_body(summary: report.Summary, result: scores.Scores) -> dict[str, object]:
    """Numbers, model ids and hashes only."""

    def numbers(scored: scores.Scored) -> dict[str, object]:
        topic, sentiment = scored.result.topic, scored.result.sentiment
        return {
            "topic_accuracy": topic.accuracy,
            "topic_accuracy_interval": list(topic.accuracy_interval),
            "topic_macro_f1": topic.macro_f1,
            "topic_macro_f1_interval": list(topic.macro_f1_interval),
            "sentiment_accuracy": sentiment.accuracy,
            "sentiment_accuracy_interval": list(sentiment.accuracy_interval),
            "sentiment_macro_f1": sentiment.macro_f1,
            "sentiment_macro_f1_interval": list(sentiment.macro_f1_interval),
            "p50_seconds": scored.p50,
            "p95_seconds": scored.p95,
        }

    return {
        "winner": result.winner,
        "labels_source": summary.source,
        "embed_version": summary.embed_version,
        "teacher_model_id": summary.teacher.model_id,
        "teacher_prompt_version": summary.teacher.prompt_version,
        "messages_scored": summary.scored,
        "primary_training_messages": len(summary.split.primary.ids),
        "secondary_training_messages": len(summary.split.secondary.ids),
        "topic_majority_baseline": result.llm.result.topic.baseline,
        "llm": numbers(result.llm),
        "arms": {
            a.run.arm: {
                **numbers(a.primary),
                "version": a.run.version,
                "verdict": a.verdict.text,
                "topic_accuracy_minus_llm": a.minus_llm.difference,
                "topic_accuracy_minus_llm_interval": list(a.minus_llm.interval),
                "secondary_topic_accuracy": a.secondary.result.topic.accuracy,
                "secondary_topic_accuracy_interval": list(
                    a.secondary.result.topic.accuracy_interval
                ),
                "training_seconds": a.run.training_seconds,
            }
            for a in result.arms
        },
        "created_at": datetime.now(UTC).isoformat(),
    }


def _store(root: Path, runs: list[arms.ArmRun], verdict: Path, body: dict[str, object]) -> None:
    for run in runs:
        for secondary, rows in ((False, run.primary), (True, run.secondary)):
            evaluation.write_predictions(root, arms.model_id(run.arm, secondary), run.version, rows)

    def write(handle: TextIO) -> None:
        handle.write(json.dumps(body, indent=2) + "\n")

    evaluation.write_private(verdict, write)


def run_classifier_eval(
    synthetic: bool = False, start_db: Callable[[], None] | None = start_database
) -> int:
    """None for `start_db` = the database is already up."""
    step = STEP_DATABASE
    try:
        url, database = tagging.check_database(synthetic)
        step = STEP_LABEL_DIR
        root = tagging.resolve_root(synthetic)
        target = tagging.Target(url, database, synthetic, root)
        step = STEP_LABELS
        labels = {t.message_id: (t.topic, t.sentiment) for t in read_tags(target.labels)}
        if not labels:
            raise evaluation.NoScorableLabelsError
        step = STEP_DOCKER
        require_no_other_stack()
        if start_db is not None:
            start_db()
        step = STEP_CORPUS
        if synthetic:
            teacher_model = standin.TEACHER.model_id
            corpus = data.load_corpus(url, teacher_model, (standin.TEACHER, standin.teacher_labels))
        else:
            teacher_model = evaluation.promoted_model(url, model.MODEL_ID)
            model.spec_for(teacher_model)
            corpus = data.load_corpus(url, teacher_model)
        step = STEP_LABELS
        eval_ids, dropped = evaluation.split_labels(labels, corpus.index)
        if not eval_ids:
            raise evaluation.NoScorableLabelsError
        step = STEP_PREDICTIONS
        llm_rows = (
            standin.llm_predictions(labels, eval_ids)
            if synthetic
            else evaluation.read_predictions(
                root, corpus.teacher.model_id, corpus.teacher.prompt_version
            )
        )
        scored = [m for m in eval_ids if m in llm_rows]
        if not scored:
            raise evaluation.NoScorableLabelsError
        step = STEP_SPLIT
        candidates = [m for m in corpus.order if m in corpus.labels]
        split = split_training(
            candidates, eval_ids, corpus.sessions, corpus.windows, corpus.contexts
        )
        step = STEP_VECTORS
        # The secondary training set contains the primary one: a window lies inside its session.
        needed = {*eval_ids, *split.primary.ids, *split.secondary.ids}
        missing = len(needed - corpus.vectors.keys())
        if missing:
            print(report.unembedded_line(missing))
            raise MissingVectorsError
        step = STEP_TRAINING
        runs = [arms.run_arm_a(corpus, split, eval_ids)]
        step = STEP_SCORING
        result = scores.score(labels, llm_rows, runs, scored)
        tagged = [m for m in scored if m in corpus.labels]
        summary = report.Summary(
            database=database,
            source=target.source,
            embed_version=corpus.embed_version,
            teacher=corpus.teacher,
            labels=len(labels),
            dropped=dropped,
            unpredicted=len(eval_ids) - len(scored),
            scored=len(scored),
            tagged=len(candidates),
            split=split,
            teacher_topics=Counter(corpus.labels[m][0] for m in split.primary.ids),
            teacher_sentiments=Counter(corpus.labels[m][1] for m in split.primary.ids),
            untagged=sum(1 for m in eval_ids if m not in corpus.labels),
            topic_differs=sum(1 for m in tagged if corpus.labels[m][0] != llm_rows[m].topic),
            sentiment_differs=sum(
                1 for m in tagged if corpus.labels[m][1] != llm_rows[m].sentiment
            ),
        )
        step = STEP_VERDICT
        folder = evaluation.private_subdir(root, evaluation.EXPERIMENTS_DIR)
        verdict_path = evaluation.new_verdict_path(folder, VERDICT_KIND)
        step = STEP_RENDER
        lines = report.render(summary, result, verdict_path.name)
        step = STEP_VERDICT
        _store(root, runs, verdict_path, _verdict_body(summary, result))
    except Exception as exc:  # type name only: driver and OS messages can echo values
        print(report.failure_line(step, exc))
        return 1
    print(*lines, sep="\n")
    return 0
