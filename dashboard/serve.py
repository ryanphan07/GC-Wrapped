"""Streamlit entry point of serve mode (D154): Wrapped and Activity for the link's own member.

A separate app, not a flag on app.py: the Ask page and every model client are simply not here.
Compose runs it as the `serve` service on its own port, the only one a tunnel may point at.
"""

import streamlit as st

from gcwrapped.serve import session

st.set_page_config(page_title="GC Wrapped", layout="wide")
session.gate()  # stops here unless the session's link works
wrapped = st.Page("serve_views/wrapped.py", title="Wrapped", default=True)
activity = st.Page("serve_views/activity.py", title="Activity", url_path="activity")
current = st.navigation([wrapped, activity], position="hidden")
current.run()  # a page that refuses or fails calls st.stop(), so it gets no link
# The page list is hidden: a switch from it drops the query string, and a refresh of an address
# without `?k=` is refused. So this row is the only way between the pages, bordered and full width
# to look tappable. A label renders Markdown, so it is fixed text: never a chat or member name.
# `keep` names the query string, which a page switch otherwise drops.
keep = None
if session.PARAM in st.query_params:
    keep = {session.PARAM: st.query_params[session.PARAM]}
with st.bottom, st.container(border=True):
    if current == wrapped:
        st.page_link(
            activity,
            label="See the chat's activity",
            icon=":material/arrow_forward:",
            icon_position="right",
            width="stretch",
            query_params=keep,
        )
    else:
        st.page_link(
            wrapped,
            label="Back to your Wrapped",
            icon=":material/arrow_back:",
            width="stretch",
            query_params=keep,
        )
