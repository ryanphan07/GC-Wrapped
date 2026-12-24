# p4-b3-still-charts (2026-12-24): notes for the shared docs

## Decision (number not yet assigned): the served charts add no pan or zoom
`dashboard/serve_views/activity.py` draws its charts with `st.vega_lite_chart` and a small
hand-written spec. Streamlit's built-in bar and line charts end in `.interactive()`, which binds a
selection to the scales, and neither has an option to turn it off. No Altair import is added. The
data, the day/month switch, field types, axis titles, theme, whole-number ticks and value on tap are
kept. Only the served page changes; the local dashboard keeps zooming. Cost: the spec is ours to
maintain, and small styling differences from the built-in charts (for example how the tooltip and
line points are built) are possible.

## STATUS.md
- Done: served Activity charts can no longer be dragged or zoomed (by their spec).
- Deviations from brief: none.
- Checks: in the PR body.
- Not verified: no real phone and no browser. After the next `make go-live`, scroll past the charts
  on your own phone through your own link only, and tap a bar and a day to see the value.

## resume_log.md
## 2026-12-24 — p4-b3-still-charts
- **Built:** The served Activity page's charts carry no pan or zoom binding.
- **How:** Python, Streamlit `st.vega_lite_chart`, hand-written Vega-Lite specs, Streamlit AppTest.
- **Measured:** none
- **Unverified:** Touch behaviour and appearance on a real phone.
