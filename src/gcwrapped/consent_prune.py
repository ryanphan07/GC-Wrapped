"""`make consent-prune [APPLY=1]` (D101, D105): remove everything derived from a message that is no
longer eligible.

A message is eligible when its sender is local_ok and it is user text (D88, D95). When a sender
revokes consent (or a thread is purged, or a placeholder pattern starts to match), what was derived
from their messages must leave every store, not just be hidden:
  - enrich.message_tags rows (the same delete `make tag` runs first),
  - enrich.message_embeddings rows whose centre or any window member is ineligible (D105): that
    message's text shaped the vector,
  - rows of tag_labels.csv in GCW_LABEL_DIR (hand labels),
  - gold message references in questions.csv; a question left with no gold is dropped, and so is a
    question whose source message is ineligible (a question must contain its source in its gold,
    and its wording was written while reading that message),
  - rows of predictions/*.csv (stored tag-eval predictions), rows of retrieval/*.json (stored
    retrieval results) and rows of answers/*.json (stored answer-eval results, D112) that refer to
    an ineligible message,
  - rows of grades/*.csv (hand grades, D120) whose cited messages include an ineligible one, or
    whose question is no longer in questions.csv after the pruning above. Counted with the
    prediction rows.
  - invite links and their usage rows (serve.links, serve.usage, D154) of a member who may no
    longer be served: consent no longer yes, or no eligible message left. The invite file is not
    rewritten here; the next invite-links drops the revoked member's row.
Ids-only files (the frozen samples, skips.csv) and experiment verdicts (numbers only) are untouched.

A retrieval or answers file in an old format (the strict reader rejects it, but every row's message
IDs can be read) cannot be rewritten row by row. It is deleted whole if any row refers to an
ineligible message, else left alone, so a file format never blocks a revocation (D118). A file
whose row IDs cannot be read fails the run.

"Ineligible messages with derived records" counts the distinct ineligible message IDs that any of
the above still refers to, not every ineligible message.

Dry run by default: the database deletes run in a transaction that is rolled back and no file is
written. APPLY commits it and rewrites each changed file atomically (a temporary file, then a
rename, mode 0600). A rerun finds nothing left. Output is fixed lines of numbers, shape-checked
before printing; a failure prints a step name and an exception type only.
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

import psycopg

from gcwrapped.answers import evaluation as answers
from gcwrapped.answers import grades
from gcwrapped.config import LabelSettings
from gcwrapped.db import database_name, database_url
from gcwrapped.docker import start_database
from gcwrapped.labeling.commands import resolve_label_dir
from gcwrapped.labeling.files import (
    MESSAGE_ID,
    read_questions,
    read_tags,
    write_questions,
    write_tags,
)
from gcwrapped.labeling.schema import QUESTIONS_FILE, TAG_LABELS_FILE, QuestionLabel
from gcwrapped.metrics import ALLOWED_DATABASES, UnexpectedDatabaseError
from gcwrapped.migrate import migrate
from gcwrapped.retrieval import evaluation as retrieval
from gcwrapped.retrieval.search import PRUNE_EMBEDDINGS_SQL
from gcwrapped.serve import links
from gcwrapped.tagging import evaluation
from gcwrapped.tagging.runner import PRUNE_SQL

COMMAND = "consent-prune"
STEP_DATABASE = "database"
STEP_LABEL_DIR = "label directory"
STEP_DOCKER = "docker"
STEP_PRUNE = "prune"
STEP_RENDER = "render"

_DB = "|".join(sorted(ALLOWED_DATABASES))
SHAPES = (
    rf"target database: ({_DB})",
    r"ineligible messages with derived records: \d+",
    r"tags to prune: \d+",
    r"embedding rows to prune: \d+",
    r"label rows to prune: \d+",
    r"question gold references to prune: \d+",
    r"questions left with no gold: \d+",
    r"prediction rows to prune: \d+",
    r"old-format eval files to delete: \d+",
    r"invite links to prune: \d+",
    r"usage rows to prune: \d+",
    r"mode: (dry run|applied)",
    r"consent-prune: ok",
)
FAILED_AT_SHAPE = (
    rf"{COMMAND}: failed at (database|label directory|docker|prune|render) "
    r"\([A-Za-z_][A-Za-z0-9_]*\)"
)
ELIGIBLE_IDS_SQL = """
SELECT e.message_key
FROM analytics.fct_message_eligibility AS e
JOIN analytics.fct_message_text AS x USING (message_key)
WHERE e.local_ok AND x.has_user_text
"""
# Conflicts with the lock `make tag` and `make embed` hold while they check consent and store a
# batch, not with plain reads. So a prune waits for a batch being stored and then sees its rows.
LOCK_SQL = "LOCK TABLE enrich.message_tags, enrich.message_embeddings IN SHARE ROW EXCLUSIVE MODE"
_PREDICTIONS_FILE = re.compile(r"(?P<model>[A-Za-z0-9._-]+)__(?P<version>[0-9a-f]{12})\.csv")
_ANSWERS_FILE = re.compile(r"(?P<model>[A-Za-z0-9._-]+)__(?P<version>[0-9a-f]{12})\.json")
_GRADES_FILE = re.compile(r"(?P<model>[A-Za-z0-9._-]+)__(?P<version>[0-9a-f]{12})\.csv")
# The per-row lists of message IDs, beside source_message_id, in each kind of eval file.
_RETRIEVAL_ID_LISTS = ("gold_message_ids", "retrieved_message_ids")
_ANSWER_ID_LISTS = ("gold_message_ids", "numbered_message_ids", "cited_message_ids")


class PruneError(Exception):
    """Base of consent-prune failures. Only the class name is ever printed."""


class ShapeError(PruneError):
    """A rendered line did not match its allowed shape."""


class UnexpectedPredictionsFileError(PruneError):
    """A .csv in predictions/ is not named <model id>__<prompt version>.csv, a .json in
    retrieval/ is not named <method>.json, or a .json in answers/ or a .csv in grades/ is not
    named <model id>__<answer prompt version>."""


@dataclass(frozen=True)
class FilePlan:
    """What the private files hold that is no longer eligible, and what each file becomes."""

    referenced_ineligible: frozenset[str]
    label_rows: int
    gold_references: int
    questions_without_gold: int
    prediction_rows: int
    old_format_files: int  # eval files to delete whole (D118)
    writes: tuple[Callable[[], None], ...]  # one per changed file, each atomic


@dataclass(frozen=True)
class PruneResult:
    ineligible_messages: int
    tags: int
    embeddings: int
    label_rows: int
    gold_references: int
    questions_without_gold: int
    prediction_rows: int
    old_format_files: int
    invite_links: int
    usage_rows: int
    applied: bool


def eligible_ids(conn: psycopg.Connection) -> frozenset[str]:
    return frozenset(str(key) for (key,) in conn.execute(ELIGIBLE_IDS_SQL))


def _prune_question(label: QuestionLabel, eligible: frozenset[str]) -> QuestionLabel | None:
    """The question with its ineligible gold removed, or None if it must be dropped."""
    gold = tuple(g for g in label.gold_message_ids if g in eligible)
    if not gold or label.source_message_id not in eligible:
        return None
    if gold == label.gold_message_ids:
        return label
    return QuestionLabel(
        label.question_id, label.question, gold, label.source_message_id, label.labeled_at
    )


def read_row_ids(path: Path, id_lists: tuple[str, ...]) -> frozenset[str] | None:
    """The pruning reader (D118): every message ID the rows of an eval file refer to, whatever else
    the file holds. None if there is no row, or any row's IDs cannot all be read."""
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))["rows"]
        if not isinstance(rows, list) or not rows:
            return None
        found: list[object] = []
        for row in rows:
            found.append(row["source_message_id"])
            for name in id_lists:
                if not isinstance(row[name], list):
                    return None
                found.extend(row[name])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not all(isinstance(m, str) and MESSAGE_ID.fullmatch(m) for m in found):
        return None
    return frozenset(str(m) for m in found)


