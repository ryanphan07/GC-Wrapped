"""The messages file beside the invite file: one ready-to-paste message per link, never another
member's, and the owner's marks survive a rerun."""

import csv
import os
import stat
from pathlib import Path
from typing import NoReturn

import pytest

from gcwrapped.config import get_database_settings
from gcwrapped.serve import commands, links
from serve_support import ANA, BO, CY, SENTINEL, T1, TITLES, Warehouse, member_key, served

__all__ = ["served"]  # a fixture: imported so pytest finds it

pytestmark = pytest.mark.integration

BASE = "https://sentinelhost.tail1234.ts.net"
NEW_BASE = "http://127.0.0.1:8601"


def _messages(path: Path) -> Path:
    return path.with_name("invite-messages.txt")


def _tokens(path: Path) -> dict[str, str]:
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["member_id"]: row["link"].split("?k=")[1] for row in csv.DictReader(handle)}


def _blocks(path: Path) -> list[str]:
    text = _messages(path).read_text(encoding="utf-8")
    return [f"### {block}".rstrip("\n") for block in text.split("\n### ")[1:]]


def _block(path: Path, token: str) -> str:
    (block,) = [block for block in _blocks(path) if token in block]
    return block


def _count(served: Warehouse) -> object:
    return served.execute("SELECT count(*) FROM serve.links")[0][0]


@pytest.fixture
def path(served: Warehouse, tmp_path: Path) -> Path:
    """An invite file, with its messages file, after a first run."""
    path = tmp_path / "invite.csv"
    links.invite(served.url, BASE, path)
    return path


def test_one_private_block_per_row_in_the_same_order(served: Warehouse, path: Path) -> None:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    blocks = _blocks(path)

    assert len(blocks) == len(rows) == 6
    assert _messages(path).read_text(encoding="utf-8").startswith(links.MESSAGES_FIRST_LINE + "\n")
    for row, block in zip(rows, blocks, strict=True):
        heading, *message = block.split("\n")
        # the CSV guards a formula-like cell; this file does not
        name, chat = row["member_name"].lstrip("'"), row["chat"].lstrip("'")
        assert heading == f"### {name} | {chat}"
        assert "\n".join(message) == links.MESSAGE.format(chat=chat, link=row["link"])
        assert block.count("?k=") == 1
    assert any(block.startswith(f"### {BO} | ") for block in blocks)
    assert stat.S_IMODE(_messages(path).stat().st_mode) == 0o600


def test_a_second_run_changes_no_byte(served: Warehouse, path: Path) -> None:
    before = _messages(path).read_bytes()
    links.invite(served.url, BASE, path)
    assert _messages(path).read_bytes() == before


@pytest.mark.parametrize("base", [BASE, NEW_BASE])
def test_a_mark_and_an_edit_survive_a_rerun(served: Warehouse, path: Path, base: str) -> None:
    messages = _messages(path)
    text = messages.read_text(encoding="utf-8")
    text = text.replace(f"### {CY} |", f"### SENT {CY} |")
    text = text.replace("tap it here.", "tap it here, please.\nSENT", 1)
    messages.write_text(text, encoding="utf-8")

    links.invite(served.url, base, path)

    assert messages.read_text(encoding="utf-8") == text.replace(BASE, base)


def test_the_message_is_true_about_the_stats_and_about_deletion() -> None:
    message = links.MESSAGE.format(chat="a chat", link=f"{BASE}/?k={'a' * 43}")

    assert (
        "The link at the bottom of the page shows the chat's stats, "
        "counting only people who said yes."
    ) in message
    assert (
        "Want out? Tell me: your page stops working, and your messages and what was worked out "
        "from them get deleted from the app's database."
    ) in message
    assert "whole chat" not in message
    assert message.count("https://") == 1


def test_old_blocks_stay_until_the_messages_file_is_moved(served: Warehouse, path: Path) -> None:
    messages = _messages(path)
    new = messages.read_text(encoding="utf-8")
    old = new.replace(
        "chat's stats, counting only people who said yes.", "whole chat's stats."
    ).replace(
        "your page stops working, and your messages and what was worked out from them get "
        "deleted from the app's database.",
        "your page stops working and what was worked out from your messages gets deleted.",
    )
    old = old.replace(f"### {CY} |", f"### SENT {CY} |")
    assert old.count("whole chat") == old.count("gets deleted.") == 6
    messages.write_text(old, encoding="utf-8")
    tokens = _tokens(path)

    links.invite(served.url, BASE, path)

    assert messages.read_text(encoding="utf-8") == old

    messages.unlink()
    links.invite(served.url, BASE, path)

    assert messages.read_text(encoding="utf-8") == new
    assert _tokens(path) == tokens


def test_a_reissued_link_gets_a_fresh_block(served: Warehouse, path: Path) -> None:
    messages = _messages(path)
    cy = member_key("222", CY)
    old = _tokens(path)[cy]
    messages.write_text(messages.read_text(encoding="utf-8").replace(old, f"{old}\nSENT"))
    links.revoke(served.url, cy)

    links.invite(served.url, BASE, path)

    assert old not in messages.read_text(encoding="utf-8")
    assert "SENT" not in _block(path, _tokens(path)[cy]).replace(SENTINEL, "")
    assert len(_blocks(path)) == 6


