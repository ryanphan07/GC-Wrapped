# Status
Last session: 2026-12-24 — qt-fold-notes-a1c9bf: the five notes in docs/pending/ folded into the shared docs (no code change)

## Phase & state
Phase 4 (D144): serve mode is live on real data; no redeploy or sent link is recorded. Main has changes the redeploy would pick up (since D166). PR #98 (go-live and serve-status print the usage window) is open, not merged; its notes are not folded.
S1a [x]  S1b [x: dropped, D151]  real run [x: fails (margin), D152]  record [x]  go-live: build [x]  phone check [x]  live [x: 2026-11-30, window restarts per D158]  pages trimmed [x]  browser check [x]  links sent [ ]  window [ ]  usage recorded [ ]

## Done this session
- docs/decisions.md D181-D185, docs/resume_log.md five entries, docs/golive.md, CLAUDE.md `serve-up`, `serve-status`, `invite-links` and `go-live` lines; docs/pending/ removed. No METRICS.md row: the notes held none.
- Now on main from #92 and #94-#97: the first HTML is titled GC Wrapped with noindex; invite-links writes a messages file; go-live and serve-status check the pages; the served charts add no pan or zoom; the link between pages is a bordered row.

## Deviations from brief
- none

## Checks
- This session: make lint pass; make test 1571 passed, 1 skipped. Integration, warehouse and dbt tests not run (documentation only).
- Recorded by earlier sessions on the dev stack, not in METRICS.md: make test-integration 473 passed, 40 skipped, 978.53 s (#94), 466 passed, 40 skipped (#95), 454 passed, 40 skipped, 690.70 s (#92), 453 passed, 40 skipped, 858.52 s (#97); dbt-build PASS=265, ERROR=0 (#86); `scripts/control_tokens.py --check` 33 tokens for `qwen3.5-4b-q4_k_m` and 33 for `qwen3.5-0.8b-q4_k_m`, the same list (#87); the serve container had Memory and MemorySwap 1073741824, healthy, restart unless-stopped (#86), 165.5MiB / 1GiB after loading the pages (#74); one `load_eligible` reload, 223 eligible of 464 messages: median 26.7 ms over 20 runs, min 24.8, max 34.9 (#80).

## Not verified
- The redeploy (`make go-live`) brings #85, #86, #89-#92 and #94-#97 to the live site and writes the messages file. No real phone or Safari (emulation and a websocket client only). Real names, chat titles and sizes: open your own link after it.
- On your phone, through your own link only: the bordered row is in view, taps near both its edges work and it does not cover the last card of a long Activity page (nothing was looked at in a browser); scroll past the charts and tap a bar and a day to see the value. No message has been pasted from a phone or a Windows editor. How Instagram previews a link in a DM is untested.
- No real `tailscale` command ran against the new config reading (#85), including what `funnel --https=443 off` does with only a foreground Funnel or a tailnet-only serve up. No upload was sent to a running container.
- The failed-ingest line has not been seen in a real-data run (the next `make e2e` rebuilds the Airflow image). No tag or embed run with the real models since #80; none against a real hung server (#84). Reload time at real size unmeasured. Control token lists of the 2B and reference models unchecked. Dev builds retagged the shared image `gcw-dashboard`; running real containers keep theirs, and serve-up rebuilds.

## Open issues and questions
- A chat title can be people's names (two-person or unnamed chat), shown whatever their consent: read the invite `chat` column before sending links.
- src/gcwrapped/labeling/terminal.py:65 `page_text` still breaks tag-character flags. The page link read as a label on a phone; the bordered row (D185) awaits that look. /activity fits; an unknown path shows Streamlit's "Page not found" box.
- With an unreadable tunnel status go-dark can leave a Funnel up (D160): `tailscale funnel reset`.
- Serve: no rate limit; /_stcore/health and /_stcore/metrics public; pages can be framed; consent-prune leaves a revoked member's invite-file row until the next invite-links (its messages-file block too). A browser refresh gives the refusal page (the token stays off the address bar; changing that is Ryan's choice). At most 128 disconnected sessions are kept (Streamlit's cap), so later ones, strangers' refused visits included, can push out a friend's before 12 hours; a restart or redeploy drops all.
- src/gcwrapped/serve/commands.py:189 `_compose` runs `docker info` (30 s limit) before every compose call, the `up` after the password change included: if that or `up` fails before the container is replaced, the pages stay broken until `serve-up` is rerun.
- src/gcwrapped/serve/links.py: a messages file left open in an editor and saved after a rerun overwrites the new one; close it before running `invite-links`. src/gcwrapped/serve/commands.py:420 `go-live`'s closing status runs the page check again and only prints it: views that break after `serve-up` show `pages: failed` above `go-live: ok`, with the window started. A refused `serve-up` or `go-live` leaves the new container running and an already-up Funnel as it was. The check proves the views exist and may be read, not that rows render; each run uses up one usage id (no row stays, no count reads ids).
- `docs/img/wrapped.png` shows the old labels and needs a new screenshot. dashboard/views/activity.py:101 the local daily line still skips days without messages (not zero).
- src/gcwrapped/tagging/runner.py:160 a tag of another sender's message made with revoked text in its context is kept. runner.py:131 and src/gcwrapped/retrieval/embed.py:145 a message deleted between check and insert stops the run; a rerun resumes.
- tests/test_cli_errors.py:134 `test_importing_every_module_loads_no_settings` can exceed its 60 s limit on a busy machine. tests/test_llm_server_local.py: 2 of its tests hit `ChatTimeout` on a loaded laptop once and passed on a rerun (#87).
- README "Results at a glance" dbt row and the GitHub repo description state old counts: `make metrics` and a new row. A gcw_dev built before #73 keeps its old "call ended" rows beside the new ones.
- Never run by unit or integration tests: retrieval/commands.py:248, tagging/evaluation.py:101, labeling/sampling.py:86, dashboard/queries.py:33, cli.py:377 onward (several commands); classifier encoder code needs the `encoder` group.
- answer-eval B and grading had different outcome counts (METRICS.md). CI tag-eval gate varies between runs. Altering enrich.message_embeddings needs analytics.ask_message_embeddings dropped first; Ask is down while dbt rebuilds. session_id gaps and reply times show others' timestamps (D125). gcw_ask can change its own settings and, until a serve-up, keeps PUBLIC rights in other databases. Swap often exceeds 256 MiB (restart WSL before eval-all, D126); never compare by hand after a failed eval-all. consent_priorities.csv is never pruned. No promote or re-ingest between grading sessions; a reworded question keeps its grade. A worst-case prompt would likely exceed 600 s.

## Suggested next session
None until the window ends; then record the usage rows in METRICS.md.
