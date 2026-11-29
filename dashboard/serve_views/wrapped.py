"""Serve mode's Wrapped page (D154): the card of the link's own member, no picker.

Member names are chat data and are never rendered as Markdown.
"""

import streamlit as st

from gcwrapped.dashboard.wrapped import CARD_NOTE, card_lines
from gcwrapped.labeling.terminal import safe_text
from gcwrapped.serve import session

served = session.load("serve_wrapped")
st.title("Wrapped")
for profile in served.rows["serve_wrapped"]:
    with st.container(border=True):
        st.text(safe_text(str(profile["member_name"])))
        st.text("\n".join(card_lines(profile)))
st.caption(CARD_NOTE)
st.caption(session.OPT_OUT)
session.loaded("wrapped", served.link_id)
