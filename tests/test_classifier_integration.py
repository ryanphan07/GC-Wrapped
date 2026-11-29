"""`make classifier-eval` and consent-prune over its files, against gcw_test.

SQL, the split, scikit-learn, scoring and the files run for real; only docker is replaced (the
starter is None). The dbt objects are views over the raw tables, as in the retrieval tests. Vectors
are planted: one dimension per topic plus noise, stored as `make embed` would, over each message's
real window. Sender names and message text are sentinels that must never be printed or written.
"""

import hashlib
import json
import logging
import random
import re
import stat
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

from conftest import REPO_ROOT
from gcwrapped import consent_prune, docker
from gcwrapped.classifier import commands, report, standin
from gcwrapped.config import get_database_settings
from gcwrapped.labeling.files import write_tags
from gcwrapped.labeling.schema import TagLabel
from gcwrapped.retrieval.embed import vector_literal
from gcwrapped.retrieval.window import (
    DIMENSIONS,
    SOURCE_SQL,
    SourceMessage,
    build_windows,
    embed_version,
)
from gcwrapped.tagging import commands as tagging
from gcwrapped.tagging import evaluation, model
from gcwrapped.tagging.prompt import PROMPT_VERSION
from placeholder_support import create_text_view, drop_text_view
from test_retrieval_integration import SESSION_VIEW_SQL

pytestmark = pytest.mark.integration

SENTINEL = "SENTINELTEXT"
SENDERS = ("SENTINELNAME Ana", "SENTINELNAME Bo", "SENTINELNAME Cy")
DECLINED = "SENTINELNAME Dee"
THREADS = ("111", "222", "333")
SESSIONS_PER_THREAD = 14
SESSION_LENGTH = 6
EVAL_SESSIONS = 7  # the first of each thread
EVAL_POSITIONS = (4, 5)  # the last two, so the next session's tagger input holds one
TOPICS = ("food", "plans", "school", "work")
SENTIMENT_OF = {"food": "positive", "plans": "neutral", "school": "negative", "work": "neutral"}
TEACHER = model.MODEL_ID
STAMP = "2026-11-10T00:00:00+00:00"
HEX64 = re.compile(r"[0-9a-f]{64}")
LLM_SECONDS = 2.0

Key = tuple[str, int, int]  # (thread, session, position)
KEYS = [
    (thread, session, position)
    for thread in THREADS
    for session in range(SESSIONS_PER_THREAD)
    for position in range(SESSION_LENGTH)
]
ID = {key: hashlib.sha256(repr(key).encode()).hexdigest() for key in KEYS}
EVAL_KEYS = [k for k in KEYS if k[1] < EVAL_SESSIONS and k[2] in EVAL_POSITIONS]
DECLINED_KEYS = [("333", 13, 0), ("333", 13, 1)]  # never eligible
N_EVAL = len(EVAL_KEYS)
EVAL_SESSION_MESSAGES = len(THREADS) * EVAL_SESSIONS * SESSION_LENGTH
# Every eval session's last two messages are in the next session's first tagger input: both of its
# first two messages see one.
BY_CONTEXT = len(THREADS) * 2
PRIMARY = len(KEYS) - len(DECLINED_KEYS) - EVAL_SESSION_MESSAGES - BY_CONTEXT


def _topic(key: Key) -> str:
    return TOPICS[int(ID[key][:8], 16) % len(TOPICS)]


def _vector(key: Key) -> list[float]:
    rng = random.Random(ID[key])
    vector = [0.0] * DIMENSIONS
    for i in range(16):
        vector[i] = rng.gauss(0, 0.05)
    vector[TOPICS.index(_topic(key))] += 1.0
    return vector


def _drop_views(conn: psycopg.Connection) -> None:
    drop_text_view(conn)
    conn.execute("DROP VIEW IF EXISTS analytics.fct_message_eligibility")
    conn.execute("DROP VIEW IF EXISTS analytics.fct_messages")


