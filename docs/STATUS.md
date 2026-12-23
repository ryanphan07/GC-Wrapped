# Status
Last session: 2026-12-23 — qt-fold-notes: the notes in docs/pending/ folded into the shared docs (no code change)

## Phase & state
Phase 4 (D144): serve mode is live on real data; no redeploy or sent link is recorded. Main has changes the redeploy would pick up (D166-D169).
S1a [x]  S1b [x: dropped, D151]  real run [x: fails (margin), D152]  record [x]  go-live: build [x]  phone check [x]  live [x: 2026-11-30, window restarts per D158]  pages trimmed [x]  browser check [x]  links sent [ ]  window [ ]  usage recorded [ ]

## Done this session
- docs/decisions.md D167-D173; METRICS.md: branch coverage, deliberate mistakes, failed-run report time, a note on its introduction; docs/resume_log.md: six entries; CLAUDE.md: `serve-down` takes no flag; docs/pending/ removed.
- Since the last status, merged: Activity fits a phone (#71), tests for unprotected code (#72), README claims (#75, #81), synthetic call text, test count and two-arm winner (#73), 30 s pipeline retry (#77), control tokens broken in prompts (#78), serve memory limit, refusal wording and emoji (#74), a link between serve pages (#76), a failed ingest names row and field (#79), consent changes stop running jobs (#80).
- Resolved: PR #67 awaiting merge; the "call ended" seed mismatch; the non-unit count; the two-arm winner without a caller; Activity hidden behind » on a phone; `LoadError.field` always None (backspace byte); the CLAUDE.md `serve-down` flag.

## Deviations from brief
- The brief lists 8 pending files; main held 10 (qt-consent-mid-run and qt-readme-facts merged later). All 10 were folded and deleted.
- The METRICS.md introduction note was reworded: not every row says who ran it. D168 says the Activity leaderboard does not yet keep joined emoji.

## Checks
- This session: make lint pass; make test 1485 passed, 1 skipped. Integration, warehouse and dbt tests not run (documentation only).
- Recorded by earlier sessions on the dev stack, not in METRICS.md: serve container limit 1073741824 bytes, 165.5MiB / 1GiB after loading the pages (#74); one `load_eligible` reload, 223 eligible of 464 messages: median 26.7 ms over 20 runs, min 24.8, max 34.9 (#80).

## Not verified
- No real phone or Safari (Chromium emulation only; Safari's toolbar can change the visible height). Real names, chat titles and sizes: open your own link after the redeploy.
- The failed-ingest line has not been seen in a real-data run (the next `make e2e` rebuilds the Airflow image). No tag or embed run with the real models since #80; reload time at real size unmeasured. Control tokens checked against the default model's tokenizer only.
- The dev build retagged the shared image `gcw-dashboard`; running real containers keep theirs, and serve-up rebuilds.

## Open issues and questions
- A chat title can be people's names (two-person or unnamed chat), shown whatever their consent: read the invite `chat` column before sending links.
- dashboard/serve_views/activity.py:81 member names still use `safe_text`, so joined emoji break there (open PR #82). src/gcwrapped/labeling/terminal.py:65 `page_text` still breaks tag-character flags. dashboard/serve.py: the page link is small text, reads as a label on a phone. /activity fits; an unknown path shows Streamlit's "Page not found" box.
- src/gcwrapped/serve/tunnel.py:114 a tailnet-only `tailscale serve` on 443 counts as Funnel off, so tunnel-up or -down would replace or remove it; a foreground `tailscale funnel` is not read. With an unreadable status go-dark can leave a Funnel up (D160): `tailscale funnel reset`.
- Serve: no rate limit; /_stcore/health and /_stcore/metrics public; pages can be framed; consent-prune leaves a revoked member's invite-file row until the next invite-links. docker-compose.yml `serve`: `mem_limit` alone allows as much swap again; uploads not tried against it.
- src/gcwrapped/tagging/runner.py:126 a tag of another sender's message made with revoked text in its context is kept. runner.py:131 and src/gcwrapped/retrieval/embed.py:124 a message deleted between check and insert stops the run; a rerun resumes.
- src/gcwrapped/tagging/prompt.py:68 `<tts_pad>`, `<tts_text_bos>`, `<tts_text_eod>`, `<tts_text_bos_single>` are not broken, though the default model reads each as one token: planning decides.
- README "Results at a glance" dbt row and the GitHub repo description state old counts: `make metrics` and a new row. A gcw_dev built before #73 keeps its old "call ended" rows beside the new ones.
- Never run by unit or integration tests: retrieval/commands.py:248, retrieval/client.py:84, tagging/evaluation.py:101, labeling/sampling.py:86, dashboard/queries.py:33, cli.py:377 onward (several commands); classifier encoder code needs the `encoder` group.
- answer-eval B and grading had different outcome counts (METRICS.md). CI tag-eval gate varies between runs. Altering enrich.message_embeddings needs analytics.ask_message_embeddings dropped first; Ask is down while dbt rebuilds. session_id gaps and reply times show others' timestamps (D125). gcw_ask can change its own settings and, until a serve-up, keeps PUBLIC rights in other databases. Swap often exceeds 256 MiB (restart WSL before eval-all, D126); never compare by hand after a failed eval-all. consent_priorities.csv is never pruned. No promote or re-ingest between grading sessions; a reworded question keeps its grade. A worst-case prompt would likely exceed 600 s.

## Suggested next session
None until the window ends; then record the usage rows in METRICS.md.
