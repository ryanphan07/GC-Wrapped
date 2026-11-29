"""`make eval-provenance [SYNTHETIC=1]` (D143): what the stored eval runs were made on.

Reads the questions file and the stored retrieval-eval and answer-eval runs, the latest of each
because a rerun replaces its file, and says whether they were made on the same questions, corpus and
embed version. It needs no database, service or model, and writes nothing. Output is fixed lines:
counts, hashes and names from closed lists, checked with fullmatch before printing. A failure prints
`eval-provenance: failed at <step> (<exception type>)`.
"""

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from gcwrapped.answers import comparison
from gcwrapped.answers import evaluation as answers
from gcwrapped.answers.prompt import VARIANTS, prompt_version_for
from gcwrapped.labeling.files import read_questions
from gcwrapped.labeling.schema import QuestionLabel
from gcwrapped.retrieval import commands as retrieval_commands
from gcwrapped.retrieval import evaluation as retrieval
from gcwrapped.tagging import commands as tagging
from gcwrapped.tagging import model
from gcwrapped.tagging.report import check_lines

COMMAND = "eval-provenance"
STEP_LABEL_DIR = "label directory"
STEP_QUESTIONS = "questions"
STEP_PREDICTIONS = "predictions"
STEP_RENDER = "render"

# question ID -> (question text hash, source message, sorted gold): what both compares check
Identity = Mapping[str, tuple[str, str, tuple[str, ...]]]

_HEX = r"[0-9a-f]{12}"
_METHODS = "|".join(retrieval.METHODS)
_VARIANTS = "|".join(VARIANTS)
_MODELS = "|".join(re.escape(m) for m in model.REGISTRY)
_RUN_SHAPES = (
    rf"question-set sha256: {_HEX}",
    rf"corpus hash: {_HEX}",
    rf"embed version: {_HEX}",
)


@dataclass(frozen=True)
class Run:
    names: tuple[tuple[str, str], ...]  # (line, shape) pairs that say which run this is
    question_set: str
    corpus_hash: str
    embed_version: str


def question_set_hash(identity: Identity) -> str:
    """12 hex characters of one sha256 over every question's ID, text hash, source message and
    sorted gold, in question ID order (D143)."""
    rows = [[question_id, *identity[question_id]] for question_id in sorted(identity)]
    encoded = json.dumps(rows, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:12]


def file_identity(questions: Sequence[QuestionLabel]) -> Identity:
    """The identity of the questions file as it stands: nothing dropped, no gold cut."""
    return {
        q.question_id: (
            retrieval.question_hash(q.question),
            q.source_message_id,
            tuple(sorted(q.gold_message_ids)),
        )
        for q in questions
    }


def _retrieval_runs(root: Path) -> list[Run]:
    runs: list[Run] = []
    for method in retrieval.METHODS:
        if not retrieval.predictions_path(root, method).exists():
            continue
        found = retrieval.read_predictions(root, method)
        names = (
            ("run: retrieval-eval", r"run: retrieval-eval"),
            (f"method: {method}", rf"method: ({_METHODS})"),
        )
        hashed = question_set_hash(retrieval.question_set(found))
        runs.append(Run(names, hashed, found.corpus_hash, found.embed_version))
    if not runs:
        raise retrieval.RetrievalPredictionsError
    return runs


def _answer_runs(root: Path) -> list[Run]:
    """The runs of the current prompt versions, for every registered model that has one: which
    model is promoted is in the database, which this command does not read."""
    runs: list[Run] = []
    for variant in VARIANTS:
        for model_id, spec in model.REGISTRY.items():
            version = prompt_version_for(spec.chat_template_kwargs, variant)
            if not answers.results_path(root, model_id, version).exists():
                continue
            found = answers.read_results(root, model_id, version)
            names = (
                ("run: answer-eval", r"run: answer-eval"),
                (f"variant: {variant}", rf"variant: ({_VARIANTS})"),
                (f"model id: {model_id}", rf"model id: ({_MODELS})"),
            )
            hashed = question_set_hash(comparison.question_set(found))
            runs.append(Run(names, hashed, found.corpus_hash, found.embed_version))
    if not runs:
        raise answers.AnswerResultsError
    return runs


def render(source: str, questions: Sequence[QuestionLabel], runs: Sequence[Run]) -> list[str]:
    file_hash = question_set_hash(file_identity(questions))
    agree = (
        {run.question_set for run in runs} == {file_hash}
        and len({run.corpus_hash for run in runs}) == 1
        and len({run.embed_version for run in runs}) == 1
    )
    pairs = [
        (f"questions source: {source}", r"questions source: (synthetic|real)"),
        (f"questions: {len(questions)}", r"questions: \d+"),
        (f"question-set sha256: {file_hash}", _RUN_SHAPES[0]),
    ]
    for run in runs:
        values = (
            f"question-set sha256: {run.question_set}",
            f"corpus hash: {run.corpus_hash}",
            f"embed version: {run.embed_version}",
        )
        pairs += [*run.names, *zip(values, _RUN_SHAPES, strict=True)]
    pairs += [
        (f"all agree: {'yes' if agree else 'no'}", r"all agree: (yes|no)"),
        (f"{COMMAND}: ok", rf"{COMMAND}: ok"),
    ]
    return check_lines([line for line, _ in pairs], tuple(shape for _, shape in pairs))


def run(synthetic: bool = False) -> int:
    """`make eval-provenance [SYNTHETIC=1]`. SYNTHETIC=1 reads the committed questions and the
    synthetic runs' temporary directory. Disagreement is reported, not a failure."""
    step = STEP_LABEL_DIR
    try:
        root = tagging.resolve_root(synthetic)
        step = STEP_QUESTIONS
        questions = read_questions(retrieval_commands.questions_path(synthetic, root))
        if not questions:
            raise retrieval.NoScorableQuestionsError
        step = STEP_PREDICTIONS
        runs = [*_retrieval_runs(root), *_answer_runs(root)]
        step = STEP_RENDER
        lines = render("synthetic" if synthetic else "real", questions, runs)
    except Exception as exc:  # type name only: OS and parse messages can echo values
        print(f"{COMMAND}: failed at {step} ({type(exc).__name__})")
        return 1
    print(*lines, sep="\n")
    return 0