@pytest.fixture
def warehouse(migrated_db: str) -> Iterator[str]:
    get_database_settings.cache_clear()
    with psycopg.connect(migrated_db, autocommit=True) as conn:
        conn.execute("CREATE SCHEMA IF NOT EXISTS analytics")
        _drop_views(conn)
        run = conn.execute(
            "INSERT INTO raw.load_runs (roots_count) VALUES (1) RETURNING load_id"
        ).fetchone()
        assert run is not None
        with conn.transaction():
            for n, key in enumerate(KEYS):
                thread, session, position = key
                sender = DECLINED if key in DECLINED_KEYS else SENDERS[n % len(SENDERS)]
                conn.execute(
                    "INSERT INTO raw.messages (message_key, platform, thread_id, sender_name, "
                    "sent_at, content, media_count, source_file, load_id) VALUES "
                    "(%s, 'instagram', %s, %s, '2024-01-01T00:00:00Z'::timestamptz "
                    "+ make_interval(mins => %s), %s, 0, 'x', %s)",
                    (
                        ID[key],
                        thread,
                        sender,
                        session * 1000 + position,
                        f"{SENTINEL} {_topic(key)} {session} {position}",
                        run[0],
                    ),
                )
        for thread in THREADS:
            for sender in (*SENDERS, DECLINED):
                conn.execute(
                    "INSERT INTO raw.sender_consent (thread_id, sender_name, consent) "
                    "VALUES (%s, %s, %s)",
                    (thread, sender, "no" if sender == DECLINED else "yes"),
                )
        conn.execute(
            "CREATE VIEW analytics.fct_message_eligibility AS "
            "SELECT m.message_key, m.thread_id, m.sender_name, "
            "coalesce(c.consent IN ('yes', 'local'), false) AS local_ok, "
            "coalesce(c.consent = 'yes', false) AS external_ok "
            "FROM raw.messages AS m LEFT JOIN raw.sender_consent AS c "
            "ON c.thread_id = m.thread_id AND c.sender_name = m.sender_name"
        )
        create_text_view(conn)
        conn.execute(SESSION_VIEW_SQL)
        _tag(conn)
        _embed(conn)
    yield migrated_db
    with psycopg.connect(migrated_db, autocommit=True) as conn:
        _drop_views(conn)


def _tag(conn: psycopg.Connection) -> None:
    with conn.transaction():
        for key in KEYS:
            if key not in DECLINED_KEYS:
                conn.execute(
                    "INSERT INTO enrich.message_tags (message_key, topic, sentiment, model_id, "
                    "prompt_version, run_id) VALUES (%s, %s, %s, %s, %s, 'r')",
                    (ID[key], _topic(key), SENTIMENT_OF[_topic(key)], TEACHER, PROMPT_VERSION),
                )


def _embed(conn: psycopg.Connection) -> None:
    """Planted vectors over the windows `make embed` would build."""
    rows = conn.execute(SOURCE_SQL).fetchall()
    windows = build_windows(SourceMessage(*(str(v) for v in row)) for row in rows)
    key_of = {message_id: key for key, message_id in ID.items()}
    with conn.transaction():
        for window in windows:
            conn.execute(
                "INSERT INTO enrich.message_embeddings (message_key, window_message_keys, "
                "embed_version, model_id, embedding, window_tsv) VALUES "
                "(%s, %s, %s, %s, %s::vector, to_tsvector('simple', %s))",
                (
                    window.message_id,
                    list(window.member_ids),
                    embed_version(),
                    model.EMBED_MODEL_ID,
                    vector_literal(_vector(key_of[window.message_id])),
                    window.text,
                ),
            )


def _gold() -> dict[str, tuple[str, str]]:
    return {ID[k]: (_topic(k), SENTIMENT_OF[_topic(k)]) for k in EVAL_KEYS}


def _write_labels(directory: Path) -> Path:
    path = directory / "tag_labels.csv"
    write_tags(path, [TagLabel(i, t, s, STAMP) for i, (t, s) in _gold().items()])
    return path


def _write_llm(directory: Path, skip: int = 0) -> None:
    """A stored tag-eval run: right on every other eval message; one failure."""
    rows = []
    for n, (message_id, (topic, sentiment)) in enumerate(_gold().items()):
        if n < skip:
            continue
        wrong = TOPICS[(TOPICS.index(topic) + 1) % len(TOPICS)]
        predicted = (topic if n % 2 else wrong, sentiment)
        if n == N_EVAL - 1:
            rows.append(evaluation.PredictionRow(message_id, None, None, LLM_SECONDS))
        else:
            rows.append(evaluation.PredictionRow(message_id, *predicted, LLM_SECONDS))
    evaluation.write_predictions(directory, TEACHER, PROMPT_VERSION, rows)


@pytest.fixture
def label_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "labels"
    directory.mkdir()
    _write_labels(directory)
    _write_llm(directory)
    monkeypatch.setenv("GCW_LABEL_DIR", str(directory))
    return directory


def _run(capsys: pytest.CaptureFixture[str], synthetic: bool = False) -> tuple[int, list[str]]:
    code = commands.run_classifier_eval(synthetic=synthetic, start_db=None)
    return code, capsys.readouterr().out.splitlines()


