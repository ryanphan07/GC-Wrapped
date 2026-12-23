"""A thread spread over several message files, and files that are not message files. Synthetic."""

import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from gcwrapped.parsers import instagram_format as fmt
from gcwrapped.parsers.instagram import (
    ParseError,
    ParseStats,
    parse_export,
    parse_export_consented,
)

THREAD = "111222333"
TEXT = "SENTINELTEXT"
SENDER = "SENTINELNAME"


def _message(content: str = TEXT, timestamp_ms: int = 1_700_000_000_000) -> dict[str, object]:
    return {
        fmt.KEY_SENDER: SENDER,
        fmt.KEY_TIMESTAMP_MS: timestamp_ms,
        fmt.KEY_CONTENT: content,
    }


def _export(root: Path, files: dict[int, object]) -> Path:
    """An export root with one thread whose message_N.json files hold the given bodies."""
    folder = root / fmt.MESSAGES_DIR / f"sentinelchat_{THREAD}"
    folder.mkdir(parents=True)
    for number, body in files.items():
        (folder / f"message_{number}.json").write_text(json.dumps(body), encoding="utf-8")
    return root


def _file(*messages: object) -> dict[str, object]:
    return {fmt.KEY_MESSAGES: list(messages)}


def test_message_files_are_read_in_number_order_not_text_order(tmp_path: Path) -> None:
    numbers = (10, 2, 1, 11)
    root = _export(tmp_path, {n: _file(_message(f"file {n}")) for n in numbers})

    messages = list(parse_export([root]))

    assert [m.content for m in messages] == ["file 1", "file 2", "file 10", "file 11"]
    assert [m.source_file for m in messages] == [
        f"{THREAD}/message_{n}.json" for n in (1, 2, 10, 11)
    ]


@pytest.mark.parametrize("consented", [False, True])
def test_identical_messages_in_different_files_are_both_kept(
    tmp_path: Path, consented: bool
) -> None:
    root = _export(tmp_path, {1: _file(_message()), 2: _file(_message())})
    stats = ParseStats()

    parsed = (
        parse_export_consented([root], {THREAD}, stats)
        if consented
        else parse_export([root], stats)
    )
    keys = [m.message_key for m in parsed]

    assert len(keys) == len(set(keys)) == 2
    assert (stats.messages, stats.duplicates_dropped) == (2, 0)


def test_keys_survive_a_reexport_that_moves_the_file_split(tmp_path: Path) -> None:
    twice: Sequence[object] = (_message(), _message())
    split = _export(tmp_path / "a", {1: _file(twice[0]), 2: _file(twice[1])})
    together = _export(tmp_path / "b", {1: _file(*twice)})
    stats = ParseStats()

    assert {m.message_key for m in parse_export([split])} == {
        m.message_key for m in parse_export([together])
    }
    assert len(list(parse_export([split, together], stats))) == 2
    assert stats.duplicates_dropped == 2


@pytest.mark.parametrize(
    "body",
    [{fmt.KEY_MESSAGES: TEXT}, [TEXT], {"title": TEXT}],
    ids=["not a list", "not an object", "missing"],
)
def test_a_file_without_a_message_list_is_refused_without_its_content(
    tmp_path: Path, body: object
) -> None:
    root = _export(tmp_path, {1: body})

    with pytest.raises(ParseError) as caught:
        list(parse_export([root]))

    assert "SENTINEL" not in str(caught.value)


def test_a_message_that_is_not_an_object_is_refused_without_its_content(tmp_path: Path) -> None:
    root = _export(tmp_path, {1: _file(_message(), TEXT)})

    with pytest.raises(ParseError) as caught:
        list(parse_export([root]))

    assert "SENTINEL" not in str(caught.value)
