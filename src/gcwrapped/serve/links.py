"""Invite links (D154): issue, revoke, count and prune. Run on the host as the pipeline user.

Two files hold a token after it is issued, and the database keeps only its sha256: the invite file,
and beside it the messages file (`<invite file stem>-messages.txt`), a ready-to-paste message for
each link. Both hold member names, so on real data they live outside the repo, mode 0600, and
nothing here ever prints a line of either.
"""

import csv
import hashlib
import io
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
from gcwrapped.labeling.terminal import safe_text
from gcwrapped.serve.access import token_hash

HEADER = ("member_name", "member_id", "chat", "link")
# Written before D157. Still read, so its links carry over; the next write is in HEADER's form.
OLD_HEADER = ("member_name", "member_id", "link")
_LINK = re.compile(r".*/\?k=(?P<token>[A-Za-z0-9_-]{43})")

# The messages file: these two lines, then one "### name | chat" block per link.
MESSAGES_FIRST_LINE = "GC Wrapped invite messages, written by invite-links."
_MESSAGES_NOTE = "Write SENT in a block once you have sent it, and do not delete the block."
MESSAGE = (
    "Here's your GC Wrapped for {chat}:\n"
    "{link}\n"
    "It's private to you, so please don't forward it. The link at the bottom of the page shows the "
    "chat's stats, counting only people who said yes. Topics and mood are a small AI model's "
    "guesses. If the page ever asks you to open your link again, tap it here. It runs on my "
    "laptop, so if it doesn't load, try again later. Want out? Tell me: your page "
    "stops working, and your messages and what was worked out from them get deleted "
    "from the app's database."
)
UNTITLED_CHAT = "our group chat"
_HEADING = re.compile(r"^(?=### .* \| )", re.MULTILINE)
_ADDRESS = re.compile(r"https?://\S*?/\?k=(?P<token>[A-Za-z0-9_-]{43})")


class InviteFileError(Exception):
    """The invite or messages file cannot be used, or is not one this wrote. Only the class name is
    printed."""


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
    if not rows or tuple(rows[0]) not in (HEADER, OLD_HEADER):
        raise InviteFileError
    found = {}
    for row in rows[1:]:
        # In both forms the member id is the second column and the link the last.
        match = _LINK.fullmatch(row[-1]) if len(row) == len(rows[0]) else None
        if match is None:
            raise InviteFileError
        found[row[1]] = match["token"]
    return found


def _cell(name: str) -> str:
    """A name a spreadsheet will not read as a formula (member and chat names are chat data)."""
    return f"'{name}" if name.startswith(("=", "+", "-", "@")) else name


def _replace(path: Path, text: str) -> None:
    """Replace `path` atomically; mkstemp makes the file mode 0600."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".invite-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _write(path: Path, rows: list[tuple[str, str, str, str]]) -> None:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(HEADER)
    writer.writerows(rows)
    _replace(path, buffer.getvalue())


def _messages_path(path: Path) -> Path:
    return path.with_name(f"{path.stem}-messages.txt")


def _blocks(path: Path) -> dict[str, tuple[str, str]]:
    """token sha256 -> (token, block) of an existing messages file, so the owner's marks and edits
    are carried over. Refuses any other file, and one where a link is outside a block or a block
    holds two (a deleted heading): keeping that block would send a member another's link."""
    if not path.exists():
        return {}
    try:
        # utf-8-sig and universal newlines: a Windows editor may add a BOM and CRLF.
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        raise InviteFileError from None
    if text.split("\n", 1)[0] != MESSAGES_FIRST_LINE:
        raise InviteFileError
    preamble, *blocks = _HEADING.split(text)
    if _ADDRESS.search(preamble):
        raise InviteFileError
    found: dict[str, tuple[str, str]] = {}
    for block in blocks:
        tokens = set(_ADDRESS.findall(block))
        if len(tokens) > 1:
            raise InviteFileError
        for token in tokens:
            digest = hashlib.sha256(token.encode("ascii")).hexdigest()
            found.setdefault(digest, (token, block.rstrip("\n")))
    return found


def _one_line(text: str) -> str:
    """safe_text leaves the Unicode line and paragraph separators, so they go too."""
    return " ".join(safe_text(text).splitlines())


def _messages_text(blocks: list[str]) -> str:
    return "".join(
        [f"{MESSAGES_FIRST_LINE}\n{_MESSAGES_NOTE}\n", *(f"\n{block}\n" for block in blocks)]
    )


def invite(url: str, base_url: str, path: Path) -> Invited:
    """A link for every eligible member without an active one, and both files brought up to date:
    they list the active links whose tokens are known, under `base_url`. A link known only to the
    messages file stays there, after the others.

    Both files are written before the transaction commits, so no committed link can be missing from
    them. The invite file goes last.
    """
    with psycopg.connect(url, row_factory=dict_row) as conn:
        conn.execute("LOCK TABLE serve.links IN SHARE ROW EXCLUSIVE MODE")  # one issuer at a time
        members = conn.execute(
            "SELECT w.member_key, w.thread_id, w.member_name, t.thread_title "
            "FROM serve.serve_wrapped AS w LEFT JOIN serve.serve_thread AS t USING (thread_id) "
            "ORDER BY w.member_name, w.thread_id"
        ).fetchall()
        active = {
            row["member_key"]: row["token_sha256"]
            for row in conn.execute(
                "SELECT member_key, token_sha256 FROM serve.links WHERE revoked_at IS NULL"
            )
        }
        known = _tokens_by_member(path)
        messages_path = _messages_path(path)
        kept = _blocks(messages_path)
        blocks: list[str] = []
        orphans: list[str] = []  # working links that only the messages file still holds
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
                    if active[key] in kept:
                        token, block = kept[active[key]]
                        link = f"{base_url}/?k={token}"
                        orphans.append(_ADDRESS.sub(link, block))
                    continue
            else:
                issued += 1
                token = secrets.token_urlsafe(32)
                conn.execute(
                    "INSERT INTO serve.links (member_key, token_sha256) VALUES (%s, %s)",
                    (key, token_hash(token)),
                )
            # safe_text keeps a title to one line, so both files always read back.
            title = safe_text(member["thread_title"] or "")
            link = f"{base_url}/?k={token}"
            rows.append((_cell(label), key, _cell(title), link))
            digest = hashlib.sha256(token.encode("ascii")).hexdigest()
            if digest in kept:
                blocks.append(_ADDRESS.sub(link, kept[digest][1]))
            else:
                chat = _one_line(title).strip() or UNTITLED_CHAT
                message = MESSAGE.format(chat=chat, link=link)
                blocks.append(f"### {_one_line(label)} | {chat}\n{message}")
        _replace(messages_path, _messages_text(blocks + orphans))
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
