"""Serve mode counts only senders whose consent is yes (amends D156): a sender who said local is in
no serving view, no total and no share, so nothing a page shows can be traced to them. The planted
thread T1 has exactly one such sender, the case where an "Others" card would have named them by
elimination.
"""

import pytest

from gcwrapped.serve import role
from serve_support import ANA, BO, LEE, OWNER, T1, Warehouse, member_key, served

__all__ = ["served"]  # a fixture, used by name

pytestmark = pytest.mark.integration

YES_IN_T1 = 10  # OWNER 2, ANA 5, BO 3; LEE (local) has 4 more


def test_no_counted_message_belongs_to_a_sender_without_a_full_yes(served: Warehouse) -> None:
    assert served.execute(
        "SELECT count(*) FROM serve.serve_counted_messages AS c "
        "JOIN analytics.fct_message_eligibility AS e USING (message_key) WHERE NOT e.external_ok"
    ) == [(0,)]
    assert served.execute(
        "SELECT count(*) FROM serve.serve_counted_messages WHERE member_key = %s",
        member_key(T1, LEE),
    ) == [(0,)]


def test_a_local_sender_is_in_no_total_and_no_member_count(served: Warehouse) -> None:
    assert served.execute(
        "SELECT messages, members FROM serve.serve_thread WHERE thread_id = %s", T1
    ) == [(YES_IN_T1, 3)]
    for view in ("serve_daily", "serve_hours"):
        total = f"SELECT sum(messages) FROM serve.{view} WHERE thread_id = %s"
        assert served.execute(total, T1) == [(YES_IN_T1,)], view
    # LEE's messages are the only ones planted in the 12 o'clock hour
    assert served.execute(
        "SELECT count(*) FROM serve.serve_hours WHERE thread_id = %s AND hour_of_day = 12", T1
    ) == [(0,)]


def test_one_local_sender_leaves_no_others_row_to_identify_them(served: Warehouse) -> None:
    rows = served.execute(
        "SELECT member_name, is_others, messages FROM serve.serve_leaderboard "
        "WHERE thread_id = %s ORDER BY messages DESC",
        T1,
    )
    assert rows == [(ANA, False, 5), (BO, False, 3), (OWNER, False, 2)]
    everything = "".join(str(served.execute(f"SELECT * FROM serve.{view}")) for view in role.VIEWS)
    assert LEE not in everything and "Others" not in everything


def test_the_cards_share_does_not_count_a_local_sender(served: Warehouse) -> None:
    """A share over the local mart's total would give away how much the local sender wrote."""
    query = "SELECT thread_share FROM {} WHERE member_key = %s"
    ana = member_key(T1, ANA)
    assert served.execute(query.format("serve.serve_wrapped"), ana) == [(5 / YES_IN_T1,)]
    # the local mart, for this machine only, still counts them (D88)
    assert served.execute(query.format("analytics.mart_member_wrapped"), ana) == [(5 / 14,)]


def test_a_sender_who_drops_to_local_leaves_every_count_at_once(served: Warehouse) -> None:
    served.consent(T1, BO, "local")
    assert served.execute(
        "SELECT messages, members FROM serve.serve_thread WHERE thread_id = %s", T1
    ) == [(YES_IN_T1 - 3, 2)]
    assert served.execute(
        "SELECT sum(thread_share) FROM serve.serve_wrapped WHERE thread_id = %s", T1
    ) == [(1.0,)]
