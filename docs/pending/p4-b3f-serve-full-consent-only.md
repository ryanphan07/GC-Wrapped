# p4-b3f-serve-full-consent-only: notes to fold in

## Decision (no number yet) — 2026-12-24 — Serve mode counts only senders whose consent is yes (amends D154, D156)
Decision: Serve mode's views count only messages from senders whose consent is `yes` (`external_ok`). A sender who said `local` is in no serve total, chart, leaderboard row, member count, reaction or chat name, and there is no "Others" card. The served Wrapped card's share of the chat is recomputed over `yes` senders. The local dashboard's marts still count `local_ok` senders (D88, D128). Ryan, 2026-12-24: "No, count only those who said a full yes".
Alternative: keep "Others"; show it only when it stands for two or more people.
Why: in a chat with exactly one `local` sender, "Others" was that person, and chat-mates could tell. A threshold of two still says something about a small group and adds a rule to explain.
Tradeoff: served totals are smaller than the chat's real ones, and the pages do not say so. Sessions and reply times are still shaped by other senders' timestamps (D125). The "Others" columns and grouping in the views are now constant and could be removed.

## STATUS
- Done: `serve_counted_messages` filters `external_ok`; `serve_wrapped.thread_share` is over served members only; the dbt check `serve_relations_are_consented` requires `yes` everywhere and that shares sum to 1; `tests/test_serve_external_consent.py` added, serve tests updated; `docs/golive.md` "What a link shows".
- Deviations from brief: `serve_wrapped.sql` also changed (not listed), because the mart's share divides by `local` senders' messages too. `serve_thread.sql` needed no edit; its column is `members`, counted by `member_key`, not `member_count` by `sender_name`. The dbt test has no `e.local_ok`: it reads the ledger, so `consent in ('yes', 'local')` became `consent = 'yes'` in both places. `serve_counted_messages` has no `external_ok` column, so the acceptance count joins `fct_message_eligibility`.
- Checks: `make lint` pass; `make test` 1571 passed, 1 skipped; `make test-integration` 494 passed, 40 skipped; `make test-warehouse` 35 passed, 1 skipped; `dbt build` on gcw_dev PASS=265, ERROR=0.
- Not verified: the live site keeps the old views until a real-data `make e2e` rebuilds them.
- Open: `dbt/models/serve/serve_counted_messages.sql` `is_others`, `shown_name` and `member_group` are constant, with the grouping built on them in `serve_leaderboard.sql` and `serve_wrapped.sql`.

## resume_log
## 2026-12-24 — p4-b3f-serve-full-consent-only
**Built:** Serve mode's pages count only senders who consented to sharing, including the share on each Wrapped card.
**How:** dbt SQL views (a window function for the share), a dbt data test against the consent ledger, pytest integration tests on Postgres.
**Measured:** none
**Unverified:** the real warehouse rebuild and the live pages.
