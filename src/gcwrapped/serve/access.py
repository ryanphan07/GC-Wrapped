"""The served app's one door to the database (D154).

`read` is where access is enforced: the caller hands over only the hash of the token the session
holds. Which member and which thread that is, is looked up here, on every call, so no caller (and
no query parameter, widget or session value a visitor could influence) can name either.

The connection is gcw_serve (`role`): SELECT on the serving views, INSERT on the usage table.
"""

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

# secrets.token_urlsafe(32): 32 random bytes as 43 URL-safe characters.
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
# Each view the pages may read, and the column of the link's grant that its rows are filtered on.
SCOPES: Mapping[str, str] = {
    "serve_thread": "thread_id",
    "serve_daily": "thread_id",
    "serve_hours": "thread_id",
    "serve_leaderboard": "thread_id",
    "serve_wrapped": "member_key",
}
# For `check`, to connect and for each statement: a database that hangs counts as failed.
CHECK_TIMEOUT_SECONDS = 10
_GRANT_SQL = "SELECT link_id, member_key, thread_id FROM serve.serve_links WHERE token_sha256 = %s"


class Refused(Exception):
    """No active link of an eligible member has this hash. Says no more on purpose."""


@dataclass(frozen=True)
class Served:
    link_id: int
    rows: dict[str, list[dict[str, Any]]]  # view name -> the link's rows of it


def token_hash(token: str) -> str | None:
    """sha256 of a well-formed token, else None. The token itself is stored nowhere."""
    if TOKEN.fullmatch(token) is None:
        return None
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def read(url: str, token_sha256: str, *views: str) -> Served:
    """The rows of `views` that this link may see, or Refused."""
    with psycopg.connect(url, row_factory=dict_row) as conn:
        grant = conn.execute(_GRANT_SQL, (token_sha256,)).fetchone()
        if grant is None:
            raise Refused
        rows = {}
        for view in views:
            scope = SCOPES[view]  # an unlisted view is a KeyError: nothing is read unscoped
            query = sql.SQL("SELECT * FROM serve.{} WHERE {} = %s").format(
                sql.Identifier(view), sql.Identifier(scope)
            )
            rows[view] = conn.execute(query, (grant[scope],)).fetchall()
    return Served(grant["link_id"], rows)


def record(url: str, link_id: int | None = None, page: str | None = None) -> None:
    """One usage row (D155): a page loaded through a link, or with neither, a refused request.
    The time is the database's."""
    outcome = "refused" if link_id is None else "ok"
    with psycopg.connect(url) as conn:
        conn.execute(
            "INSERT INTO serve.usage (link_id, page, outcome) VALUES (%s, %s, %s)",
            (link_id, page, outcome),
        )


def check(url: str) -> None:
    """Raise unless a page load could read every view and record its visit. Reads no row, and the
    usage row it inserts is rolled back."""
    options = f"-c statement_timeout={CHECK_TIMEOUT_SECONDS * 1000}"
    with psycopg.connect(url, connect_timeout=CHECK_TIMEOUT_SECONDS, options=options) as conn:
        for view in ("serve_links", *SCOPES):
            query = sql.SQL("SELECT 1 FROM serve.{} LIMIT 0")
            conn.execute(query.format(sql.Identifier(view)))
        conn.execute("INSERT INTO serve.usage (outcome) VALUES ('refused')")
        conn.rollback()
