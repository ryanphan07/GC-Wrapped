"""Streamlit entry point of serve mode (D154): Wrapped and Activity for the link's own member.

A separate app, not a flag on app.py: the Ask page and every model client are simply not here.
Compose runs it as the `serve` service on its own port, the only one a tunnel may point at.
"""

import streamlit as st

from gcwrapped.serve import session

st.set_page_config(page_title="GC Wrapped", layout="wide")
session.gate()  # stops here unless the session's link works
st.navigation(
    [
        st.Page("serve_views/wrapped.py", title="Wrapped", default=True),
        st.Page("serve_views/activity.py", title="Activity", url_path="activity"),
    ]
).run()