def plan_files(label_dir: Path, eligible: frozenset[str]) -> FilePlan:
    """Read every private file (validating it), count what is ineligible, and prepare the writes."""
    referenced: set[str] = set()
    writes: list[Callable[[], None]] = []

    tags_path = label_dir / TAG_LABELS_FILE
    tags = read_tags(tags_path)
    kept_tags = [t for t in tags if t.message_id in eligible]
    referenced |= {t.message_id for t in tags if t.message_id not in eligible}
    if len(kept_tags) != len(tags):
        writes.append(partial(write_tags, tags_path, kept_tags))

    questions_path = label_dir / QUESTIONS_FILE
    questions = read_questions(questions_path)
    kept_questions: list[QuestionLabel] = []
    gold_references = 0
    without_gold = 0
    for question in questions:
        referenced |= {g for g in question.gold_message_ids if g not in eligible}
        referenced |= {question.source_message_id} - eligible
        gold_references += sum(1 for g in question.gold_message_ids if g not in eligible)
        pruned = _prune_question(question, eligible)
        if pruned is None:
            without_gold += 1
        else:
            kept_questions.append(pruned)
    if gold_references or without_gold:
        writes.append(partial(write_questions, questions_path, kept_questions))

    prediction_rows = 0
    old_format_files = 0

    def plan_old_format(path: Path, id_lists: tuple[str, ...], rejected: Exception) -> None:
        nonlocal old_format_files
        ids = read_row_ids(path, id_lists)
        if ids is None:
            raise rejected  # unreadable: fail closed
        if ids - eligible:
            referenced.update(ids - eligible)
            old_format_files += 1
            writes.append(path.unlink)

    folder = label_dir / evaluation.PREDICTIONS_DIR
    for path in sorted(folder.glob("*.csv")) if folder.is_dir() else []:
        match = _PREDICTIONS_FILE.fullmatch(path.name)
        if match is None:
            raise UnexpectedPredictionsFileError
        model_id, version = match["model"], match["version"]
        rows = evaluation.read_predictions(label_dir, model_id, version)
        kept = [r for r in rows.values() if r.message_id in eligible]
        referenced |= {m for m in rows if m not in eligible}
        if len(kept) != len(rows):
            prediction_rows += len(rows) - len(kept)
            writes.append(partial(evaluation.write_predictions, label_dir, model_id, version, kept))

    folder = label_dir / retrieval.PREDICTIONS_DIR
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        if path.stem not in retrieval.METHODS:
            raise UnexpectedPredictionsFileError
        try:
            stored = retrieval.read_predictions(label_dir, path.stem)
        except retrieval.RetrievalPredictionsError as exc:
            plan_old_format(path, _RETRIEVAL_ID_LISTS, exc)
            continue
        current = tuple(r for r in stored.rows if all(m in eligible for m in r.referenced_ids))
        referenced |= {m for r in stored.rows for m in r.referenced_ids if m not in eligible}
        if len(current) != len(stored.rows):
            prediction_rows += len(stored.rows) - len(current)
            writes.append(
                partial(retrieval.write_predictions, label_dir, replace(stored, rows=current))
            )
    folder = label_dir / answers.RESULTS_DIR
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        match = _ANSWERS_FILE.fullmatch(path.name)
        if match is None:
            raise UnexpectedPredictionsFileError
        model_id, version = match["model"], match["version"]
        try:
            results = answers.read_results(label_dir, model_id, version)
        except answers.AnswerResultsError as exc:
            plan_old_format(path, _ANSWER_ID_LISTS, exc)
            continue
        remaining = tuple(r for r in results.rows if all(m in eligible for m in r.referenced_ids))
        referenced |= {m for r in results.rows for m in r.referenced_ids if m not in eligible}
        if len(remaining) != len(results.rows):
            prediction_rows += len(results.rows) - len(remaining)
            pruned_results = replace(results, rows=remaining)
            writes.append(
                partial(answers.write_results, label_dir, model_id, version, pruned_results)
            )
    # A grade is of an answer to a question: it goes when the question goes.
    remaining_questions = {q.question_id for q in kept_questions}
    folder = label_dir / grades.GRADES_DIR
    for path in sorted(folder.glob("*.csv")) if folder.is_dir() else []:
        match = _GRADES_FILE.fullmatch(path.name)
        if match is None:
            raise UnexpectedPredictionsFileError
        model_id, version = match["model"], match["version"]
        graded = grades.read_grades(label_dir, model_id, version)
        still = [
            r
            for r in graded
            if r.question_id in remaining_questions
            and all(m in eligible for m in r.cited_message_ids)
        ]
        referenced |= {m for r in graded for m in r.cited_message_ids if m not in eligible}
        if len(still) != len(graded):
            prediction_rows += len(graded) - len(still)
            writes.append(partial(grades.write_grades, label_dir, model_id, version, still))
    return FilePlan(
        referenced_ineligible=frozenset(referenced),
        label_rows=len(tags) - len(kept_tags),
        gold_references=gold_references,
        questions_without_gold=without_gold,
        prediction_rows=prediction_rows,
        old_format_files=old_format_files,
        writes=tuple(writes),
    )


