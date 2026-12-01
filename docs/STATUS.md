# Status
Last session: 2026-12-01 — Phase 4 Burst 3 fix: trimmed serve pages, chat name, one-time window reset (D157-D159), serve restart policy

## Phase & state
Phase 4 (D144): live on real data, no link sent (per the brief). This change awaits merge and Ryan's redeploy.
S1a [x]  S1b [x: dropped, D151]  real run [x: fails (margin), D152]  record [x]  go-live: build [x]  phone check [x]  live [x: 2026-11-30, window restarts per D158]  pages trimmed [x]  links sent [ ]  window [ ]  usage recorded [ ]

## Done this session
- dbt serve_thread (+ _serve.yml, serve consent test): thread_title from the newest counted message; must belong to a counted message of that thread.
- dashboard/serve_views/, serve/session.py: no captions or opt-out line; chat name under each page title.
- serve/links.py: invite file gains `chat`; the old three-column file is upgraded with the same links. serve/usage.py, commands.py, cli.py, Makefile: `make reset-window`.
- docker-compose.yml: serve has restart: unless-stopped. Tests for all of the above; golive.md, README, CLAUDE.md, D157-D159, docs/resume_log.md (new).
- Resolved: real rendering and Funnel to the Docker port (Ryan's phone check and go-live, per the brief).

## Deviations from brief
- Chat name is plain st.text, not a heading element: every Streamlit heading parses Markdown (D159). Looks like body text. Ingest unchanged: raw.messages already stores the title, encoding fixed. D157/D158 headers got a date; resume_log.md did not exist.
- This machine now has the Tailscale CLI and go-live asks it for status even with TUNNEL=0: dev runs had a failing stub `tailscale` first on PATH ("tunnel: unknown"); go-dark not run. Leftover synthetic serve.usage rows on gcw_dev deleted.
- The second task asked to push to this branch and PR; neither existed yet, so both were created at the end.
- Outside the brief, at Ryan's request: read skill names, counts and dates from ~/.claude and ~/.claude.json; proposed turning unused skills off. Not applied (awaiting approval).

## Checks (dev stack)
- make lint pass; make test 1332 passed, 1 skipped. make test-integration 401 passed, 7 skipped. make dbt-build PASS=265 ERROR=0; make test-warehouse 35 passed, 1 skipped (both before the compose change).
- An earlier integration run had 2 failures in test_serve_pages_integration under high load average; that file then passed alone (24) and the full rerun passed. Cause not confirmed (log was truncated).
- go-live SYNTHETIC=1 TUNNEL=0 on an old-format file: "eligible members: 12 / active links before: 12 / links issued: 0 / active links missing from the invite file: 0 / links in the invite file: 12 / go-live: ok"; same ids and links, now with a chat column. Then reset-window (owner and refused rows): "usage rows of members: 0 / window: reset / reset-window: ok"; rerun "window: not started". Next go-live set a new start; a second one kept it.
- With a planted member row: "usage rows of members: 1 / reset-window: refused: a member has already used a link, so the window stays"; start unchanged.
- In the dev serve container: Wrapped and Activity showed the chat name, 0 captions; refusal page is title plus one sentence. Restart policy "unless-stopped"; after serve-down, 0 serve containers.

## Not verified
- Real data: real-ingest (view changed), reset-window, go-live (PR block). No Docker restart was tried. New pages not seen in a browser or phone; a browser's outbound requests unchecked.

## Open issues and questions
- db has no restart policy: after a Docker restart the serve pages say they could not be loaded until db is started. Add the same policy to db?
- A chat title can be people's names (two-person or unnamed chat), shown whatever their consent: read the invite `chat` column before sending links. tunnel-down and go-dark, SYNTHETIC=1 included, turn off this machine's real Funnel.
- .claude/settings.json denies and CLAUDE.md's never-connect ports do not cover the real serve port (8602): Ryan to add. Serve: no rate limit; /_stcore/health and /_stcore/metrics public; pages can be framed; consent-prune leaves a revoked member's invite-file row until the next invite-links.
- src/gcwrapped/classifier/verdict.py:61 two-arm winner has no caller. src/gcwrapped/metrics.py:39 non-unit count includes encoder tests only where installed. answer-eval B and grading had different outcome counts (METRICS.md). CI tag-eval gate varies between runs.
- Altering enrich.message_embeddings needs analytics.ask_message_embeddings dropped first; Ask is down while dbt rebuilds. session_id gaps and reply times show others' timestamps (D125). gcw_ask can change its own settings and, until a serve-up, keeps PUBLIC rights in other databases. Swap often exceeds 256 MiB (restart WSL before eval-all, D126); never compare by hand after a failed eval-all. consent_priorities.csv is never pruned. No promote or re-ingest between grading sessions; a reworded question keeps its grade. A worst-case prompt would likely exceed 600 s. tests/synthetic/instagram.py:297 "call ended" misses dbt/seeds/instagram_placeholder_patterns.csv:11.

## Suggested next session
None until the window ends; then record the usage rows in METRICS.md.
