# Pending documents: p4-b3-live-commands

Written in place of edits to STATUS.md, decisions.md, METRICS.md, resume_log.md, CLAUDE.md and docs/golive.md, because several PRs are open at once. A later session folds these in and deletes this file.

## Decision entries (no D number yet)

## D<n> — 2026-12-23 — serve-up builds before it changes the password; usage-summary reports the window (amends D154, D155)
Decision: `serve-up` (and so `go-live`) runs `compose build serve`, then starts the database, migrates and sets `gcw_serve` up, then runs `compose up -d --no-build --wait serve`. `usage-summary` prints `window start`, `window end` (UTC) and `window: open` or `window: over` before the D155 counts, which do not change. Open or over comes from the database's `now()`, the clock that also times every usage row. The summary still prints while the window is open.
Alternative: build after the password change (as before); build again at `up`; refuse the summary until the window ends.
Why: the running container keeps the old password and connects anew for every page load, so every page failed from the password change until the new container was up, which included the whole build, and stayed broken if the build failed. A second build after the change could fail on the network. Printing during the window lets Ryan check that counting works.
Tradeoff: the pages still fail while the new container starts. Another checkout that builds the shared `gcw-dashboard` image in the seconds between build and start would be what starts.

## docs/golive.md
Replace the `make usage-summary` table row with:

| `make usage-summary` | Prints `window start`, `window end` (both UTC), `window: open` or `window: over`, then the D155 counts. It prints while the window is open too; read the counts as final only once it says `over`. |

## CLAUDE.md
Replace the `make usage-summary` line with:

make usage-summary [SYNTHETIC=1]  # the usage window's start and end (UTC), open or over, then the D155 counts; refuses if GCW_OWNER_MEMBER is unset or unknown, or no window has started

## STATUS.md sections

### Done this session
- src/gcwrapped/serve/commands.py: `_serve_up` builds first and starts with `--no-build`; `usage-summary` prints the three window lines.
- src/gcwrapped/serve/usage.py: `read` returns `Read` (counts, start, end, over). cli.py: the `usage-summary` help text.
- tests/test_serve_integration.py: compose calls, the planted-log lines, a failed build, an open and an ended window.

### Deviations from brief
- cli.py's help text also said "nothing else" and was changed; the brief did not list it.
- The first `make serve-up SYNTHETIC=1`, before any change, ended `serve-up: failed at docker (DockerUnavailableError)`. `docker info` answered in under a second right after and the rerun passed; the cause was not confirmed.

### Checks (dev stack)
- make lint: pass. make test: 1490 passed, 1 skipped, 421.39 s.
- make test-integration: 449 passed, 14 skipped (embed and llm services not running, encoder group not installed), 565.91 s.
- make go-live SYNTHETIC=1 TUNNEL=0: go-live: ok. make go-dark SYNTHETIC=1: go-dark: ok, with `tunnel: skipped (another port)`.
- Outage across `make serve-up SYNTHETIC=1` with an image rebuild: see METRICS.md rows below.

### Not verified
- No run on the real stack. No real-data step in this PR.
- The dev builds retagged the shared image `gcw-dashboard`; running containers keep theirs, and serve-up rebuilds.

### Open issues (add to the carried-forward list)
- src/gcwrapped/serve/commands.py `_compose` runs `docker info` (30 s limit) before every compose call, including the `up` after the password change. If it fails there, the pages stay broken until `serve-up` is rerun. The same applies if `up` fails before replacing the container.

### Suggested next session
Unchanged.

## METRICS.md rows
| Date | SHA | Metric | Value |
|---|---|---|---|
| 2026-12-23 | 60745d4 | Page outage across one `serve-up` with an image rebuild, dev stack, before | 271.6 s (serve-up 316.5 s) |
| 2026-12-23 | e415d9c | The same, after | 22.2 s (serve-up 280.7 s) |

Method: `access.read` with an unknown hash, inside the dev `serve` container, started once a second; down from the first probe without `Refused` to the next with it. One run each, on a laptop also building other projects (load average about 8 to 11 around the second run; not recorded for the first). Probes were slower than once a second under load: the longest gap was 17.2 s before and 10.7 s after, so each figure is only that precise. The second run used the working tree later committed as e415d9c (plus the CLI help text, already in it).

## resume_log.md entry

## 2026-12-23 — p4-b3-live-commands
**Built:** A redeploy keeps the running pages working while the image builds, and `make usage-summary` prints the usage window's dates and whether it is over.
**How:** Python, Docker Compose build and up as separate steps, a Postgres role password rotated between them, the database clock for the window state; pytest integration tests with a faked compose.
**Measured:** 2026-12-23, page outage across one serve-up, before and after.
**Unverified:** no redeploy of the real stack
