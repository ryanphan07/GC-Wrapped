"""`make eval-provenance` (D143): fixed lines about the stored eval runs, reading files only."""

import hashlib
import json
import logging
import subprocess
from dataclasses import replace
from pathlib import Path

import psycopg
import pytest

from gcwrapped import eval_provenance
from gcwrapped.answers import evaluation as answers
from gcwrapped.answers.prompt import prompt_version_for
from gcwrapped.cli import main
from gcwrapped.labeling.files import write_questions
from gcwrapped.labeling.schema import QuestionLabel
from gcwrapped.retrieval import commands as retrieval_commands
from gcwrapped.retrieval import evaluation as retrieval
from gcwrapped.tagging import model
from test_makefile_landing import REPO, _dry_run

SENTINEL = "SENTINELTEXT"
STAMP = "2026-01-01T00:00:00+00:00"
EMBED = "a" * 12
CORPUS = "b" * 12
OTHER = "c" * 12


def _id(n: int) -> str:
    return f"{n:064x}"


VERSIONS = {
    variant: prompt_version_for(model.spec_for(model.MODEL_ID).chat_template_kwargs, variant)
    for variant in ("a", "b")
}
QUESTIONS = [
    QuestionLabel("q001", f"first {SENTINEL}?", (_id(2), _id(1)), _id(1), STAMP),
    QuestionLabel("q002", f"second {SENTINEL}?", (_id(3),), _id(3), STAMP),
]
# The definition, written out apart from the code: ID, text hash, source, sorted gold; ID order.
EXPECTED_HASH = hashlib.sha256(
    json.dumps(
        [
            [
                "q001",
                hashlib.sha256(f"first {SENTINEL}?".encode()).hexdigest(),
                _id(1),
                [_id(1), _id(2)],
            ],
            [
                "q002",
                hashlib.sha256(f"second {SENTINEL}?".encode()).hexdigest(),
                _id(3),
                [_id(3)],
            ],
        ],
        separators=(",", ":"),
    ).encode()
).hexdigest()[:12]


def _predictions(method: str) -> retrieval.Predictions:
    rows = tuple(
        retrieval.Row(
            q.question_id,
            retrieval.question_hash(q.question),
            q.source_message_id,
            q.gold_message_ids,
            (_id(9),),
            0.5,
        )
        for q in QUESTIONS
    )
    return retrieval.Predictions(method, EMBED, "real", CORPUS, rows)


def _results() -> answers.Results:
    rows = tuple(
        answers.Row(
            q.question_id,
            retrieval.question_hash(q.question),
            q.source_message_id,
            q.gold_message_ids,
            (_id(9),),
            (_id(9),),
            "answered",
            1.5,
            100,
            10,
        )
        for q in reversed(QUESTIONS)  # the order rows were stored in does not matter
    )
    return answers.Results(EMBED, CORPUS, "vector", rows)


def _store(root: Path) -> None:
    for method in retrieval.METHODS:
        retrieval.write_predictions(root, _predictions(method))
    for version in VERSIONS.values():
        answers.write_results(root, model.MODEL_ID, version, _results())


def _files(directory: Path) -> dict[str, bytes]:
    return {str(p): p.read_bytes() for p in directory.rglob("*") if p.is_file()}


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / f"{SENTINEL}labels"
    directory.mkdir()
    write_questions(directory / "questions.csv", QUESTIONS)
    _store(directory)
    monkeypatch.setenv("GCW_LABEL_DIR", str(directory))

    def refuse(*_: object, **__: object) -> None:
        pytest.fail("a database or a process was used")

    monkeypatch.setattr(psycopg, "connect", refuse)
    monkeypatch.setattr(subprocess, "run", refuse)
    return directory


def _run(capsys: pytest.CaptureFixture[str], synthetic: bool = False) -> tuple[int, list[str]]:
    code = eval_provenance.run(synthetic)
    out = capsys.readouterr()
    assert out.err == ""
    return code, out.out.splitlines()


def _block(*names: str) -> list[str]:
    return [
        *names,
        f"question-set sha256: {EXPECTED_HASH}",
        f"corpus hash: {CORPUS}",
        f"embed version: {EMBED}",
    ]


