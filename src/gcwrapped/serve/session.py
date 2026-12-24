"""The served app's session gate (D154), the only Streamlit code under src/.

`gate` runs on every script run, before any page: it reads `?k=`, keeps only the token's hash in
session state and stops with the refusal page unless that hash opens a link. `?k=` stays on the
address, so a refresh or another browser opening it starts a working session. Pages get their rows
through `load`, which asks `access.read` again, so a revoked link stops working on the next click.

Nothing is cached across sessions, and the log gets exception type names only.
"""

import logging
from typing import NoReturn

import streamlit as st

from gcwrapped.config import ServeSettings
from gcwrapped.labeling.terminal import page_text
from gcwrapped.serve import access

PARAM = "k"
LINK = "gcw_link"  # the token's sha256
PAGE = "gcw_page"  # the last page counted
COUNTED_REFUSAL = "gcw_refused"

REFUSED = "Open this page again from the link Ryan sent you. If that does not work, message Ryan."
UNAVAILABLE = "This page could not be loaded. Try again later, or message Ryan."

log = logging.getLogger("gcwrapped.serve")


def _url() -> str:
    return ServeSettings().serve_database_url()


def _stop() -> NoReturn:
    st.stop()
    # Never reached. mypy cannot know that where streamlit is not installed (the lint job).
    raise AssertionError


def _unavailable(exc: Exception) -> NoReturn:
    """Type name only: a driver or validation message can quote a hash or a password."""
    log.error("serve data unavailable (%s)", type(exc).__name__)
    st.error(UNAVAILABLE)
    _stop()


def _refuse() -> NoReturn:
    """The one page for a missing, unknown or revoked token. Counted once per session."""
    st.session_state.pop(LINK, None)
    st.session_state.pop(PAGE, None)
    if not st.session_state.get(COUNTED_REFUSAL):
        try:
            access.record(_url())
            st.session_state[COUNTED_REFUSAL] = True
        except Exception as exc:
            log.error("usage not recorded (%s)", type(exc).__name__)
    st.title("GC Wrapped")
    st.text(REFUSED)
    _stop()


def load(*views: str) -> access.Served:
    """The session's link's rows of `views`; stops with the refusal page if it opens nothing."""
    held = st.session_state.get(LINK)
    if not isinstance(held, str):
        _refuse()
    try:
        return access.read(_url(), held, *views)
    except access.Refused:
        _refuse()
    except Exception as exc:
        _unavailable(exc)


def chat_name(served: access.Served) -> None:
    """The name of the link's chat (D157), from its one serve_thread row; nothing if it has none.

    A title is chat data. st.text, because every Streamlit heading element parses Markdown."""
    # A working link has a counted message in its thread, so there is exactly one row.
    (thread,) = served.rows["serve_thread"]
    name = page_text(thread["thread_title"] or "")
    if name.strip():
        st.text(name)


def gate() -> None:
    if PARAM in st.query_params:
        hashed = access.token_hash(st.query_params[PARAM])
        # A new token replaces whatever the session held, working or not. The same one again is a
        # rerun, which keeps PAGE so that `loaded` does not count the page twice.
        if st.session_state.get(LINK) != hashed:
            st.session_state.pop(LINK, None)
            st.session_state.pop(PAGE, None)
            if hashed is not None:
                st.session_state[LINK] = hashed
    load()


def loaded(page: str, link_id: int) -> None:
    """Count a page load (D155) after it rendered: on opening it or switching to it, not on the
    reruns a widget causes."""
    if st.session_state.get(PAGE) == page:
        return
    try:
        access.record(_url(), link_id, page)
        st.session_state[PAGE] = page
    except Exception as exc:  # the visitor keeps the page; the log says it was not counted
        log.error("usage not recorded (%s)", type(exc).__name__)
