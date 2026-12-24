# Pending: go-live and serve-status check the pages (branch p4-b3-page-check)

For a later session to fold into STATUS.md, decisions.md, resume_log.md, docs/golive.md and CLAUDE.md.

## STATUS

### Done this session
- serve/access.py `check`: `LIMIT 0` on `serve_links` and every scoped view, plus a usage insert rolled back; 10 s connect and statement timeouts.
- serve/check.py (new): run inside the serve container, prints `ok` or `failed`.
- serve/commands.py: `serve-up` (so `go-live`) refuses unless the word is `ok`; `serve-status` ends with `pages: ok|failed|unknown|down`. cli.py: help text.
- tests/test_serve_page_check.py (new); tests/test_serve_integration.py: the fake answers `exec` with the real check, one new expected line.

### Deviations from brief
- One test beyond the list: a database that hangs (a locked usage table, timeout shortened) is `failed`.

### Checks (dev stack, synthetic data, 2026-12-23)
- make lint: pass. make test: 1568 passed, 1 skipped. make test-integration: 466 passed, 40 skipped (encoder group, llm and embed services not running).
- dbt tests not run (no dbt change). The real-container check is CI's "Serve mode" step; no local `go-live` was run.

### Not verified
- No run against real data. The next `make go-live` runs the check; `make serve-status` shows it afterwards.

### Open issues
- src/gcwrapped/serve/commands.py:271 `go-live`'s closing status runs the check again and only prints it: views that break between `serve-up` and that line show `pages: failed` above `go-live: ok`, with the window started.
- A refused `serve-up` or `go-live` leaves the new container running and a Funnel that was already up as it was.
- The check proves the views exist and may be read, not that their rows render.
- Each check uses up one usage id (the rolled-back insert); no row stays and no count reads ids.

## Decisions

### go-live and serve-status check that the pages can load and be counted
The container's health check never touches the database, so missing views (a dbt test failing after `drop ... cascade`) or a missing insert grant left every line looking fine. The check runs inside the `serve` container as `gcw_serve` with its own password, the path a page load takes; it reads no row and rolls its insert back. `serve-up` refuses unless it says `ok`, so `go-live` stops before the tunnel and the usage window. `serve-status` reports `unknown`, not `failed`, when the container gives no such word (an image built before the check), and still exits 0. It runs only when a target is run: no alert, no retry, no check from the internet.

## Texts for docs/golive.md

`serve-up` row:
| `make serve-up` | Starts the db and the serve container on 127.0.0.1, applies migrations and sets up `gcw_serve` with a new password, then checks inside the container that the pages can read their data and record a visit; refused if not. Needs a built warehouse. |

`serve-status` row:
| `make serve-status` | Says whether serve and the tunnel are up, how many links work, when the last usage row was written and whether the pages can read their data and record a visit (`pages: ok`, `failed`, `unknown` or `down`). |

`go-live` row:
| `make go-live` | `serve-up`, `invite-links`, `tunnel-up`, `serve-status`; the first success starts the usage window. Stops before the tunnel and the window if the page check in `serve-up` does not pass. `SYNTHETIC=1 TUNNEL=0` runs on this machine only and changes nothing in Tailscale. |

One new sentence:
After any `make dbt-build` while links are live, run `make serve-status` and read the `pages` line.

## Texts for CLAUDE.md (Commands)
- `make serve-up [SYNTHETIC=1]`: add "; refused unless the pages, checked inside the container, can read their data and record a visit".
- `make serve-down / serve-status`: after "last usage time" add ", pages ok / failed / unknown / down".
- `make go-live`: add "; a failed page check stops it before the tunnel and the window".

## Resume log

## 2026-12-23 — p4-b3-page-check
**Built:** `make go-live` refuses, and `make serve-status` reports, when the served pages cannot read their data or record a visit.
**How:** Python, psycopg 3 (LIMIT 0 reads, a rolled-back insert, connect and statement timeouts) run through `docker compose exec` as the serving role; pytest against Postgres.
**Measured:** none
**Unverified:** A real-data go-live.