def test_a_member_who_said_no_has_no_block(served: Warehouse, path: Path) -> None:
    token = _tokens(path)[member_key(T1, ANA)]
    served.consent(T1, ANA, "no")

    links.invite(served.url, BASE, path)

    assert len(_blocks(path)) == 5
    assert token not in _messages(path).read_text(encoding="utf-8")


def test_a_deleted_invite_file_keeps_the_blocks_of_working_links(
    served: Warehouse, path: Path
) -> None:
    tokens = _tokens(path)
    cy = member_key("222", CY)
    links.revoke(served.url, cy)
    path.unlink()

    result = links.invite(served.url, NEW_BASE, path)

    assert (result.issued, result.without_token, result.in_file) == (1, 5, 1)
    blocks = _blocks(path)
    assert len(blocks) == 6
    assert _tokens(path)[cy] in blocks[0]  # the others follow the invite file's rows
    for key, token in tokens.items():
        if key != cy:
            assert f"{NEW_BASE}/?k={token}" in _block(path, token)
    before = _messages(path).read_bytes()
    links.invite(served.url, NEW_BASE, path)
    assert _messages(path).read_bytes() == before


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"shopping list\n",
        b"\xff\xfe not text",
        # a link outside any block, and two in one block (a deleted heading)
        f"{links.MESSAGES_FIRST_LINE}\n{BASE}/?k={'a' * 43}\n".encode(),
        f"{links.MESSAGES_FIRST_LINE}\n### a | b\n{BASE}/?k={'a' * 43}\n"
        f"{BASE}/?k={'b' * 43}\n".encode(),
    ],
)
def test_a_messages_file_it_cannot_use_is_left_alone(
    served: Warehouse, tmp_path: Path, content: bytes
) -> None:
    path = tmp_path / "invite.csv"
    _messages(path).write_bytes(content)

    with pytest.raises(links.InviteFileError):
        links.invite(served.url, BASE, path)

    assert _messages(path).read_bytes() == content
    assert not path.exists()
    assert _count(served) == 0


def test_a_bom_and_crlf_are_accepted(served: Warehouse, path: Path) -> None:
    messages = _messages(path)
    before = messages.read_bytes()
    messages.write_bytes(b"\xef\xbb\xbf" + before.replace(b"\n", b"\r\n"))

    links.invite(served.url, BASE, path)

    assert messages.read_bytes() == before


@pytest.mark.parametrize("brk", ["\r\n", "\n", "\u2028", "\u2029"])
def test_a_chat_title_cannot_start_a_block(served: Warehouse, tmp_path: Path, brk: str) -> None:
    served.execute("UPDATE analytics.fct_messages SET thread_title = %s", f"a{brk}### x | y")
    path = tmp_path / "invite.csv"

    links.invite(served.url, BASE, path)

    lines = _messages(path).read_text(encoding="utf-8").splitlines()
    assert sum(line.startswith("### ") for line in lines) == 6
    assert links.invite(served.url, BASE, path).without_token == 0


def test_a_chat_without_a_title(served: Warehouse, tmp_path: Path) -> None:
    served.execute("UPDATE analytics.fct_messages SET thread_title = NULL")
    path = tmp_path / "invite.csv"

    links.invite(served.url, BASE, path)

    for block in _blocks(path):
        assert f"| {links.UNTITLED_CHAT}\nHere's your GC Wrapped for our group chat:\n" in block


def test_the_command_prints_no_name_chat_token_or_path(
    served: Warehouse,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    path = tmp_path / "SENTINELPATH.csv"
    monkeypatch.setenv("GCW_INVITE_FILE", str(path))
    monkeypatch.setenv("GCW_PUBLIC_URL", BASE)
    monkeypatch.setattr("gcwrapped.docker.start_database", lambda: None)
    get_database_settings.cache_clear()

    assert commands.run_invite_links() == 0

    messages = tmp_path / "SENTINELPATH-messages.txt"
    assert stat.S_IMODE(messages.stat().st_mode) == 0o600
    printed = capsys.readouterr()
    output = printed.out + printed.err + caplog.text
    assert SENTINEL not in output and str(tmp_path) not in output
    assert not [title for title in TITLES.values() if title in output]
    assert not [token for token in _tokens(path).values() if token in output]


def test_a_failed_invite_file_write_commits_no_link(
    served: Warehouse, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "invite.csv"
    replace = os.replace

    def fail_on_the_invite_file(source: str, target: Path) -> None:
        if target == path:
            _fail()
        replace(source, target)

    def _fail() -> NoReturn:
        raise OSError

    monkeypatch.setattr(os, "replace", fail_on_the_invite_file)
    with pytest.raises(OSError):
        links.invite(served.url, BASE, path)

    assert _count(served) == 0
    assert list(tmp_path.iterdir()) == [_messages(path)]
