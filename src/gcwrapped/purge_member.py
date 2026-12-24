"""`make purge-member MEMBER=<id> [CONFIRM=1]`: delete one person's data when they ask out.

In one transaction: their raw.messages rows, their reactions on other people's messages, the tags
of their messages, every vector a message of theirs shaped, their invite link (revoked) and usage
rows. raw.sender_consent says "no" for them, and raw.purged_members keeps their member key, so the
load step leaves them out of every later ingest (gcwrapped.load). Without --confirm the same
statements run and are rolled back, so the dry-run counts cannot drift from a real run.

A member is one display name in one thread (member_key). A person in two chats has two ids.

The consent ledger is the owner's file and is never edited here; `consent_load` refuses one that
would bring a purged member's consent back. Not reached: dbt's built tables until the next build,
private label and eval files until consent-prune, and other people's text that names the person.

Privacy: every line printed is fixed text, a number, the database name or the member key, checked
with fullmatch first. Never a name, thread title or message text.
"""

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass

import psycopg

from gcwrapped import ledger
from gcwrapped.config import LedgerSettings
from gcwrapped.db import database_name, database_url
from gcwrapped.docker import start_database
from gcwrapped.load import member_key_sql
from gcwrapped.metrics import ALLOWED_DATABASES, UnexpectedDatabaseError
from gcwrapped.migrate import migrate

COMMAND = "purge-member"
SYNTHETIC_DATABASE = "gcw_dev"
MEMBER_KEY = re.compile(r"[0-9a-f]{32}")

STEP_DATABASE = "database"
STEP_PURGE = "purge"
STEP_RENDER = "render"

BAD_MEMBER = "MEMBER must be a member id from the invite file"
NOT_FOUND = "member not found"
SYNTHETIC_DEV_ONLY = "SYNTHETIC=1 runs on gcw_dev only"

LEDGER_LINE = (
    "ledger: change this person's answer to no, or the next consent-load brings the consent back"
)
LEDGER_AFTER_BUILD_LINE = (
    "ledger: after the next dbt build, delete that row, or consent-load rejects it"
)
REBUILD_LINE = "next: rebuild the dbt tables (make e2e), then make consent-prune APPLY=1"

_DB = "|".join(sorted(ALLOWED_DATABASES))
SHAPES = (
    rf"target database: ({_DB})",
    r"member key: [0-9a-f]{32}",
    r"raw messages to delete: \d+",
    r"tags to delete: \d+",
    r"embeddings to delete: \d+",
    r"reactions to scrub: \d+",
    r"mode: (dry run|confirmed)",
    re.escape(LEDGER_LINE),
    re.escape(LEDGER_AFTER_BUILD_LINE),
    re.escape(REBUILD_LINE),
    r"purge-member: ok",
)
REFUSED_SHAPE = (
    rf"{COMMAND}: refused: "
    rf"({'|'.join(map(re.escape, (BAD_MEMBER, NOT_FOUND, SYNTHETIC_DEV_ONLY)))})"
)
FAILED_AT_SHAPE = rf"{COMMAND}: failed at (database|purge|render) \([A-Za-z_][A-Za-z0-9_]*\)"
LEDGER_REFUSAL = "consent-load: failed at ledger (PurgedMember)"

# The person behind a key, from the ledger, their messages or (someone who only reacted) a reaction.
_FIND = f"""
SELECT thread_id, name FROM (
    SELECT thread_id, sender_name AS name FROM raw.sender_consent
    UNION
    SELECT thread_id, sender_name FROM raw.messages
    UNION
    SELECT m.thread_id, r.reaction ->> 'actor'
    FROM raw.messages AS m CROSS JOIN LATERAL jsonb_array_elements(m.reactions) AS r(reaction)
) AS people
WHERE {member_key_sql("thread_id", "name")} = %s
"""
_THEIRS = (
    "SELECT message_key FROM raw.messages WHERE thread_id = %(thread)s AND sender_name = %(name)s"
)
_DELETE_TAGS = f"DELETE FROM enrich.message_tags WHERE message_key IN ({_THEIRS})"
_DELETE_EMBEDDINGS = f"""
DELETE FROM enrich.message_embeddings
WHERE message_key IN ({_THEIRS}) OR window_message_keys && ARRAY({_THEIRS})
"""
_DELETE_MESSAGES = (
    "DELETE FROM raw.messages WHERE thread_id = %(thread)s AND sender_name = %(name)s"
)
# Run after the delete above, so only other people's messages are left in the thread.
_COUNT_REACTIONS = """
SELECT count(*)
FROM raw.messages AS m CROSS JOIN LATERAL jsonb_array_elements(m.reactions) AS r(reaction)
WHERE m.thread_id = %(thread)s AND r.reaction ->> 'actor' = %(name)s
"""
_SCRUB_REACTIONS = """
UPDATE raw.messages AS m
SET reactions = coalesce(
    (SELECT jsonb_agg(r.reaction ORDER BY r.n)
     FROM jsonb_array_elements(m.reactions) WITH ORDINALITY AS r(reaction, n)
     WHERE r.reaction ->> 'actor' IS DISTINCT FROM %(name)s),
    '[]'::jsonb)
WHERE m.thread_id = %(thread)s
  AND m.reactions @> jsonb_build_array(jsonb_build_object('actor', %(name)s::text))
"""


class PurgeMemberError(Exception):
    """Base of purge-member failures. Only the class name is ever printed."""


class MemberNotFoundError(PurgeMemberError):
    """No ledger row, message or reaction has this member key."""


class ShapeError(PurgeMemberError):
    """A rendered line did not match its allowed shape."""


