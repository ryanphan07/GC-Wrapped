# Status
Last session: 2026-12-23 — qt-fold-notes-155aba: the six notes in docs/pending/ folded into the shared docs (no code change)

## Phase & state
Phase 4 (D144): serve mode is live on real data; no redeploy or sent link is recorded. Main has changes the redeploy would pick up (since D166). PR #92 (page title, noindex) is open, not merged.
S1a [x]  S1b [x: dropped, D151]  real run [x: fails (margin), D152]  record [x]  go-live: build [x]  phone check [x]  live [x: 2026-11-30, window restarts per D158]  pages trimmed [x]  browser check [x]  links sent [ ]  window [ ]  usage recorded [ ]

## Done this session
- docs/decisions.md D175-D180, docs/resume_log.md six entries, METRICS.md three Serving rows, docs/golive.md, CLAUDE.md `usage-summary` line; docs/pending/ removed.
- Now on main from #85-#87 and #89-#91: tunnel commands read every serve config; serve refuses uploads, has no swap and keeps sessions 12 hours; all listed control tokens are broken; serve-up builds first; usage-summary prints the window; labels say what was counted.
- Resolved: tailnet-only and foreground serves in tunnel.py (#85); serve swap and uploads (#86); the four `tts` strings (#87).

## Deviations from brief
- none

## Checks
- This session: make lint pass; make test 1568 passed, 1 skipped, 590.29 s. Integration, warehouse and dbt tests not run (documentation only).
- Recorded by earlier sessions on the dev stack, not in METRICS.md: make test-integration 452 passed, 40 skipped, 766.80 s (#91); dbt-build PASS=265, ERROR=0 (#86); `scripts/control_tokens.py --check` 33 tokens for `qwen3.5-4b-q4_k_m` and 33 for `qwen3.5-0.8b-q4_k_m`, the same list (#87); the serve container had Memory and MemorySwap 1073741824, healthy, restart unless-stopped (#86), 165.5MiB / 1GiB after loading the pages (#74); one `load_eligible` reload, 223 eligible of 464 messages: median 26.7 ms over 20 runs, min 24.8, max 34.9 (#80).

## Not verified
- The redeploy (`make go-live`) brings #85, #86, #89, #90 and #91 to the live site. No real phone or Safari (emulation and a websocket client only). Real names, chat titles and sizes: open your own link after it.
- No real `tailscale` command ran against the new config reading (#85), including what `funnel --https=443 off` does with only a foreground Funnel or a tailnet-only serve up. No upload was sent to a running container.
- The failed-ingest line has not been seen in a real-data run (the next `make e2e` rebuilds the Airflow image). No tag or embed run with the real models since #80; none against a real hung server (#84). Reload time at real size unmeasured. Control token lists of the 2B and reference models unchecked.
- Dev builds retagged the shared image `gcw-dashboard`; running real containers keep theirs, and serve-up rebuilds.

## Open issues and questions
- A chat title can be people's names (two-person or unnamed chat), shown whatever their consent: read the invite `chat` column before sending links.
- src/gcwrapped/labeling/terminal.py:65 `page_text` still breaks tag-character flags. dashboard/serve.py: the page link is small text, reads as a label on a phone. /activity fits; an unknown path shows Streamlit's "Page not found" box.
- With an unreadable tunnel status go-dark can leave a Funnel up (D160): `tailscale funnel reset`.
- Serve: no rate limit; /_stcore/health and /_stcore/metrics public; pages can be framed; consent-prune leaves a revoked member's invite-file row until the next invite-links. A browser refresh gives the refusal page (the token stays off the address bar; changing that is Ryan's choice). At most 128 disconnected sessions are kept (Streamlit's cap), so later ones, strangers' refused visits included, can push out a friend's before 12 hours; a restart or redeploy drops all.
- src/gcwrapped/serve/commands.py:186 `_compose` runs `docker info` (30 s limit) before every compose call, the `up` after the password change included: if that or `up` fails before the container is replaced, the pages stay broken until `serve-up` is rerun.
- `docs/img/wrapped.png` shows the old labels and needs a new screenshot. dashboard/views/activity.py:101 the local daily line still skips days without messages (not zero).
- src/gcwrapped/tagging/runner.py:160 a tag of another sender's message made with revoked text in its context is kept. runner.py:131 and src/gcwrapped/retrieval/embed.py:145 a message deleted between check and insert stops the run; a rerun resumes.
- tests/test_cli_errors.py:134 `test_importing_every_module_loads_no_settings` can exceed its 60 s limit on a busy machine. tests/test_llm_server_local.py: 2 of its tests hit `ChatTimeout` on a loaded laptop once and passed on a rerun (#87).
- README "Results at a glance" dbt row and the GitHub repo description state old counts: `make metrics` and a new row. A gcw_dev built before #73 keeps its old "call ended" rows beside the new ones.
- Never run by unit or integration tests: retrieval/commands.py:248, tagging/evaluation.py:101, labeling/sampling.py:86, dashboard/queries.py:33, cli.py:377 onward (several commands); classifier encoder code needs the `encoder` group.
- answer-eval B and grading had different outcome counts (METRICS.md). CI tag-eval gate varies between runs. Altering enrich.message_embeddings needs analytics.ask_message_embeddings dropped first; Ask is down while dbt rebuilds. session_id gaps and reply times show others' timestamps (D125). gcw_ask can change its own settings and, until a serve-up, keeps PUBLIC rights in other databases. Swap often exceeds 256 MiB (restart WSL before eval-all, D126); never compare by hand after a failed eval-all. consent_priorities.csv is never pruned. No promote or re-ingest between grading sessions; a reworded question keeps its grade. A worst-case prompt would likely exceed 600 s.

## Suggested next session
None until the window ends; then record the usage rows in METRICS.md.