def prune(url: str, label_dir: Path, *, apply: bool) -> PruneResult:
    """Count (and with `apply`, remove) every derived record of an ineligible message.

    The tag delete is the one `make tag` runs and the embedding delete is the complement of what
    search reads; without `apply` both are rolled back, so the dry run counts cannot drift from
    what APPLY removes. Files are planned (and validated) before
    anything is written, and written only after the database delete succeeded.
    """
    migrate(url)  # an unmigrated database has no enrich schema (purge-unlisted does the same)
    with psycopg.connect(url) as conn:
        conn.execute(LOCK_SQL)  # first, so every read below sees the batches it waited for
        eligible = eligible_ids(conn)
        tagged = {
            str(k) for (k,) in conn.execute("SELECT DISTINCT message_key FROM enrich.message_tags")
        }
        plan = plan_files(label_dir, eligible)
        tags = conn.execute(PRUNE_SQL).rowcount
        embeddings = conn.execute(PRUNE_EMBEDDINGS_SQL).fetchall()
        embedded = {str(key) for (keys,) in embeddings for key in keys}
        invite_links, usage_rows = links.prune(conn)
        if apply:
            conn.commit()
            for write in plan.writes:
                write()
        else:
            conn.rollback()
    return PruneResult(
        ineligible_messages=len(plan.referenced_ineligible | ((tagged | embedded) - eligible)),
        tags=tags,
        embeddings=len(embeddings),
        label_rows=plan.label_rows,
        gold_references=plan.gold_references,
        questions_without_gold=plan.questions_without_gold,
        prediction_rows=plan.prediction_rows,
        old_format_files=plan.old_format_files,
        invite_links=invite_links,
        usage_rows=usage_rows,
        applied=apply,
    )


