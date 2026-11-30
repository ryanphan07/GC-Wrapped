"""Serve mode's Activity page (D154): the link's own thread, counts and timings only.

No thread picker. Names appear for members whose consent is yes; the view groups the rest.
"""

import pandas as pd
import streamlit as st

from gcwrapped.dashboard.wrapped import duration_text
from gcwrapped.labeling.terminal import safe_text
from gcwrapped.serve import session


def _duration(seconds: float | None) -> str:
    return "-" if seconds is None or pd.isna(seconds) else duration_text(float(seconds))


served = session.load("serve_thread", "serve_daily", "serve_hours", "serve_leaderboard")
st.title("Activity")
st.caption(
    "Only members who opted in are counted. A member is named only if they agreed to that; the "
    "rest are grouped as Others. No message text is shown."
)
# A working link has a counted message in its thread, so there is exactly one row.
(thread,) = served.rows["serve_thread"]

c1, c2, c3, c4 = st.columns(4)
c1.metric("Messages", f"{thread['messages']:,}")
c2.metric("Members", f"{thread['members']:,}")
c3.metric("Sessions", f"{thread['sessions']:,}")
c4.metric("Median reply time", _duration(thread["median_reply_seconds"]))

st.subheader("Messages per day")
daily = pd.DataFrame(served.rows["serve_daily"]).sort_values("activity_date")
st.line_chart(daily, x="activity_date", y="messages")

st.subheader("Member leaderboard")
st.dataframe(
    pd.DataFrame(
        [
            {
                "member": safe_text(row["member_name"]),
                "messages": row["messages"],
                "words": int(row["words"]),
                "median reply": _duration(row["median_reply_seconds"]),
                "90th percentile reply": _duration(row["p90_reply_seconds"]),
                "top reaction given": row["top_reaction_given"],
                "top reaction received": row["top_reaction_received"],
            }
            for row in sorted(
                served.rows["serve_leaderboard"],
                key=lambda r: (r["is_others"], -r["messages"], r["member_name"]),
            )
        ]
    ),
    hide_index=True,
    width="stretch",
)

st.subheader("Messages by hour of day")
by_hour = {row["hour_of_day"]: row["messages"] for row in served.rows["serve_hours"]}
st.bar_chart(
    pd.DataFrame({"hour_of_day": range(24), "messages": [by_hour.get(h, 0) for h in range(24)]}),
    x="hour_of_day",
    y="messages",
)
st.caption(session.OPT_OUT)
session.loaded("activity", served.link_id)