def test_it_prints_every_stored_run_as_fixed_lines_and_writes_nothing(
    root: Path, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    before = _files(root)
    caplog.set_level(logging.DEBUG)
    assert main(["eval-provenance"]) == 0
    out = capsys.readouterr()
    assert out.err == ""
    assert out.out.splitlines() == [
        "questions source: real",
        "questions: 2",
        f"question-set sha256: {EXPECTED_HASH}",
        *_block("run: retrieval-eval", "method: vector"),
        *_block("run: retrieval-eval", "method: hybrid"),
        *_block("run: answer-eval", "variant: a", f"model id: {model.MODEL_ID}"),
        *_block("run: answer-eval", "variant: b", f"model id: {model.MODEL_ID}"),
        "all agree: yes",
        "eval-provenance: ok",
    ]
    for text in (out.out, caplog.text):
        assert SENTINEL not in text and "first" not in text and str(root) not in text
        assert not any(_id(n) in text for n in (1, 2, 3, 9))
    assert _files(root) == before


def test_only_the_stored_runs_are_listed(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    retrieval.predictions_path(root, "hybrid").unlink()
    answers.results_path(root, model.MODEL_ID, VERSIONS["b"]).unlink()
    code, lines = _run(capsys)
    assert code == 0
    assert "method: hybrid" not in lines and "variant: b" not in lines
    assert lines[-2:] == ["all agree: yes", "eval-provenance: ok"]


def _other_corpus(root: Path) -> None:
    retrieval.write_predictions(root, replace(_predictions("hybrid"), corpus_hash=OTHER))


def _other_embed_version(root: Path) -> None:
    answers.write_results(
        root, model.MODEL_ID, VERSIONS["b"], replace(_results(), embed_version=OTHER)
    )


def _a_run_with_a_question_fewer(root: Path) -> None:
    found = _results()
    answers.write_results(root, model.MODEL_ID, VERSIONS["a"], replace(found, rows=found.rows[:1]))


def _a_run_with_cut_gold(root: Path) -> None:
    found = _predictions("vector")
    cut = replace(found.rows[0], gold_message_ids=(_id(1),))
    retrieval.write_predictions(root, replace(found, rows=(cut, *found.rows[1:])))


def _an_edited_question(root: Path) -> None:
    edited = replace(QUESTIONS[1], question=f"reworded {SENTINEL}?")
    write_questions(root / "questions.csv", [QUESTIONS[0], edited])


@pytest.mark.parametrize(
    "change",
    [
        _other_corpus,
        _other_embed_version,
        _a_run_with_a_question_fewer,
        _a_run_with_cut_gold,
        _an_edited_question,
    ],
)
def test_any_difference_is_reported_and_is_not_a_failure(
    root: Path, capsys: pytest.CaptureFixture[str], change: object
) -> None:
    assert callable(change)
    change(root)
    code, lines = _run(capsys)
    assert code == 0
    assert lines[-2:] == ["all agree: no", "eval-provenance: ok"]
    assert SENTINEL not in "\n".join(lines)


def _drop_retrieval_runs(root: Path) -> None:
    for method in retrieval.METHODS:
        retrieval.predictions_path(root, method).unlink()


def _drop_answer_runs(root: Path) -> None:
    for version in VERSIONS.values():
        answers.results_path(root, model.MODEL_ID, version).unlink()


@pytest.mark.parametrize(
    ("damage", "line"),
    [
        (
            lambda root: (root / "questions.csv").unlink(),
            "eval-provenance: failed at questions (NoScorableQuestionsError)",
        ),
        (
            _drop_retrieval_runs,
            "eval-provenance: failed at predictions (RetrievalPredictionsError)",
        ),
        (
            _drop_answer_runs,
            "eval-provenance: failed at predictions (AnswerResultsError)",
        ),
        (
            lambda root: retrieval.predictions_path(root, "vector").write_text(SENTINEL),
            "eval-provenance: failed at predictions (RetrievalPredictionsError)",
        ),
        (
            lambda root: answers.results_path(root, model.MODEL_ID, VERSIONS["b"]).write_text(
                SENTINEL
            ),
            "eval-provenance: failed at predictions (AnswerResultsError)",
        ),
        (
            lambda root: (root / "questions.csv").write_text(SENTINEL),
            "eval-provenance: failed at questions (LabelFileError)",
        ),
    ],
)
def test_a_missing_or_malformed_file_fails_with_one_fixed_line(
    root: Path, capsys: pytest.CaptureFixture[str], damage: object, line: str
) -> None:
    assert callable(damage)
    damage(root)
    assert _run(capsys) == (1, [line])


def test_a_label_directory_inside_the_repo_is_refused(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GCW_LABEL_DIR", str(REPO / "tests"))
    assert _run(capsys) == (1, ["eval-provenance: failed at label directory (LabelDirError)"])


def test_synthetic_reads_the_committed_questions_and_the_temporary_directory(
    root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(retrieval_commands, "SYNTHETIC_QUESTIONS", root / "questions.csv")
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    monkeypatch.setenv("GCW_LABEL_DIR", "")
    code, lines = _run(capsys, synthetic=True)  # nothing run yet in the temporary directory
    assert (code, lines) == (
        1,
        ["eval-provenance: failed at predictions (RetrievalPredictionsError)"],
    )
    (synthetic_root,) = tmp_path.glob("gcw-synthetic-eval-*")
    _store(synthetic_root)
    code, lines = _run(capsys, synthetic=True)
    assert code == 0
    assert lines[0] == "questions source: synthetic"
    assert lines[-2:] == ["all agree: yes", "eval-provenance: ok"]


def test_the_make_target_passes_synthetic_and_is_phony() -> None:
    assert _dry_run("eval-provenance") == ["uv run gcw eval-provenance "]
    assert _dry_run("eval-provenance", SYNTHETIC="1") == ["uv run gcw eval-provenance --synthetic"]
    phony = (REPO / "Makefile").read_text().split(".PHONY:")[1].split("\n")[0]
    assert " eval-provenance " in phony
