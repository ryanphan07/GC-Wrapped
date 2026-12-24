# Pending: qt-serve-page-title (2026-12-23)

## Decision (no number yet)
## D<n> — 2026-12-23 — The dashboard image rewrites Streamlit's `index.html` head
The HTML sent before the app's JavaScript runs was Streamlit's own page, titled `Streamlit`, with no
`robots` tag. The image build (`dashboard/Dockerfile`) now rewrites the installed file with
`gcwrapped.dashboard.page_head`: title `GC Wrapped` and `noindex, nofollow`, fixed text for every
link. The build fails unless `<title>Streamlit</title>` is there exactly once, so a Streamlit upgrade
that changes it is seen. Editing the installed file was chosen over a proxy, which would be one more
thing to run. `noindex` is a request that a crawler can ignore. The local dashboard shares the image
and gets the same title.

## STATUS
- Done: `src/gcwrapped/dashboard/page_head.py`, `dashboard/Dockerfile`, `tests/test_page_head.py`.
- Deviations from brief: the tests and the serve check ran as written. `make up` (needed for the
  integration tests) also started Airflow and the dashboard; `make down` stopped them.
- Checks: make lint pass; make test 1570 passed, 1 skipped; make test-integration 454 passed,
  40 skipped, 690.70 s (llm and embed services were not running). dbt tests not run.
  Synthetic serve on 8601: `/` and `/activity` had the new title and the robots tag.
- Not verified: the real serve image has this only after the next `make serve-up` (or `go-live`) with
  the real env file. How Instagram previews a link in a DM has not been tested.
- The dev build retagged the shared image `gcw-dashboard`; running real containers keep theirs.

## Resume log
## 2026-12-23 — qt-serve-page-title
**Built:** the dashboard image's first HTML is titled `GC Wrapped` and carries a `noindex, nofollow` robots tag.
**How:** Python, Docker build step, Streamlit's installed `index.html`, pytest.
**Measured:** none.
**Unverified:** the real serve image after the next redeploy.
