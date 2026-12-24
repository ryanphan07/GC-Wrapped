# p4-b3-page-button (2026-12-24)

## Decision (no number yet)
### 2026-12-24 — The link between the serve pages is a bordered full-width row
The D169 link stays `st.page_link`, inside `st.container(border=True)` in `st.bottom`, with `width="stretch"` and a Material Symbols arrow (served by Streamlit itself, D130). Labels and targets are unchanged (D169). Not `st.button` with `st.switch_page`: a tap would rerun the current page, database reads included, before switching. Not custom CSS: it depends on Streamlit's class names (D159). Cost: the bar is taller.

## Status
- Done: `dashboard/serve.py` bordered link row; `tests/test_serve_page_links_integration.py` checks icon, border, and no bordered row on refusal or database failure.
- Deviations from brief: none.
- Checks: make lint pass; make test 1568 passed, 1 skipped; make test-integration 453 passed, 40 skipped, 858.52 s (run before a typing-only fix to the new test helper); the two serve page test files 35 passed. With the container removed, the border assertion fails. Warehouse and dbt tests not run.
- Not verified: no Chromium found on this machine, so nothing was looked at in a browser. At phone width check that the whole row is in view, that taps near both edges open the other page, and that the row does not cover the last card of a long Activity page. It goes live with the next `make go-live`.
- Resolves the open issue "the page link is small text, reads as a label on a phone" once that look confirms it.

## Resume log
## 2026-12-24 — p4-b3-page-button
- **Built:** the link between serve mode's Wrapped and Activity pages is a bordered full-width row with an arrow.
- **How:** Python, Streamlit (`st.container`, `st.page_link`), pytest with Streamlit AppTest.
- **Measured:** none
- **Unverified:** how it looks and taps on a phone.
