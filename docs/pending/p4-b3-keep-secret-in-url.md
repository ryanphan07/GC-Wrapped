# p4-b3-keep-secret-in-url (2026-12-24)

## Decision (no number yet)
### 2026-12-24 — Serve pages leave the link's secret in the address (amends D154, D156)
Ryan decided this on 2026-12-24. `gate()` no longer clears the query string, so a refresh, a reconnect after the session is gone and "open in Safari" load the page instead of the refusal page. The session still holds only the token's hash; the same token again keeps the counted page, a different one replaces the session. Streamlit drops the query string on a page switch, so the bottom page link passes `?k=` to the other page (`st.page_link(query_params=...)`). The sidebar's page list cannot, so a refresh after switching there is still refused. Revocation is unchanged: every run reads `serve.links`. Cost: the secret stays visible in the address bar, so it is in browser history and in any screenshot or copied address; whoever gets it sees what the member sees until `revoke-link`. A refresh is now a new session and counts as a new page load (D155).

## Text for docs/golive.md
In the request path: `gcwrapped.serve.session` "reads `?k=`, leaves it on the address, keeps its sha256 in the session".

## Status
- Done: `serve/session.py` keeps `?k=` and forgets the counted page only when the token changes; `dashboard/serve.py` page link carries it; tests updated and added.
- Deviations from brief: (1) `dashboard/serve.py` changed although no task names it: without it the address on the second page has no `?k=` and a refresh there is refused. (2) The new `gate()` tests in `tests/test_serve.py` are marked `integration` (no database needed), because the unit-test CI job has no Streamlit and would never run them. (3) Two existing tests changed beyond the cleared-address assertion: a tampered session value now needs an address without `?k=`, and the "token not stored" check reads the app's session keys only, since Streamlit's session object holds the query string.
- Checks: make lint pass; make test 1571 passed, 1 skipped; `tests/test_serve*.py` and `tests/test_invite_messages.py` 279 passed, 1 failed, then `tests/test_serve_pages_integration.py` 33 passed after fixing that test. Full integration, warehouse and dbt tests not run.
- Not verified: no real browser or phone. After the next `make go-live`, open your own link, refresh on both pages, and use "Open in Safari" from Instagram.
- Resolves the open issue "A browser refresh gives the refusal page", except after a sidebar page switch.
- Open question: hide the sidebar page list on the served pages, so every page switch keeps `?k=`?

## Resume log
## 2026-12-24 — p4-b3e-keep-secret-in-url
- **Built:** a served page reloads from its own address: the link's token stays in the query string and the page link carries it across pages.
- **How:** Python, Streamlit (`st.query_params`, `st.session_state`, `st.page_link`), pytest with Streamlit AppTest.
- **Measured:** none
- **Unverified:** refresh and "Open in Safari" on a real phone.
