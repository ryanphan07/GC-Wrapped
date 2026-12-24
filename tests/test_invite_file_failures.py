"""The invite file is the only copy of a token (D154): when it cannot be read or replaced, no link
is issued and nothing already in it is lost."""

import os
from pathlib import Path
from typing import NoReturn

import pytest

from gcwrapped.serve import links
from serve_support import T2, Warehouse, served

__all__ = ["served"]  # a fixture: imported so pytest finds it

pytestmark = pytest.mark.integration

BASE = "https://sentinelhost.tail1234.ts.net"


def _links(warehouse: Warehouse) -> list[tuple[object, ...]]:
    return warehouse.execute("SELECT member_key, token_sha256 FROM serve.links ORDER BY 1")


def test_a_failed_replace_commits_no_link_and_keeps_the_old_file(
    served: Warehouse, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "invite.csv"
    links.invite(served.url, BASE, path)
    served.execute(
        "UPDATE serve.links SET revoked_at = now() WHERE member_key IN "
        "(SELECT member_key FROM serve.serve_wrapped WHERE thread_id = %s)",
        T2,
    )
    messages = tmp_path / "invite-messages.txt"
    before, issued = (path.read_bytes(), messages.read_bytes()), _links(served)

    def fail(*_args: object) -> NoReturn:
        raise OSError

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError):
        links.invite(served.url, BASE, path)

    assert _links(served) == issued
    assert (path.read_bytes(), messages.read_bytes()) == before
    assert sorted(tmp_path.iterdir()) == sorted([path, messages])


def test_a_file_that_cannot_be_decoded_is_left_alone(served: Warehouse, tmp_path: Path) -> None:
    path = tmp_path / "invite.csv"
    path.write_bytes(b"\xff\xfe not text")

    with pytest.raises(links.InviteFileError):
        links.invite(served.url, BASE, path)

    assert path.read_bytes() == b"\xff\xfe not text"
    assert _links(served) == []
