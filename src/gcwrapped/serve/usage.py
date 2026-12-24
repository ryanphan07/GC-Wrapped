"""`make usage-summary` (the D155 counts and no other, with the window's dates and state) and
`make reset-window` (D158).

- The window is 14 days from the first successful go-live, or the first one after a reset-window;
  days 1-7 are its first seven 24-hour periods, days 8-14 the other seven. Nothing outside it is
  counted, except that "links issued" counts every link made before it ended.
- People are told apart by display name, the one identity shared across threads (D64): someone with
  links in two threads is one active member, and two people with one name count once, so the count
  of members can fall short but a person under one name is never counted twice.
- The owner (GCW_OWNER_MEMBER) is excluded under every link their display name has.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import psycopg

WEEK = timedelta(days=7)
WINDOW = 2 * WEEK


class NoWindow(Exception):
    """No successful go-live has started the window."""


class UnknownOwner(Exception):
    """GCW_OWNER_MEMBER matches no member. Counting on would count the owner as a user."""


@dataclass(frozen=True)
class Link:
    link_id: int
    person: str
    created_at: datetime


@dataclass(frozen=True)
class Event:
    link_id: int | None  # None: a refused request
    page: str | None
    at: datetime


@dataclass(frozen=True)
class Summary:
    links_issued: int
    active_total: int
    active_first_week: int
    active_second_week: int
    activity_loads: int
    wrapped_loads: int
    refused: int


def summarize(
    start: datetime, owner: str, links: Iterable[Link], events: Iterable[Event]
) -> Summary:
    end = start + WINDOW
    others = {x.link_id: x for x in links if x.person != owner}
    window = [e for e in events if start <= e.at < end]
    loads = [(others[e.link_id].person, e) for e in window if e.link_id in others]
    first = {person for person, e in loads if e.at < start + WEEK}
    second = {person for person, e in loads if e.at >= start + WEEK}
    return Summary(
        links_issued=sum(x.created_at < end for x in others.values()),
        active_total=len(first | second),
        active_first_week=len(first),
        active_second_week=len(second),
        activity_loads=sum(e.page == "activity" for _, e in loads),
        wrapped_loads=sum(e.page == "wrapped" for _, e in loads),
        refused=sum(e.link_id is None for e in window),
    )


def _links(conn: psycopg.Connection, owner_member: str) -> tuple[str, list[Link]]:
    """(the owner's display name, every link with its person's), or UnknownOwner."""
    names: dict[str, str] = dict(
        conn.execute("SELECT DISTINCT member_key, sender_name FROM analytics.fct_messages")
    )
    if owner_member not in names:
        raise UnknownOwner
    return names[owner_member], [
        # A member who left the warehouse keeps their key as their name.
        Link(link_id, names.get(str(member)) or str(member), created)
        for link_id, member, created in conn.execute(
            "SELECT link_id, member_key, created_at FROM serve.links"
        )
    ]


@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime
    over: bool  # by the database's clock, which also sets the time of every usage row


def _window(conn: psycopg.Connection) -> Window | None:
    """The stored window, or None when no go-live has started one."""
    row = conn.execute("SELECT started_at FROM serve.go_live").fetchone()
    if row is None:
        return None
    start: datetime = row[0]
    end = start.astimezone(UTC) + WINDOW  # in UTC, so a clock change cannot move it
    over = conn.execute("SELECT now() >= %s", (end,)).fetchone()
    assert over is not None
    return Window(start, end, over[0])


def window(url: str) -> Window | None:
    with psycopg.connect(url) as conn:
        return _window(conn)


@dataclass(frozen=True)
class Read:
    summary: Summary
    start: datetime
    end: datetime
    over: bool  # by the database's clock, which also sets the time of every usage row


def read(url: str, owner_member: str) -> Read:
    with psycopg.connect(url) as conn:
        owner, links = _links(conn, owner_member)
        stored = _window(conn)
        if stored is None:
            raise NoWindow
        events = [Event(*row) for row in conn.execute("SELECT link_id, page, at FROM serve.usage")]
    counted = summarize(stored.start, owner, links, events)
    return Read(counted, stored.start, stored.end, stored.over)


@dataclass(frozen=True)
class Reset:
    member_rows: int  # page loads through any link but the owner's; above 0, nothing was changed
    reset: bool  # a stored start was deleted


def reset_window(url: str, owner_member: str) -> Reset:
    """Forget the window's start (D158) so the next go-live sets a new one, unless a member has
    ever loaded a page. Refused requests and the owner's loads do not count."""
    with psycopg.connect(url) as conn:
        # No usage row can arrive between the count and the delete.
        conn.execute("LOCK TABLE serve.usage IN SHARE MODE")
        owner, links = _links(conn, owner_member)
        members = {x.link_id for x in links if x.person != owner}
        loads = conn.execute("SELECT link_id FROM serve.usage WHERE outcome = 'ok'")
        member_rows = sum(link_id in members for (link_id,) in loads)
        if member_rows:
            return Reset(member_rows, False)
        return Reset(0, conn.execute("DELETE FROM serve.go_live").rowcount > 0)
