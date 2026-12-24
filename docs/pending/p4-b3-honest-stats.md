# Pending: p4-b3-honest-stats (2026-12-23)

For the next session that folds pending notes into the shared docs.

## Decisions (no number yet)

### The pages' labels say only what was counted
The card shows the busiest weekday and the busiest hour on two lines, because `mart_member_wrapped` counts them separately and the pair "Tuesdays at 10 pm" may never have happened. Its totals say "typed" (`has_user_text`, D95), because the Activity page counts every message of a member. The served daily chart has a zero for each day without messages (same `resample` call as the monthly chart); the line chart and the 90-day limit stay (D166). Labels changed, not data: no dbt model, view or column changed, and the served pages gain no captions (D157). `CARD_NOTE` is unchanged.

## STATUS
- Done: `card_lines` (served and local card); daily branch of `dashboard/serve_views/activity.py`; tests updated, one added.
- Deviations from brief: none.
- Checks: make lint pass; make test 1567 passed, 1 skipped; make test-integration 452 passed, 40 skipped, 766.80 s. With the `resample` line removed, `test_a_long_chat_is_charted_by_month[90-day]` failed (3 points, expected 91). Warehouse and dbt tests not run (no dbt change).
- Not verified: the pages on a phone. The change reaches the live site with the next `make go-live`.
- Open: `docs/img/wrapped.png` shows the old labels and needs a new screenshot.
- Open: the local dashboard's Activity page has the same gap in its daily line (days without messages are not zero).

## Resume log
## 2026-12-23 — p4-b3-honest-stats
**Built:** The Wrapped card states busiest day and hour separately and labels its totals as typed messages; the served daily chart shows days without messages as zero.
**How:** Python, pandas `resample`, Streamlit; pytest unit and integration tests on synthetic data.
**Measured:** none
**Unverified:** The pages on a real phone after the next `make go-live`.
