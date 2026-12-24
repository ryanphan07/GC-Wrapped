# Status
Last session: 2026-12-23 — qt-fold-notes-e3da8d: the two notes in docs/pending/ folded into the shared docs (no code change)

## Phase & state
Phase 4 (D144): serve mode is live on real data; no redeploy or sent link is recorded. Main has changes the redeploy would pick up (since D166).
S1a [x]  S1b [x: dropped, D151]  real run [x: fails (margin), D152]  record [x]  go-live: build [x]  phone check [x]  live [x: 2026-11-30, window restarts per D158]  pages trimmed [x]  browser check [x]  links sent [ ]  window [ ]  usage recorded [ ]

## Done this session
- docs/decisions.md D174 (three timeouts in a row stop a run); docs/resume_log.md: two entries; docs/pending/ removed.
- Folded from #82: the Activity leaderboard keeps joined emoji whole, so D168's "still uses `safe_text`" no longer holds. From #84: `make tag`, `tag-eval` and `embed` stop on a hung server; a timed-out embed batch still falls back to one request per window, and those requests count.
- Resolved: joined emoji in Activity member names; the embed timeout branch (`retrieval/client.py`) now has a test.

## Deviations from brief
- The brief lists one pending file; main held two (qt-hung-model-server merged later). Both were folded and deleted.
- Auto mode denied one command (user deny rules): deleting the two notes, chained with a recursive text search from the repo root, which would have reached `data/`. The search was not rerun that way; the deletion, which no rule covers, ran on its own, and a `git grep` of named tracked paths checked for leftover references.

## Checks
- This session: make lint pass; make test 1490 passed, 1 skipped. Integration, warehouse and dbt tests not run (documentation only).
- Recorded by earlier sessions on the dev stack, not in METRICS.md: make test-integration 446 passed, 14 skipped, 1085.89 s (#84); serve container limit 1073741824 bytes, 165.5MiB / 1GiB after loading the pages (#74); one `load_eligible` reload, 223 eligible of 464 messages: median 26.7 ms over 20 runs, min 24.8, max 34.9 (#80).

## Not verified
- No real phone or Safari (Chromium emulation only; Safari's toolbar can change the visible height). Real names, chat titles and sizes: open your own link after the redeploy.
- The failed-ingest line has not been seen in a real-data run (the next `make e2e` rebuilds the Airflow image). No tag or embed run with the real models since #80; none against a real hung server (#84). Reload time at real size unmeasured. Control tokens checked against the default model's tokenizer only.
- The dev build retagged the shared image `gcw-dashboard`; running real containers keep theirs, and serve-up rebuilds.

## Open issues and questions
- A chat title can be people's names (two-person or unnamed chat), shown whatever their consent: read the invite `chat` column before sending links.
- src/gcwrapped/labeling/terminal.py:65 `page_text` still breaks tag-character flags. dashboard/serve.py: the page link is small text, reads as a label on a phone. /activity fits; an unknown path shows Streamlit's "Page not found" box.
- src/gcwrapped/serve/tunnel.py:114 a tailnet-only `tailscale serve` on 443 counts as Funnel off, so tunnel-up or -down would replace or remove it; a foreground `tailscale funnel` is not read. With an unreadable status go-dark can leave a Funnel up (D160): `tailscale funnel reset`. Open PR #85 (not merged) is on this.
- Serve: no rate limit; /_stcore/health and /_stcore/metrics public; pages can be framed; consent-prune leaves a revoked member's invite-file row until the next invite-links. docker-compose.yml `serve`: `mem_limit` alone allows as much swap again; uploads not tried against it (open PR #86).
- src/gcwrapped/tagging/runner.py:160 a tag of another sender's message made with revoked text in its context is kept. runner.py:131 and src/gcwrapped/retrieval/embed.py:145 a message deleted between check and insert stops the run; a rerun resumes.
- src/gcwrapped/tagging/prompt.py:68 `<tts_pad>`, `<tts_text_bos>`, `<tts_text_eod>`, `<tts_text_bos_single>` are not broken, though the default model reads each as one token: planning decides (open PR #87).
- tests/test_cli_errors.py:134 `test_importing_every_module_loads_no_settings` can exceed its 60 s limit on a busy machine.
- README "Results at a glance" dbt row and the GitHub repo description state old counts: `make metrics` and a new row. A gcw_dev built before #73 keeps its old "call ended" rows beside the new ones.
- Never run by unit or integration tests: retrieval/commands.py:248, tagging/evaluation.py:101, labeling/sampling.py:86, dashboard/queries.py:33, cli.py:377 onward (several commands); classifier encoder code needs the `encoder` group.
- answer-eval B and grading had different outcome counts (METRICS.md). CI tag-eval gate varies between runs. Altering enrich.message_embeddings needs analytics.ask_message_embeddings dropped first; Ask is down while dbt rebuilds. session_id gaps and reply times show others' timestamps (D125). gcw_ask can change its own settings and, until a serve-up, keeps PUBLIC rights in other databases. Swap often exceeds 256 MiB (restart WSL before eval-all, D126); never compare by hand after a failed eval-all. consent_priorities.csv is never pruned. No promote or re-ingest between grading sessions; a reworded question keeps its grade. A worst-case prompt would likely exceed 600 s.

## Suggested next session
None until the window ends; then record the usage rows in METRICS.md.
