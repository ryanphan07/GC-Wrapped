# Status
Last session: 2026-11-29 — Phase 4 Burst 3: serve mode with per-member links, built and tested on synthetic data (D154-D156)

## Phase & state
Phase 4 (D144): the classifier is done (D152). Go-live is built, not live: Ryan's phone check, the real go-live and the window are left.
S1a [x]  S1b [x: dropped, D151]  real run [x: fails (margin), D152]  record [x]  go-live: build [x]  phone check [ ]  live [ ]  window [ ]  usage recorded [ ]

## Done this session
- migrations/010_serve.sql, dbt/models/serve/, dbt/tests/serve_relations_are_consented.sql, dbt_project.yml: role gcw_serve, link/usage/window tables, serving views.
- src/gcwrapped/serve/, dashboard/serve.py, dashboard/serve_views/: token gate, one access function, links, usage summary, Tailscale wrapper, targets.
- docker-compose.yml (`serve` service), Makefile, cli.py, config.py, consent_prune.py, .env.example, CI e2e step; docs/golive.md, README, D154-D156.
- CLAUDE.md: go-live, commands; the "measurably worse" wording now carries D152's caveat (open issue resolved).

## Deviations from brief
- Member = (thread, display name); no cross-thread mapping exists, so one link per thread-member, not per person; a shared name carries its thread ID in the invite file. usage-summary counts and excludes the owner by display name (D156).
- Not met, not possible: PostgreSQL lets gcw_serve change its own settings and password (confirmed on gcw_dev). Each serve-up resets both.
- Denied by the auto mode classifier ([Undermining Oversight]): installing a headless browser (Playwright, in the scratchpad), wanted to see a link render in a real browser and list the page's requests. Not done another way.
- The session holds the token's hash, not the member id. No page element had message text to remove; serve pages drop the thread and member pickers. A request with no token counts as refused.
- Additions: own `serve` service and port; real data must set a non-default GCW_SERVE_PORT; serve-up generates gcw_serve's password and revokes PUBLIC CONNECT/TEMPORARY on every database of the cluster (gcw_reader, gcw_ask granted by name); two consent-prune lines; make down stops serve; test guard also checks GCW_INVITE_FILE.

## Checks (dev stack at 55b1415; lint and test again after the CI fix)
- CI on 55b1415 failed in lint-test only (mypy without Streamlit); fix attempt 1 (PR #65), also run locally without the dashboard group: 1326 passed, 3 skipped. make lint pass. make test 1326 passed, 1 skipped. make test-integration 382 passed, 7 skipped. make test-warehouse 34 passed, 1 skipped. make dbt-build PASS=265 ERROR=0. make metrics: 28 models, 219 data tests, 15 unit tests, 265 nodes; pytest 1326 unit + 423 non-unit.
- make go-live SYNTHETIC=1 TUNNEL=0, exit 0: "serve-up: ok / eligible members: 12 / active links before: 0 / links issued: 12 / active links missing from the invite file: 0 / links in the invite file: 12 / invite-links: ok / tunnel: skipped (TUNNEL=0) / serve: up / tunnel: tailscale CLI not found / links active: 12 / last usage event: none / go-live: ok"
- make go-dark: "links revoked: 12 / revoke-all: ok / tunnel: tailscale CLI not found / tunnel-down: ok / serve-down: ok / go-dark: ok". After serve-up again, the old link got the refusal page (AppTest inside the container; a link showed its card and Activity there before go-dark).
- make usage-summary SYNTHETIC=1, planted log: "links issued: 3 / active members, total: 3 / days 1-7: 2 / days 8-14: 2 / page loads, activity: 2 / wrapped: 3 / refused requests: 2 / usage-summary: ok" (labels shortened here).
- Serve container: token in no serve or db log line; websocket 101 for local and ts.net host/origin, 403 for a foreign host or origin; index.html has no external src/href.

## Not verified
- No real browser opened a page, so rendering and the browser's outbound requests are unchecked. No Tailscale: command syntax is from its docs; the `funnel status --json` shape is assumed (a mismatch fails tunnel-up closed); Funnel reaching a Docker port in WSL is untried.
- Nothing ran on real data. The real warehouse needs make real-ingest (new views) before go-live (PR block).

## Open issues and questions
- .claude/settings.json denies and CLAUDE.md's never-connect ports do not cover the real serve port (8602 in the PR block): Ryan to add.
- Serve: no rate limit; /_stcore/health and /_stcore/metrics are public; pages can be framed; consent-prune leaves a revoked member's invite-file row until the next invite-links.
- src/gcwrapped/classifier/verdict.py:61: two-arm winner has no two-arm caller. src/gcwrapped/metrics.py:39: non-unit count includes encoder tests only where installed. answer-eval B and grading had different outcome counts (METRICS.md). CI tag-eval gate varies between runs.
- A migration altering enrich.message_embeddings must drop analytics.ask_message_embeddings first; Ask is unavailable while dbt rebuilds. session_id gaps and reply times show others' timestamps (D125). gcw_ask can change its own settings and, until a serve-up, keeps PUBLIC rights in other databases.
- Swap often exceeds 256 MiB (restart WSL before eval-all, D126); after a failed eval-all do not compare by hand. consent_priorities.csv is never pruned. No promote or re-ingest between grading sessions; a reworded question keeps its grade. A worst-case prompt would likely exceed 600 s. tests/synthetic/instagram.py:297 "call ended" misses dbt/seeds/instagram_placeholder_patterns.csv:11.

## Suggested next session
None until the window ends; then a short session that records the usage rows in METRICS.md.
