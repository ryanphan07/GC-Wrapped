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


def _value_label(when: str, messages: int) -> str:
    return f"{when}: {messages:,} message{'' if messages == 1 else 's'}"


def _chart(data: pd.DataFrame, mark: str, x: str, x_type: str, x_title: str) -> None:
    # Not the built-in bar and line charts: they pan on drag, so a scrolling thumb moves the axes.
    count = {"field": "messages", "type": "quantitative", "title": "messages"}
    x_axis: dict[str, Any] = {"grid": False}
    if x_type == "quantitative":
        x_axis["tickMinStep"] = 1
    encoding = {
        "x": {"field": x, "type": x_type, "title": x_title, "axis": x_axis},
        "y": {**count, "axis": {"tickMinStep": 1}},
    }
    # The hover tooltip does not open on a tap, so a click also picks the nearest x (a finger often
    # lands between two bars) and writes its value above the chart. It stays in the browser.
    picked = {"type": "point", "encodings": ["x"], "nearest": True, "on": "click", "toggle": False}
    spec: dict[str, Any] = {
        "layer": [
            {"mark": {"type": mark, "tooltip": True}, "encoding": encoding},
            {
                "mark": {"type": "point", "opacity": 0, "tooltip": True},
                "params": [{"name": "picked", "select": picked}],
                "encoding": encoding,
            },
            {
                "transform": [{"filter": {"param": "picked", "empty": False}}],
                "mark": {
                    "type": "text",
                    "align": "right",
                    "baseline": "bottom",
                    "dy": -6,
                    "fontSize": 14,
                    "color": "#808495",  # the default black is unreadable in dark mode
                },
                "encoding": {
                    "x": {"value": "width"},
                    "y": {"value": 0},
                    "text": {"field": "value_label", "type": "nominal"},
                },
            },
        ],
        # without room at the top the value is clipped away
        "padding": {"top": 28, "left": 5, "right": 5, "bottom": 5},
    }
    st.vega_lite_chart(data, spec, width="stretch", height=300)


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
    monthly["value_label"] = [
        _value_label(f"{day:%b %Y}", n)
        for day, n in zip(monthly["activity_date"], monthly["messages"], strict=True)
    ]
    _chart(monthly, "bar", "activity_date", "temporal", "month")
else:
    st.subheader("Messages per day")
    # resample keeps a day without messages as a zero.
    daily = daily.resample("D", on="activity_date")["messages"].sum().reset_index()
    # worded here, not in the browser, so that no time zone can move a date by a day
    daily["value_label"] = [
        _value_label(f"{day:%b} {day.day}, {day.year}", n)
        for day, n in zip(daily["activity_date"], daily["messages"], strict=True)
    ]
    _chart(daily, "line", "activity_date", "temporal", "date")

st.subheader("Messages by hour of day")
by_hour = {row["hour_of_day"]: row["messages"] for row in served.rows["serve_hours"]}
hours = pd.DataFrame({"hour_of_day": range(24), "messages": [by_hour.get(h, 0) for h in range(24)]})
hours["value_label"] = [
    _value_label(f"{h:02d}:00", n)
    for h, n in zip(hours["hour_of_day"], hours["messages"], strict=True)
]
_chart(hours, "bar", "hour_of_day", "quantitative", "hour of day")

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