def _value(lines: list[str], name: str) -> str:
    (found,) = [line.removeprefix(f"{name}: ") for line in lines if line.startswith(f"{name}: ")]
    return found


def _predictions(directory: Path) -> dict[str, dict[str, tuple[str | None, str | None]]]:
    """file name -> message ID -> (topic, sentiment), the classifier files only."""
    found = {}
    for path in sorted((directory / "predictions").glob("classifier-*.csv")):
        model_id, version = path.stem.split("__")
        rows = evaluation.read_predictions(directory, model_id, version)
        found[path.name] = {m: (r.topic, r.sentiment) for m, r in rows.items()}
    return found


def _verdicts(directory: Path) -> list[Path]:
    return sorted((directory / "experiments").glob("classifier-*.json"))


def _written(directory: Path) -> list[Path]:
    return [p for p in directory.rglob("*") if p.is_file()]


# --- a run -------------------------------------------------------------------------------------


def test_the_classifier_beats_the_majority_class_on_the_planted_signal(
    warehouse: str, label_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, lines = _run(capsys)

    assert code == 0, lines
    assert report.check(lines) == lines and lines[-1] == "classifier-eval: ok"
    assert _value(lines, "target database") == "gcw_test"
    assert _value(lines, "labels source") == "real"
    assert _value(lines, "teacher model id") == TEACHER
    assert _value(lines, "teacher prompt version") == PROMPT_VERSION
    assert _value(lines, "eval labels scored") == str(N_EVAL)
    assert _value(lines, "messages without a current vector") == "0"
    assert _value(lines, "eligible messages with a teacher tag") == str(len(KEYS) - 2)
    assert _value(lines, "primary training messages") == str(PRIMARY)
    assert _value(lines, "primary excluded (eval message)") == str(N_EVAL)
    assert _value(lines, "primary excluded (session of an eval message)") == str(
        EVAL_SESSION_MESSAGES - N_EVAL
    )
    assert _value(lines, "primary excluded (tagger input holds an eval message)") == str(BY_CONTEXT)
    assert int(_value(lines, "secondary training messages")) > PRIMARY
    majority = float(_value(lines, "topic majority baseline accuracy"))
    assert float(_value(lines, "arm a topic accuracy")) > majority
    assert float(_value(lines, "arm a topic accuracy")) > 0.9
    assert sum(int(_value(lines, f"primary training teacher topic {t}")) for t in TOPICS) == PRIMARY
    # The teacher tagged every eval message with its planted topic; the stored LLM run is wrong on
    # every other one and failed on the last.
    assert int(_value(lines, "eval labels without a teacher tag")) == 0
    differs = "eval messages where the teacher topic differs from the stored LLM prediction"
    assert int(_value(lines, differs)) == N_EVAL // 2 + (1 if (N_EVAL - 1) % 2 else 0)
    assert _value(lines, "llm p50 seconds per message") == "2.000000"
    assert _value(lines, "arm a check lower bound of the difference at least -0.05") == "pass"
    assert (
        _value(lines, "arm a check lower bound of accuracy above the majority baseline") == "pass"
    )
    assert _value(lines, "arm a check p50 at most 0.1 of the llm p50") == "pass"
    assert _value(lines, "arm a verdict") == "better"
    assert _value(lines, "winner") == "a"

    files = _predictions(label_dir)
    assert [name.split("__")[0] for name in files] == ["classifier-a-secondary", "classifier-a"]
    assert all(set(rows) == set(_gold()) for rows in files.values())
    (verdict,) = _verdicts(label_dir)
    assert verdict.name == _value(lines, "verdict file")
    body = json.loads(verdict.read_text(encoding="utf-8"))
    assert body["winner"] == "a" and body["arms"]["a"]["verdict"] == "better"
    assert body["messages_scored"] == N_EVAL and body["primary_training_messages"] == PRIMARY
    for path in (*(label_dir / "predictions").iterdir(), verdict):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_a_rerun_predicts_the_same_and_keeps_both_verdicts(
    warehouse: str, label_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(capsys)[0] == 0
    first = _predictions(label_dir)
    code, lines = _run(capsys)

    assert code == 0
    assert _predictions(label_dir) == first
    assert len(_verdicts(label_dir)) == 2
    assert _verdicts(label_dir)[-1].name == _value(lines, "verdict file")


def test_no_name_or_message_text_reaches_the_output_or_any_written_file(
    warehouse: str,
    label_dir: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    assert commands.run_classifier_eval(start_db=None) == 0
    out = capsys.readouterr()

    assert out.err == ""
    printed = (out.out, out.err, caplog.text)
    assert all(HEX64.search(text) is None for text in printed)  # no message ID
    written = [p.read_text(encoding="utf-8") for p in _written(label_dir)]
    assert len(written) == 5  # labels, the LLM run, two classifier runs, the verdict
    for text in (*printed, *written):
        assert "SENTINEL" not in text.upper()
        assert str(label_dir) not in text
    (verdict,) = _verdicts(label_dir)
    assert HEX64.search(verdict.read_text(encoding="utf-8")) is None


def test_labels_without_an_llm_prediction_are_not_scored_but_still_held_out(
    warehouse: str, label_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_llm(label_dir, skip=3)
    code, lines = _run(capsys)

    assert code == 0, lines
    assert _value(lines, "eval labels without a stored LLM prediction") == "3"
    assert _value(lines, "eval labels scored") == str(N_EVAL - 3)
    assert _value(lines, "primary training messages") == str(PRIMARY)


def test_the_newest_prompt_version_of_the_promoted_model_is_the_teacher(
    warehouse: str, label_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    newer = "0" * 12
    with psycopg.connect(warehouse, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO enrich.message_tags (message_key, topic, sentiment, model_id, "
            "prompt_version, run_id, tagged_at) VALUES "
            "(%s, 'food', 'neutral', %s, %s, 'r', now() + interval '1 day')",
            (ID[EVAL_KEYS[0]], TEACHER, newer),
        )
    code, lines = _run(capsys)  # its predictions file does not exist

    assert code == 1
    assert lines == ["classifier-eval: failed at predictions (PredictionsError)"]


# --- refusals ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "damage",
    [
        "DELETE FROM enrich.message_embeddings WHERE message_key = %s",
        "UPDATE enrich.message_embeddings SET embed_version = 'old' WHERE message_key = %s",
        # A window that is not the one the message has now: the vector is of other text.
        "UPDATE enrich.message_embeddings SET window_message_keys = ARRAY[message_key] "
        "WHERE message_key = %s",
    ],
)
@pytest.mark.parametrize("which", ["eval", "training"])
def test_a_missing_or_stale_vector_refuses_and_stores_nothing(
    warehouse: str, label_dir: Path, capsys: pytest.CaptureFixture[str], damage: str, which: str
) -> None:
    key = EVAL_KEYS[0] if which == "eval" else ("111", SESSIONS_PER_THREAD - 1, 3)
    with psycopg.connect(warehouse, autocommit=True) as conn:
        conn.execute(damage, (ID[key],))
    before = _written(label_dir)

    code, lines = _run(capsys)

    assert code == 1
    assert lines == [
        "messages without a current vector: 1",
        "classifier-eval: failed at vectors (MissingVectorsError)",
    ]
    assert _written(label_dir) == before and not (label_dir / "experiments").exists()


def test_a_message_that_is_not_trained_on_needs_no_vector(
    warehouse: str, label_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    key = ("111", SESSIONS_PER_THREAD - 1, 3)
    with psycopg.connect(warehouse, autocommit=True) as conn:
        conn.execute("DELETE FROM enrich.message_tags WHERE message_key = %s", (ID[key],))
        conn.execute("DELETE FROM enrich.message_embeddings WHERE message_key = %s", (ID[key],))
    code, lines = _run(capsys)

    assert code == 0, lines
    assert _value(lines, "primary training messages") == str(PRIMARY - 1)


def test_an_eligible_message_the_dbt_tables_lack_refuses(
    warehouse: str, label_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with psycopg.connect(warehouse, autocommit=True) as conn:
        conn.execute("ALTER VIEW analytics.fct_messages RENAME TO fct_messages_all")
        conn.execute(
            "CREATE VIEW analytics.fct_messages AS SELECT * FROM analytics.fct_messages_all "
            f"WHERE message_key <> '{ID[EVAL_KEYS[0]]}'"
        )
    try:
        assert _run(capsys) == (1, ["classifier-eval: failed at corpus (StaleWarehouseError)"])
    finally:
        with psycopg.connect(warehouse, autocommit=True) as conn:
            conn.execute("DROP VIEW analytics.fct_messages")
            conn.execute("DROP VIEW analytics.fct_messages_all")


def test_no_teacher_tags_or_no_llm_run_refuses(
    warehouse: str, label_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    llm = label_dir / "predictions" / f"{TEACHER}__{PROMPT_VERSION}.csv"
    llm.unlink()
    assert _run(capsys) == (1, ["classifier-eval: failed at predictions (PredictionsError)"])

    with psycopg.connect(warehouse, autocommit=True) as conn:
        conn.execute("DELETE FROM enrich.message_tags")
    assert _run(capsys) == (1, ["classifier-eval: failed at corpus (NoTeacherTagsError)"])
    assert not (label_dir / "experiments").exists()


def test_it_refuses_a_database_or_label_directory_it_must_not_use(
    warehouse: str,
    label_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    started: list[str] = []
    start = started.append

    assert commands.run_classifier_eval(synthetic=True, start_db=lambda: start("db")) == 1
    monkeypatch.setenv("GCW_LABEL_DIR", str(REPO_ROOT / "tests"))
    assert commands.run_classifier_eval(start_db=lambda: start("db")) == 1
    monkeypatch.setenv("GCW_DB_NAME", "gcw_other")
    monkeypatch.setenv("DATABASE_URL", "")
    get_database_settings.cache_clear()
    assert commands.run_classifier_eval(start_db=lambda: start("db")) == 1

    assert capsys.readouterr().out.splitlines() == [
        "classifier-eval: failed at database (UnexpectedDatabaseError)",
        "classifier-eval: failed at label directory (LabelDirError)",
        "classifier-eval: failed at database (UnexpectedDatabaseError)",
    ]
    assert started == []
    assert not (REPO_ROOT / "tests" / "predictions").exists()


def test_it_refuses_while_another_stacks_model_servers_run(
    warehouse: str,
    label_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    other = "gc-wrapped-real"
    monkeypatch.setattr(docker, "running_containers", lambda: f"{other}-llm-1\t{other}")
    monkeypatch.setattr("shutil.which", lambda _: "/usr/bin/docker")
    assert _run(capsys) == (1, ["classifier-eval: failed at docker (OtherStackRunning)"])


# --- SYNTHETIC=1 -------------------------------------------------------------------------------


def test_a_synthetic_run_needs_no_tags_or_llm_file_and_stays_in_a_temporary_directory(
    warehouse: str,
    label_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    synthetic = _write_labels(tmp_path)  # stands in for the committed synthetic labels
    monkeypatch.setattr(tagging, "SYNTHETIC_DATABASE", "gcw_test")
    monkeypatch.setattr(tagging, "SYNTHETIC_LABELS", synthetic)
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    with psycopg.connect(warehouse, autocommit=True) as conn:
        conn.execute("DELETE FROM enrich.message_tags")
    before = {p: p.read_bytes() for p in _written(label_dir)}

    code, lines = _run(capsys, synthetic=True)

    assert code == 0, lines
    assert _value(lines, "labels source") == "synthetic"
    assert _value(lines, "teacher model id") == standin.TEACHER.model_id
    assert _value(lines, "llm p50 seconds per message") == "1.000000"
    (root,) = tmp_path.glob("gcw-synthetic-eval-*")
    assert sorted(p.name.split("__")[0] for p in (root / "predictions").iterdir()) == [
        "classifier-a",
        "classifier-a-secondary",
    ]  # the stand-in LLM run is never written, so no stored tag-eval file is overwritten
    assert len(_verdicts(root)) == 1
    assert {p: p.read_bytes() for p in _written(label_dir)} == before


# --- consent-prune (D101) ----------------------------------------------------------------------


def test_consent_prune_counts_and_removes_classifier_predictions_of_an_ineligible_message(
    warehouse: str, label_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(capsys)[0] == 0
    clean = consent_prune.prune(warehouse, label_dir, apply=False)
    assert (clean.prediction_rows, clean.ineligible_messages) == (0, 0)

    gone = ID[EVAL_KEYS[0]]
    with psycopg.connect(warehouse, autocommit=True) as conn:
        (sender,) = conn.execute(
            "SELECT sender_name FROM raw.messages WHERE message_key = %s", (gone,)
        ).fetchone() or ("",)
        conn.execute(
            "UPDATE raw.sender_consent SET consent = 'no' "
            "WHERE sender_name = %s AND thread_id = %s",
            (sender, EVAL_KEYS[0][0]),
        )
        revoked = {
            str(key)
            for (key,) in conn.execute(
                "SELECT message_key FROM raw.messages WHERE sender_name = %s AND thread_id = %s",
                (sender, EVAL_KEYS[0][0]),
            )
        }
    in_eval = len(revoked & set(_gold()))
    assert in_eval >= 1

    dry = consent_prune.prune(warehouse, label_dir, apply=False)
    assert dry.prediction_rows == 3 * in_eval  # the LLM run and both classifier files
    assert all(gone in rows for rows in _predictions(label_dir).values())  # a dry run

    consent_prune.prune(warehouse, label_dir, apply=True)
    for rows in _predictions(label_dir).values():
        assert set(rows) == set(_gold()) - revoked
    assert consent_prune.prune(warehouse, label_dir, apply=False).prediction_rows == 0
