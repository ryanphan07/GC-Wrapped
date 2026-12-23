# Pending: P4-B3e, a visible link between Wrapped and Activity (branch p4-b3e-page-links)

For a later session to fold into STATUS.md, decisions.md and resume_log.md.

## STATUS

### Done this session
- dashboard/serve.py: each serve page shows one labeled link to the other, fixed at the bottom (`st.bottom`).
- tests/test_serve_page_links_integration.py (new); docs/golive.md: one sentence.
- Resolved: the page list being hidden behind `»` on a phone (noted on PR #71 and at the 2026-12-22 serve review).

### Deviations from brief
- The Playwright image has no Python `playwright` package: it was installed inside the throwaway container (`pip install playwright==1.65.0`).
- The stack was taken down with `make serve-down` and `make down`, not `go-dark`, which would also have revoked the dev links that existed before this session.
- `make up` also started the dev airflow and dashboard containers; `make down` stopped them.

### Checks (dev stack, 2026-12-23)
- make lint test: pass; 1360 passed, 1 skipped.
- make test-integration: pass; 410 passed, 7 skipped.
- With the link removed from dashboard/serve.py, the new file: 2 failed, 3 passed (the 3 assert that there is no link).
- make go-live SYNTHETIC=1 TUNNEL=0 with a failing stub `tailscale` first on PATH: go-live ok; the stub's only call was `funnel status --json`.
- Headless Chromium (Playwright image v1.65.0), 390x844 and 1280x800: on both pages the link was in view without scrolling; tapping (phone) or clicking (desktop) it opened the other page with no refusal page; scrolled to the end, the last element ended above the link's bar; on desktop the sidebar listed both pages after navigating.
- Not run: dbt-build, test-warehouse (no model changed).

### Not verified
- No real phone or iOS Safari, whose own toolbar can change the visible height; Chromium emulation only.
- Real data: nothing run. The link goes live with the next redeploy.

### Open issues
- dashboard/serve.py: the link is plain small text (`st.page_link`), so it reads as a label more than a button on a phone.

## Decision (no number yet)

## D? — 2026-12-23 — Serve pages link to each other with one fixed label at the bottom
A phone keeps Streamlit's sidebar closed behind `»`, so someone opening a link may not find the second page. `dashboard/serve.py` adds one `st.page_link` in `st.bottom` after the page has run. `st.navigation(position="top")` was not used: in Streamlit 1.66.1 the frontend goes back to the sidebar on a phone-sized viewport. Labels are fixed text with no chat or member name, because labels render Markdown. A page that calls `st.stop()` (refusal, database failure) gets no link. The sidebar is unchanged. This is navigation, not a caption, so D157 stands. Cost: the bar takes some height on every page.

## Resume log entry

## 2026-12-23 — p4-b3e-page-links
- **Built:** Each serve-mode page shows a labeled link to the other, visible on a phone without opening the sidebar.
- **How:** Python, Streamlit (`st.navigation`, `st.bottom`, `st.page_link`), pytest with Streamlit AppTest, headless Chromium through Playwright.
- **Measured:** none
- **Unverified:** A real phone; the redeploy on real data.
