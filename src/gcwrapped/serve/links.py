"""Invite links (D154): issue, revoke, count and prune. Run on the host as the pipeline user.

The invite file is the one place a token exists after it is issued: the database keeps its sha256.
It holds member names, so on real data it lives outside the repo, mode 0600, and nothing here ever
prints a line of it.
"""

import csv
import os
import re
import secrets
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from gcwrapped.dashboard.wrapped import member_labels
from gcwrapped.serve.access import token_hash

HEADER = ("member_name", "member_id", "link")
_LINK = re.compile(r".*/\?k=(?P<token>[A-Za-z0-9_-]{43})")


class InviteFileError(Exception):
    """The invite file cannot be used, or is not one this wrote. Only the class name is printed."""


@dataclass(frozen=True)
class Invited:
    eligible: int
    active_before: int
    issued: int
    without_token: int  # eligible members whose active link is in no row of the file
    in_file: int


def _tokens_by_member(path: Path) -> dict[str, str]:
    """member_id -> token of an existing invite file. Refuses any other file, so none is lost."""
    if not path.exists():
        return {}
    try:
        with path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.reader(handle))
    except (OSError, UnicodeError, csv.Error):
        raise InviteFileError from None
    if not rows or tuple(rows[0]) != HEADER:
        raise InviteFileError
    found = {}
    for row in rows[1:]:
        match = _LINK.fullmatch(row[2]) if len(row) == len(HEADER) else None
        if match is None:
            raise InviteFileError
        found[row[1]] = match["token"]
    return found


def _cell(name: str) -> str:
    """A name a spreadsheet will not read as a formula (names are chat data)."""
    return f"'{name}" if name.startswith(("=", "+", "-", "@")) else name


def _write(path: Path, rows: list[tuple[str, str, str]]) -> None:
    """Replace `path` atomically; mkstemp makes the file mode 0600."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".invite-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(HEADER)
            writer.writerows(rows)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def invite(url: str, base_url: str, path: Path) -> Invited:
    """A link for every eligible member without an active one, and the file brought up to date: it
    lists exactly the active links whose tokens are known, under `base_url`.

    The file is written before the transaction commits, so no committed link can be missing from it.
    """
    with psycopg.connect(url, row_factory=dict_row) as conn:
        conn.execute("LOCK TABLE serve.links IN SHARE ROW EXCLUSIVE MODE")  # one issuer at a time
        members = conn.execute(
            "SELECT member_key, thread_id, member_name FROM serve.serve_wrapped "
            "ORDER BY member_name, thread_id"
        ).fetchall()
        active = {
            row["member_key"]: row["token_sha256"]
            for row in conn.execute(
                "SELECT member_key, token_sha256 FROM serve.links WHERE revoked_at IS NULL"
            )
        }
        known = _tokens_by_member(path)
        active_before = issued = without_token = 0
        rows = []
        # member_labels adds the thread ID where two members share a name, as the pages do.
        for member, label in zip(members, member_labels(members), strict=True):
            key = member["member_key"]
            if key in active:
                active_before += 1
                token = known.get(key, "")
                if token_hash(token) != active[key]:
                    without_token += 1
                    continue
            else:
                issued += 1
                token = secrets.token_urlsafe(32)
                conn.execute(
                    "INSERT INTO serve.links (member_key, token_sha256) VALUES (%s, %s)",
                    (key, token_hash(token)),
                )
            rows.append((_cell(label), key, f"{base_url}/?k={token}"))
        _write(path, rows)
    return Invited(len(members), active_before, issued, without_token, len(rows))


def revoke(url: str, member_key: str | None = None) -> int:
    """Revoke the member's active link, or with no member, every active link. Returns how many."""
    query = "UPDATE serve.links SET revoked_at = now() WHERE revoked_at IS NULL"
    with psycopg.connect(url) as conn:
        if member_key is None:
            return conn.execute(query).rowcount
        return conn.execute(query + " AND member_key = %s", (member_key,)).rowcount


def prune(conn: psycopg.Connection) -> tuple[int, int]:
    """(links, usage rows) of members who may no longer be served, deleted in the caller's
    transaction (consent-prune). Usage rows go with their link. With no link there is nothing to
    do, and the serving views, which a warehouse built before D154 lacks, are not read."""
    if conn.execute("SELECT 1 FROM serve.links LIMIT 1").fetchone() is None:
        return 0, 0
    gone = "member_key NOT IN (SELECT member_key FROM serve.serve_wrapped)"
    usage = conn.execute(
        f"SELECT count(*) FROM serve.usage JOIN serve.links USING (link_id) WHERE {gone}"
    ).fetchone()
    assert usage is not None
    links = conn.execute(f"DELETE FROM serve.links WHERE {gone}").rowcount
    return links, usage[0]


def status(url: str) -> tuple[int, datetime | None]:
    """(links that work now, time of the newest usage row)."""
    with psycopg.connect(url) as conn:
        row = conn.execute(
            "SELECT (SELECT count(*) FROM serve.serve_links), (SELECT max(at) FROM serve.usage)"
        ).fetchone()
    assert row is not None
    return row[0], row[1]


def start_window(url: str) -> None:
    """Start the usage window (D155) unless it has started."""
    with psycopg.connect(url) as conn:
        conn.execute("INSERT INTO serve.go_live DEFAULT VALUES ON CONFLICT DO NOTHING")
