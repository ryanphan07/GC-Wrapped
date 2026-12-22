# Status
Last session: 2026-12-22 — P4-B3c: serve pages driven in headless Chromium on synthetic data; Activity fixed for phones (D166)

## Phase & state
Phase 4 (D144): live on real data, no link sent (per the brief). This PR awaits merge and Ryan's redeploy.
S1a [x]  S1b [x: dropped, D151]  real run [x: fails (margin), D152]  record [x]  go-live: build [x]  phone check [x]  live [x: 2026-11-30, window restarts per D158]  pages trimmed [x]  browser check [x]  links sent [ ]  window [ ]  usage recorded [ ]

## Done this session
- dashboard/serve_views/activity.py: leaderboard as one wrapping card per member, below the charts; messages per month past 90 days; plain axis labels (D166).
- tests/test_serve_pages_integration.py: cards, the 90/91-day switch with empty months, updated layout. docs: D166, resume_log.md.
- Seen at 390x844 and 1280x800, light and dark (synthetic): Wrapped fits, readable. Activity fits after the fix; before, the table was cut off at 390. No link, wrong token, revoked link: the one refusal page, no error text. No sideways page scroll anywhere.
- Also seen at 390: direct /activity fits; an unknown path shows Streamlit's "Page not found" box over Wrapped (left as is). A swipe starting on a chart scrolls the page.
- Large made-up rows (31 long names, about 3 years) through activity.py, no network: daily chart unreadable and table cut off before; months and cards read at 390 and 1280.
- Requests: only localhost:8501 (http and websocket), the serve origin; nothing else. Resolved: new serve pages and outbound requests unchecked.

## Deviations from brief
- Screenshots used a link for one synthetic member; the browser ran in the official Playwright image in the dev serve container's network namespace (its allowed hosts are localhost), its library pip-installed under /tmp.
- `make sync`, `make synth`, `make dbt-build` ran first. The old invite file was gone from /tmp, so synthetic links were revoked and reissued. A failing stub `tailscale` was first on PATH (only `funnel status --json` calls).

## Checks (dev stack)
- make lint pass; make test 1360 passed, 1 skipped; make test-integration 408 passed, 7 skipped; dbt build PASS=265 ERROR=0.

## Not verified
- No real phone or Safari (Chromium with iPhone and Android identities only). Real names, chat titles and sizes: open your own link after the redeploy.
- The dev build retagged the shared image `gcw-dashboard`; running real containers keep theirs, and serve-up rebuilds.

## Open issues and questions
- On a phone, Activity is reached only through the unlabeled » button at top left: consider saying so in the DM.
- A chat title can be people's names (two-person or unnamed chat), shown whatever their consent: read the invite `chat` column before sending links.
- src/gcwrapped/serve/tunnel.py:114 a tailnet-only `tailscale serve` on 443 counts as Funnel off, so tunnel-up or -down would replace or remove it; a foreground `tailscale funnel` is not read. With an unreadable status go-dark can leave a Funnel up (D160): `tailscale funnel reset`.
- Serve: no rate limit; /_stcore/health and /_stcore/metrics public; pages can be framed; consent-prune leaves a revoked member's invite-file row until the next invite-links.
- src/gcwrapped/classifier/verdict.py:61 two-arm winner has no caller. src/gcwrapped/metrics.py:39 non-unit count includes encoder tests only where installed. answer-eval B and grading had different outcome counts (METRICS.md). CI tag-eval gate varies between runs.
- Altering enrich.message_embeddings needs analytics.ask_message_embeddings dropped first; Ask is down while dbt rebuilds. session_id gaps and reply times show others' timestamps (D125). gcw_ask can change its own settings and, until a serve-up, keeps PUBLIC rights in other databases. Swap often exceeds 256 MiB (restart WSL before eval-all, D126); never compare by hand after a failed eval-all. consent_priorities.csv is never pruned. No promote or re-ingest between grading sessions; a reworded question keeps its grade. A worst-case prompt would likely exceed 600 s. tests/synthetic/instagram.py:297 "call ended" misses dbt/seeds/instagram_placeholder_patterns.csv:11.

## Suggested next session
None until the window ends; then record the usage rows in METRICS.md.
