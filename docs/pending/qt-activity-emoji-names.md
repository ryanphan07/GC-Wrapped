# Pending: names with joined emoji show whole on Activity (branch qt-activity-emoji-names)

For a later session to fold into STATUS.md and resume_log.md.

## STATUS

### Done this session
- dashboard/serve_views/activity.py: leaderboard names go through `page_text` (as Wrapped since #74), so a joined emoji stays one picture.
- tests/test_serve_pages_integration.py: one test for it.

### Deviations from brief
- The brief names the page `dashboard/serve_views/activity.py`; that path is from the repo root, not under `src/gcwrapped/`.

### Checks (dev stack, 2026-12-23)
- make lint: pass.
- make test: 1485 passed, 1 skipped.
- make test-integration: 437 passed, 14 skipped (encoder group, llm and embed services not running).
- With the source line undone, the new test failed; with it, passed.
- Not run: dbt-build, test-warehouse (no model changed).

### Not verified
- No browser or real phone. Real data: nothing run; it goes live with the next `make go-live`.

### Open issues
- None new.

## Decisions
None.

## Resume log entry

## 2026-12-23 — qt-activity-emoji-names
- **Built:** A member name with a joined emoji shows whole in the serve-mode Activity leaderboard.
- **How:** Python, Streamlit, pytest with Streamlit AppTest against Postgres.
- **Measured:** none
- **Unverified:** A real browser; the redeploy on real data.
