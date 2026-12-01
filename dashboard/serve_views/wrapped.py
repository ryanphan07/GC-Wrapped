"""Serve mode's Wrapped page (D154): the card of the link's own member, no picker, under the chat's
name (D157).

Member and chat names are chat data and are never rendered as Markdown.
"""

import streamlit as st

from gcwrapped.dashboard.wrapped import card_lines
from gcwrapped.labeling.terminal import safe_text
from gcwrapped.serve import session

served = session.load("serve_thread", "serve_wrapped")
st.title("Wrapped")
session.chat_name(served)
for profile in served.rows["serve_wrapped"]:
    with st.container(border=True):
        st.text(safe_text(str(profile["member_name"])))
        st.text("\n".join(card_lines(profile)))
session.loaded("wrapped", served.link_id)