class _LedgerRefused(BaseException):
    """Carries the refusal out of ledger.run_load, which reports every Exception as its own."""


@dataclass(frozen=True)
class PurgeMemberResult:
    member_key: str
    messages: int
    tags: int
    embeddings: int
    reactions: int
    confirmed: bool


def member_key(thread_id: str, sender_name: str) -> str:
    """load.member_key_sql, for a name that is in a file rather than the database."""
    return hashlib.md5(f"{thread_id}-{sender_name}".encode(), usedforsecurity=False).hexdigest()


def purge_member(url: str, key: str, *, confirm: bool) -> PurgeMemberResult:
    """Delete everything of the member `key`, or (no `confirm`) count what would go."""
    migrate(url)  # an unmigrated database lacks raw.purged_members, serve and enrich
    with psycopg.connect(url) as conn:
        # Waits for a tag or embed batch being stored, and for a load, then sees their rows.
        conn.execute(
            "LOCK TABLE enrich.message_tags, enrich.message_embeddings, raw.messages "
            "IN SHARE ROW EXCLUSIVE MODE"
        )
        found = conn.execute(_FIND, (key,)).fetchone()
        if found is None:
            raise MemberNotFoundError
        who = {"thread": found[0], "name": found[1]}
        tags = conn.execute(_DELETE_TAGS, who).rowcount
        embeddings = conn.execute(_DELETE_EMBEDDINGS, who).rowcount
        messages = conn.execute(_DELETE_MESSAGES, who).rowcount
        counted = conn.execute(_COUNT_REACTIONS, who).fetchone()
        assert counted is not None
        conn.execute(_SCRUB_REACTIONS, who)
        conn.execute(
            "INSERT INTO raw.sender_consent (thread_id, sender_name, consent) "
            "VALUES (%(thread)s, %(name)s, 'no') "
            "ON CONFLICT (thread_id, sender_name) DO UPDATE SET consent = 'no', loaded_at = now()",
            who,
        )
        conn.execute(
            "INSERT INTO raw.purged_members (member_key) VALUES (%s) ON CONFLICT DO NOTHING", (key,)
        )
        conn.execute(
            "UPDATE serve.links SET revoked_at = now() "
            "WHERE member_key = %s AND revoked_at IS NULL",
            (key,),
        )
        conn.execute(
            "DELETE FROM serve.usage WHERE link_id IN "
            "(SELECT link_id FROM serve.links WHERE member_key = %s)",
            (key,),
        )
        if not confirm:
            conn.rollback()
    return PurgeMemberResult(key, messages, tags, embeddings, int(counted[0]), confirm)


def render(database: str, result: PurgeMemberResult) -> list[str]:
    lines = [
        f"target database: {database}",
        f"member key: {result.member_key}",
        f"raw messages to delete: {result.messages}",
        f"tags to delete: {result.tags}",
        f"embeddings to delete: {result.embeddings}",
        f"reactions to scrub: {result.reactions}",
        f"mode: {'confirmed' if result.confirmed else 'dry run'}",
        LEDGER_LINE,
        LEDGER_AFTER_BUILD_LINE,
        REBUILD_LINE,
        "purge-member: ok",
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


def _refuse(reason: str) -> int:
    print(f"{COMMAND}: refused: {reason}")
    return 1


def run(
    member: str,
    *,
    confirm: bool = False,
    synthetic: bool = False,
    start_db: Callable[[], None] = start_database,
) -> int:
    """`make purge-member`: guards, then purge, then fixed lines."""
    if MEMBER_KEY.fullmatch(member) is None:
        return _refuse(BAD_MEMBER)  # before anything starts; the value is never echoed
    step = STEP_DATABASE
    try:
        url = database_url()
        database = database_name(url)
        if synthetic and database != SYNTHETIC_DATABASE:
            return _refuse(SYNTHETIC_DEV_ONLY)
        if database not in ALLOWED_DATABASES:
            raise UnexpectedDatabaseError
        start_db()
        step = STEP_PURGE
        result = purge_member(url, member, confirm=confirm)
        step = STEP_RENDER
        lines = render(database, result)
    except MemberNotFoundError:
        return _refuse(NOT_FOUND)
    except Exception as exc:  # type name only: driver and OS messages can echo values
        print(failure_line(step, exc))
        return 1
    print(*lines, sep="\n")
    return 0


# --- consent-load --------------------------------------------------------------------------------


def ledger_restores_a_purged_member() -> bool:
    """True if the ledger file says anything but "no" for a member in raw.purged_members."""
    url = database_url()
    with psycopg.connect(url) as conn:
        if conn.execute("SELECT to_regclass('raw.purged_members')").fetchone() == (None,):
            return False  # nothing was ever purged here
        purged = {k for (k,) in conn.execute("SELECT member_key FROM raw.purged_members")}
    if not purged:
        return False
    path = ledger.resolve_ledger_path(LedgerSettings().gcw_consent_ledger, database_name(url))
    return any(
        row.consent != "no" and member_key(row.thread_id, row.sender_name) in purged
        for row in ledger.check_ledger(path).rows
    )


def consent_load(start_db: Callable[[], None] = start_database) -> int:
    """`make consent-load`, refused while the ledger would undo a purge.

    The check runs right after the database is up, before anything is written. An error in it is
    reported by run_load as its own, so it fails closed.
    """

    def start_then_check() -> None:
        start_db()
        if ledger_restores_a_purged_member():
            raise _LedgerRefused

    try:
        return ledger.run_load(start_then_check)
    except _LedgerRefused:
        print(LEDGER_REFUSAL)
        return 1
