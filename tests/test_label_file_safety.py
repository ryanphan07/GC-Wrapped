"""Hand labels cannot be made again: a failed or invalid write must leave the file as it was."""

import os
from pathlib import Path
from typing import NoReturn

import pytest

from gcwrapped.labeling import files
from gcwrapped.labeling.schema import (
    SENTIMENTS,
    TOPICS,
    QuestionLabel,
    Skip,
    TagLabel,
)

WHEN = "2026-01-05T09:00:00+00:00"
MESSAGE, OTHER = "a" * 64, "b" * 64


def _tag(message_id: str = MESSAGE, labeled_at: str = WHEN) -> TagLabel:
    return TagLabel(message_id, next(iter(TOPICS)), next(iter(SENTIMENTS)), labeled_at)


def _question(question_id: str = "q0001") -> QuestionLabel:
    return QuestionLabel(question_id, "SENTINELQUESTION?", (MESSAGE,), MESSAGE, WHEN)


@pytest.mark.parametrize("error", [OSError, KeyboardInterrupt])
def test_an_interrupted_write_keeps_the_old_labels_and_leaves_nothing_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: type[BaseException]
) -> None:
    path = tmp_path / "tags.csv"
    files.write_tags(path, [_tag()])
    before = path.read_bytes()

    def fail(*_args: object) -> NoReturn:
        raise error

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(error):
        files.write_tags(path, [_tag(), _tag(OTHER)])

    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


def test_the_same_message_labeled_twice_is_not_written(tmp_path: Path) -> None:
    path = tmp_path / "tags.csv"
    with pytest.raises(files.LabelFileError):
        files.write_tags(path, [_tag(), _tag()])
    assert not path.exists()


def test_a_question_id_used_twice_is_not_written(tmp_path: Path) -> None:
    path = tmp_path / "questions.csv"
    with pytest.raises(files.LabelFileError):
        files.write_questions(path, [_question(), _question()])
    assert not path.exists()


def test_a_question_id_used_twice_in_a_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "questions.csv"
    files.write_questions(path, [_question()])
    header, row = path.read_text(encoding="utf-8").splitlines()
    path.write_text(f"{header}\n{row}\n{row}\n", encoding="utf-8")

    with pytest.raises(files.LabelFileError) as caught:
        files.read_questions(path)

    assert "SENTINEL" not in str(caught.value)


@pytest.mark.parametrize("skip", [Skip("not-a-message-id", WHEN), Skip(MESSAGE, "yesterday")])
def test_a_malformed_skip_row_is_refused(tmp_path: Path, skip: Skip) -> None:
    path = tmp_path / "skips.csv"
    files.write_skips(path, [skip])
    with pytest.raises(files.LabelFileError):
        files.read_skips(path)


def test_a_tag_without_a_real_timestamp_is_not_written(tmp_path: Path) -> None:
    path = tmp_path / "tags.csv"
    with pytest.raises(files.LabelFileError):
        files.write_tags(path, [_tag(labeled_at="yesterday")])
    assert not path.exists()
