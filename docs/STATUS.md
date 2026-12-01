# Status
Last session: 2026-12-01 — Phase 4 Burst 3, second fix-up on PR #67: Funnel ownership, db restart policy, serve port deny (D160)

## Phase & state
Phase 4 (D144): live on real data, no link sent (per the brief). PR #67 awaits merge and Ryan's redeploy.
S1a [x]  S1b [x: dropped, D151]  real run [x: fails (margin), D152]  record [x]  go-live: build [x]  phone check [x]  live [x: 2026-11-30, window restarts per D158]  pages trimmed [x]  links sent [ ]  window [ ]  usage recorded [ ]

## Done this session
- serve/tunnel.py, serve/commands.py: `up` and `down` act only on a Funnel that is off or points at this env's GCW_SERVE_PORT; go-live checks before anything starts; new fixed lines.
- tests/tailscale_stub.py (new), conftest.py, test_serve*.py, test_cli_errors.py: suite-wide failing `tailscale`, its tests, and the four status cases per tunnel target.
- docker-compose.yml: db restart: unless-stopped. .claude/settings.json and its test: deny for port 8602. CLAUDE.md, golive.md, README, D160, resume_log.md.
- Resolved: db restart policy; the 8602 deny and never-connect rules; tunnel-down and go-dark turning off another env's Funnel.

## Deviations from brief
- The brief said test_serve_down_and_go_dark_remove_the_container could reach the real CLI: its fixture already set PATH to an empty temp directory, so it could not. It now passes --synthetic.
- tunnel-up's rollback: a Funnel that shows another port after `funnel --bg` is now left (it was turned off; two tests changed). A status unreadable only after `--bg` is still turned off (D156): it was off or own just before.
- Ownership reads the public port 443 mapping only; a handler with no backend port counts as another port. `tunnel-down` skipping exits 0, so go-dark can end ok with that Funnel up.
- Beyond the brief: CLAUDE.md's tunnel and go-dark rows mention the rule.
- One read-only search was denied by the port deny rules (its pattern held those port numbers). README and CLAUDE.md were searched for tunnel wording instead.

## Checks (dev stack)
- make lint pass; make test 1359 passed, 1 skipped; make test-integration 405 passed, 7 skipped.
- make go-live SYNTHETIC=1 TUNNEL=0, with a failing stub `tailscale` first on PATH: "eligible members: 12 / active links before: 12 / links issued: 0 / active links missing from the invite file: 0 / links in the invite file: 12 / tunnel: skipped (TUNNEL=0) / serve: up / tunnel: unknown / links active: 12 / go-live: ok". The stub's only call: `funnel status --json`.
- docker inspect of the dev db (during test-integration's stack): restart policy "unless-stopped".
- Not run: dbt-build, test-warehouse (no model changed).

## Not verified
- Real data: real-ingest, reset-window, go-live (PR block). No tunnel target ran against a real Tailscale; no Docker restart was tried.
- `docker ps` listed no running container before the dev stack was started, so the real site did not appear to be up then: check with `make serve-status ENV_FILE=...`.
- New serve pages not seen in a browser or phone; a browser's outbound requests unchecked.

## Open issues and questions
- A chat title can be people's names (two-person or unnamed chat), shown whatever their consent: read the invite `chat` column before sending links.
- src/gcwrapped/serve/tunnel.py:114 a tailnet-only `tailscale serve` on 443 counts as Funnel off, so tunnel-up or -down would replace or remove it; a foreground `tailscale funnel` is not read. With an unreadable status go-dark can leave a Funnel up (D160): `tailscale funnel reset`.
- Serve: no rate limit; /_stcore/health and /_stcore/metrics public; pages can be framed; consent-prune leaves a revoked member's invite-file row until the next invite-links.
- src/gcwrapped/classifier/verdict.py:61 two-arm winner has no caller. src/gcwrapped/metrics.py:39 non-unit count includes encoder tests only where installed. answer-eval B and grading had different outcome counts (METRICS.md). CI tag-eval gate varies between runs.
- Altering enrich.message_embeddings needs analytics.ask_message_embeddings dropped first; Ask is down while dbt rebuilds. session_id gaps and reply times show others' timestamps (D125). gcw_ask can change its own settings and, until a serve-up, keeps PUBLIC rights in other databases. Swap often exceeds 256 MiB (restart WSL before eval-all, D126); never compare by hand after a failed eval-all. consent_priorities.csv is never pruned. No promote or re-ingest between grading sessions; a reworded question keeps its grade. A worst-case prompt would likely exceed 600 s. tests/synthetic/instagram.py:297 "call ended" misses dbt/seeds/instagram_placeholder_patterns.csv:11.

## Suggested next session
None until the window ends; then record the usage rows in METRICS.md.
