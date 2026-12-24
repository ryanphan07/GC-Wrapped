"""Serve mode's Activity page (D154): the link's own thread, under its name (D157), counts and
timings only.

No thread picker. Names appear for members whose consent is yes; the view groups the rest.
"""

from typing import Any

import pandas as pd
import streamlit as st

from gcwrapped.dashboard.wrapped import duration_text
from gcwrapped.labeling.terminal import page_text
from gcwrapped.serve import session

# Past this many days a phone cannot tell the daily points apart, so the chart counts by month.
DAILY_DAYS = 90


def _duration(seconds: float | None) -> str:
    return "-" if seconds is None or pd.isna(seconds) else duration_text(float(seconds))


def _member_lines(row: dict[str, Any]) -> str:
    """Everything under a member's name: short lines that wrap, where a table would be cut off."""
    if row["median_reply_seconds"] is None:
        replies = ["Reply time: no replies yet"]
    else:
        replies = [
            f"Median reply time: {_duration(row['median_reply_seconds'])}",
            f"90th percentile reply: {_duration(row['p90_reply_seconds'])}",
        ]
    return "\n".join(
        [
            f"{row['messages']:,} messages, {int(row['words']):,} words",
            *replies,
            f"Top reaction given: {row['top_reaction_given'] or 'none'}",
            f"Top reaction received: {row['top_reaction_received'] or 'none'}",
        ]
    )


served = session.load("serve_thread", "serve_daily", "serve_hours", "serve_leaderboard")
st.title("Activity")
session.chat_name(served)
(thread,) = served.rows["serve_thread"]

c1, c2, c3, c4 = st.columns(4)
c1.metric("Messages", f"{thread['messages']:,}")
c2.metric("Members", f"{thread['members']:,}")
c3.metric("Sessions", f"{thread['sessions']:,}")
c4.metric("Median reply time", _duration(thread["median_reply_seconds"]))

daily = pd.DataFrame(served.rows["serve_daily"]).sort_values("activity_date")
daily["activity_date"] = pd.to_datetime(daily["activity_date"])
if (daily["activity_date"].max() - daily["activity_date"].min()).days > DAILY_DAYS:
    st.subheader("Messages per month")
    # resample keeps a month without messages as a zero.
    monthly = daily.resample("MS", on="activity_date")["messages"].sum().reset_index()
    st.bar_chart(monthly, x="activity_date", y="messages", x_label="month")
else:
    st.subheader("Messages per day")
    # resample keeps a day without messages as a zero.
    daily = daily.resample("D", on="activity_date")["messages"].sum().reset_index()
    st.line_chart(daily, x="activity_date", y="messages", x_label="date")

st.subheader("Messages by hour of day")
by_hour = {row["hour_of_day"]: row["messages"] for row in served.rows["serve_hours"]}
st.bar_chart(
    pd.DataFrame({"hour_of_day": range(24), "messages": [by_hour.get(h, 0) for h in range(24)]}),
    x="hour_of_day",
    y="messages",
    x_label="hour of day",
)

# Last, because it grows with the chat: one card per member, most messages first, Others at the end.
st.subheader("Member leaderboard")
for row in sorted(
    served.rows["serve_leaderboard"],
    key=lambda r: (r["is_others"], -r["messages"], r["member_name"]),
):
    with st.container(border=True):
        st.text(page_text(row["member_name"]))
        st.text(_member_lines(row))
session.loaded("activity", served.link_id)
