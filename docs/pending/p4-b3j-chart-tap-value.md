# Pending notes: p4-b3j-chart-tap-value (2026-12-24)

To be folded into the shared docs by a later session.

## Decision (no number yet)

### 2026-12-24 — A tap on a served chart writes its value above the chart (amends D184)
The hover tooltip opens on pointer movement, so a tap without movement showed nothing in Chromium
emulation (the planner's and two earlier sessions' tests; this session could not start Chromium).
Each served chart is now a Vega-Lite `layer`: the bar or line, an invisible point layer holding a
`picked` point selection (`on: click`, `nearest`, x only), and a text layer showing the picked row's
`value_label` at the top right. The label is built in Python, so no browser time zone can move a
date. Nothing is bound to the scales and there is no `on_select`, so a tap causes no rerun and no
usage row. Not chosen: a longer tooltip delay or a custom tooltip script (Streamlit has no hook),
a table under each chart (too long on a phone). Cost: a 28 px strip above each chart, and a text
colour fixed at a grey meant for both themes.

## STATUS.md
- Done: `dashboard/serve_views/activity.py` (tap value), `tests/test_serve_pages_integration.py`
  (the no-zoom test follows the layered spec; value label and text layer tests added).
- Checks: make lint pass; make test 1680 passed, 1 skipped. Integration tests not run locally
  (Docker answered 500, so no Postgres); the PR's `integration` CI job runs them.
- Not verified: no real iPhone, and no browser at all this session (Chromium lacks `libnspr4.so`).
  After the next `make redeploy`, tap one bar through your own link, in light or dark mode.
- Deviations from brief: the two browser and local integration checks above were not run.

## resume_log.md
None until the tap has been seen working in a browser.
