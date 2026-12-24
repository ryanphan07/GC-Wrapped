# Pending: go-live and serve-status print the usage window (branch p4-b3-window-state)

For a later session to fold into STATUS.md, decisions.md, docs/golive.md, CLAUDE.md and resume_log.md.

## STATUS

### Done this session
- serve/usage.py: `Window`, `_window` and `window(url)`; `read` uses the same helper.
- serve/commands.py: `serve-status` (and so `go-live`) prints the window before `pages:`; `go-live` into an ended window says page loads are not counted, exit 0. cli.py: help text.
- tests/test_serve_integration.py: four new tests, the go-live line list updated.

### Deviations from brief
- CI was not watched (the launch prompt said not to, over the brief's last section).

### Checks (dev stack, synthetic data, 2026-12-24)
- See the PR body.

### Not verified
- No run against real data. The next `make go-live` or `make serve-status` shows the real window.

### Open issues
- None new. If the window read fails inside `go-live`, it prints `window: unknown`, no warning, and `go-live: ok`.

## Decisions

### go-live and serve-status print the usage window (amends D155 and D158)
`make go-live` and `make serve-status` print `window start`, `window end` and `window: open` or `over`, `window: not started` with no stored start, and `window: unknown` if the read fails. `go-live` into an ended window adds one line saying page loads are not counted, then succeeds. Dates and state come from the helper `usage-summary` uses: the end computed in UTC, the state from the database's clock. `GCW_OWNER_MEMBER` is not used, since the dates do not depend on it.
Alternative: `go-live` refuses once the window is over.
Why: links sent into an ended window are never counted, and after a member loads one `reset-window` refuses for good (D158). A redeploy after a real window that keeps the site up is legitimate, and refusing it would push towards a reset.
Tradeoff: nothing stops the links being sent; the owner still has to read the line.

## Texts for docs/golive.md

`serve-status` row:
| `make serve-status` | Says whether serve and the tunnel are up, how many links work, when the last usage row was written, the usage window (`window start`, `window end`, `window: open` or `over`; `not started`; `unknown` if it cannot be read) and whether the pages can read their data and record a visit (`pages: ok`, `failed`, `unknown` or `down`). |

`go-live` row:
| `make go-live` | `serve-up`, `invite-links`, `tunnel-up`, `serve-status`; the first success starts the usage window. A later one leaves it, and says so if it is over: page loads are then not counted (`make reset-window`, then `go-live`, if no link has been used). Stops before the tunnel and the window if the page check in `serve-up` does not pass. `SYNTHETIC=1 TUNNEL=0` runs on this machine only and changes nothing in Tailscale. |

## Texts for CLAUDE.md (Commands)
- `make serve-down / serve-status [SYNTHETIC=1]  # stop the serve container / serve and tunnel up or down, working links, last usage time, the usage window's start, end and state, pages ok / failed / unknown / down; fixed lines (serve-down takes no flag)`
- `make go-live [SYNTHETIC=1] [TUNNEL=0]  # serve-up, invite-links, tunnel-up, serve-status; the first success, or the first after reset-window, starts the D155 usage window; into an ended window it succeeds and says page loads are not counted; a failed page check stops it before the tunnel and the window; TUNNEL=0 needs SYNTHETIC=1`

## Resume log

None: a small change to command output.