def render(database: str, result: PruneResult) -> list[str]:
    lines = [
        f"target database: {database}",
        f"ineligible messages with derived records: {result.ineligible_messages}",
        f"tags to prune: {result.tags}",
        f"embedding rows to prune: {result.embeddings}",
        f"label rows to prune: {result.label_rows}",
        f"question gold references to prune: {result.gold_references}",
        f"questions left with no gold: {result.questions_without_gold}",
        f"prediction rows to prune: {result.prediction_rows}",
        f"old-format eval files to delete: {result.old_format_files}",
        f"invite links to prune: {result.invite_links}",
        f"usage rows to prune: {result.usage_rows}",
        f"mode: {'applied' if result.applied else 'dry run'}",
        f"{COMMAND}: ok",
    ]
    if len(lines) != len(SHAPES):
        raise ShapeError
    for line, shape in zip(lines, SHAPES, strict=True):
        if re.fullmatch(shape, line) is None:
            raise ShapeError
    return lines


def failure_line(step: str, exc: BaseException) -> str:
    line = f"{COMMAND}: failed at {step} ({type(exc).__name__})"
    if re.fullmatch(FAILED_AT_SHAPE, line) is None:  # only a weird exception name can land here
        line = f"{COMMAND}: failed at {step} (Exception)"
    return line


def run(apply: bool = False, start_db: Callable[[], None] = start_database) -> int:
    """`make consent-prune [APPLY=1]`: guards, then prune, then fixed lines."""
    step = STEP_DATABASE
    try:
        url = database_url()
        database = database_name(url)
        if database not in ALLOWED_DATABASES:
            raise UnexpectedDatabaseError
        step = STEP_LABEL_DIR
        label_dir = resolve_label_dir(LabelSettings().gcw_label_dir)
        step = STEP_DOCKER
        start_db()
        step = STEP_PRUNE
        result = prune(url, label_dir, apply=apply)
        step = STEP_RENDER
        lines = render(database, result)
    except Exception as exc:  # type name only: driver and OS messages can echo values
        print(failure_line(step, exc))
        return 1
    print(*lines, sep="\n")
    return 0
