# p4-b3h-hide-side-menu (2026-12-24)

## Decision (no number yet)
### 2026-12-24 — Serve pages hide the page list
`dashboard/serve.py` calls `st.navigation(..., position="hidden")`. Streamlit drops the query string on a switch from the page list, so `?k=` was lost and the next refresh refused. The bordered bottom row, which passes `?k=`, is now the only control on the page for switching. `position="top"` would drop the token the same way; restoring it by script is more than one argument for the same result. Cost: no side menu on any screen size. The local dashboard is unchanged.

## Status
- Done: the argument, the comment above the page link, the test module docstring, one new test.
- Deviations from brief: the "fails without the argument" check used a throwaway script (same wrapper, `session.gate` stubbed out) because Docker did not answer, not the new test itself.
- Checks: make lint pass; make test 1680 passed, 1 skipped. Docker did not answer: `tests/test_serve_page_links_integration.py` and `tests/test_serve_pages_integration.py` were not run locally.
- Not verified: the PR's `integration` CI job; no browser or phone this session. After the next redeploy, switch pages on your own link and refresh on both.
- Resolves the open question "hide the sidebar page list on the served pages?" and the sidebar exception to the refresh issue.

## Resume log
## 2026-12-24 — p4-b3h-hide-side-menu
- **Built:** the served app hides Streamlit's page list, so the page offers only the bottom link, which keeps the link's token.
- **How:** Python, Streamlit (`st.navigation` with `position="hidden"`), pytest with Streamlit AppTest.
- **Measured:** none
- **Unverified:** the integration tests locally (CI runs them); refresh on a real phone.
