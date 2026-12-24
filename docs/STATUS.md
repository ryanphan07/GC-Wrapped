# Status
Last session: 2026-12-24 — qt-fold-notes-994a27: the seven notes in docs/pending/ folded into the shared docs (no code change)

## Phase & state
Phase 4 (D144): serve mode is live on real data; no redeploy or sent link is recorded. Main has changes the redeploy would pick up (since D166), and it is now one command, `make redeploy` (D189).
S1a [x]  S1b [x: dropped, D151]  real run [x: fails (margin), D152]  record [x]  go-live: build [x]  phone check [x]  live [x: 2026-11-30, window restarts per D158]  pages trimmed [x]  browser check [x]  links sent [ ]  window [ ]  usage recorded [ ]

## Done this session
- docs/decisions.md D186-D191, docs/resume_log.md six entries, docs/golive.md, CLAUDE.md commands and burst plan, README.md "Deleting a person's messages"; docs/pending/ removed. No new METRICS.md row (#104 had added its own).
- Resolved: #98 is merged; a refresh no longer gives the refusal page (D187, except after a sidebar page switch); the screenshots, the README's dbt counts and the GitHub description no longer show old values (#104).

## Deviations from brief
- README's purge steps rebuild with `make real-ingest` (the guarded route) where the note said `make e2e`.

## Checks
- This session: make lint pass; make test 1680 passed, 1 skipped. Integration, warehouse and dbt tests not run (documentation only).
- Recorded by earlier sessions on the dev stack, not in METRICS.md: make test-integration 505 passed, 40 skipped (#105); make test-warehouse 35 passed, 1 skipped (#101, #103); dbt PASS=265, ERROR=0 (#102); `make redeploy SYNTHETIC=1 TUNNEL=0` ok, 275 s by the shell's clock (#102); `scripts/control_tokens.py --check` 33 tokens for `qwen3.5-4b-q4_k_m` and 33 for `qwen3.5-0.8b-q4_k_m` (#87); serve container Memory and MemorySwap 1073741824 (#86), 165.5MiB / 1GiB after loading the pages (#74); one `load_eligible` reload, 223 eligible of 464 messages: median 26.7 ms over 20 runs, min 24.8, max 34.9 (#80).

## Not verified
- The redeploy (`make redeploy ENV_FILE=<env file>`) has not run on real data or with a real tunnel. It brings the changes since D166 to the live site, rebuilds the serve views (until then they still count `local` senders) and writes the messages file. After it, on your own link only: names, chat titles and sizes; refresh on both pages; "Open in Safari" from Instagram; the bordered row is in view and taps at both edges without covering the last card; tap a bar and a day. No message has been pasted from a phone or a Windows editor; Instagram's link preview is untested.
- No real-data run of `purge-member` (its ingest line not seen through Airflow or `real-ingest`) or `usage-record` (no real `git push` or `gh pr create` from it). The redeploy CI step has not been run outside CI. No real `tailscale` command ran against the config reading (#85). No upload was sent to a running container.
- The failed-ingest line has not been seen in a real-data run. No tag or embed run with the real models since #80; none against a real hung server (#84). Reload time at real size unmeasured. Control token lists of the 2B and reference models unchecked. Dev builds retagged the shared image `gcw-dashboard`; serve-up rebuilds.

## Open issues and questions
- Question: hide the served pages' sidebar page list, so every page switch keeps `?k=`? The token in the address is also in browser history and screenshots (D187).
- Question: should `ledger.py` (protected) accept a `no` row for a purged member, so it need not be deleted after a rebuild? src/gcwrapped/purge_member.py `REBUILD_LINE` says `make e2e`; real data goes through `make real-ingest`.
- A chat title can be people's names (two-person or unnamed chat), shown whatever their consent: read the invite `chat` column before sending links.
- src/gcwrapped/serve/redeploy.py:441 consent coverage runs before the ingest, so a sender new in that export is not in its question (they are in no page until they answer). redeploy.py:453 its consent sentence could now also say `local` senders are not counted.
- serve/usage_record.py: "links issued" counts a link per member per thread, active members by display name (D156), so they are not a ratio; rows are dated in UTC with the checkout's HEAD (run on an up-to-date main); the local `usage-record-<date>` branch stays until deleted.
- dbt/models/serve: `is_others`, `shown_name`, `member_group` are now constant (serve_counted_messages.sql, and the grouping in serve_leaderboard.sql and serve_wrapped.sql).
- src/gcwrapped/labeling/terminal.py:65 `page_text` still breaks tag-character flags. /activity fits; an unknown path shows Streamlit's "Page not found" box. With an unreadable tunnel status go-dark can leave a Funnel up (D160): `tailscale funnel reset`.
- Serve: no rate limit; /_stcore/health and /_stcore/metrics public; pages can be framed; consent-prune leaves a revoked member's invite-file row and message block until the next invite-links. At most 128 disconnected sessions are kept (Streamlit's cap), so strangers' visits can push out a friend's before 12 hours.
- src/gcwrapped/serve/commands.py:189 `_compose` runs `docker info` before every compose call: if that or the `up` after the password change fails before the container is replaced, pages stay broken until `serve-up` is rerun. commands.py `go-live`'s closing page check only prints: `pages: failed` can sit above `go-live: ok` with the window started. A refused `serve-up` or `go-live` leaves the new container running. The check proves the views may be read, not that rows render.
- src/gcwrapped/serve/links.py: a messages file left open and saved after a rerun overwrites the new one; close it before `invite-links`. dashboard/views/activity.py:101 the local daily line skips days without messages.
- src/gcwrapped/tagging/runner.py:160 a tag of another sender's message made with revoked text in its context is kept. runner.py:131 and retrieval/embed.py:145 a message deleted between check and insert stops the run; a rerun resumes.
- tests/test_cli_errors.py:134 can exceed its 60 s limit on a busy machine; 2 tests in tests/test_llm_server_local.py timed out once on a loaded laptop (#87). A gcw_dev built before #73 keeps old "call ended" rows. Never run by unit or integration tests: retrieval/commands.py:248, tagging/evaluation.py:101, labeling/sampling.py:86, dashboard/queries.py:33, cli.py:377 onward; classifier encoder code needs the `encoder` group.
- answer-eval B and grading had different outcome counts (METRICS.md). CI tag-eval gate varies between runs. Altering enrich.message_embeddings needs analytics.ask_message_embeddings dropped first; Ask is down while dbt rebuilds. Session gaps and reply times show others' timestamps (D125). gcw_ask can change its own settings and, until a serve-up, keeps PUBLIC rights in other databases. Swap often exceeds 256 MiB (restart WSL before eval-all, D126); never compare by hand after a failed eval-all. consent_priorities.csv is never pruned. No promote or re-ingest between grading sessions; a reworded question keeps its grade. A worst-case prompt would likely exceed 600 s.

## Suggested next session
Ryan's redeploy and sending the links; after the window ends, `make usage-record`.
