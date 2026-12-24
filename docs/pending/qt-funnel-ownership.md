# Pending: the tunnel commands see everything on the public address (branch qt-funnel-ownership)

For a later session to fold into STATUS.md, decisions.md and resume_log.md.

## STATUS

### Done this session
- src/gcwrapped/serve/tunnel.py: reads the background serve config and every `Foreground` one; a tailnet-only serve or a raw TCP forward on 443 counts as something else; two refusal reasons reworded.
- tests/tailscale_stub.py: helpers for a foreground config and a raw TCP forward. tests/test_serve.py: the new cases.
- docs/golive.md: "Whose Funnel it is (D160)" and the `tunnel-up`, `tunnel-down` rows.
- Resolved open issue: tunnel.py counted a tailnet-only serve on 443 as Funnel off and did not read a foreground Funnel.

### Deviations from brief
- tests/test_tunnel_failures.py is unchanged: the new tests are all in tests/test_serve.py.
- `make up`, used to start the dev database, also started the dev dashboard and airflow containers; `make down` removed them.

### Checks (dev stack, 2026-12-23)
- make lint: pass.
- make test: 1515 passed, 1 skipped.
- make test-integration: 437 passed, 14 skipped (encoder group, llm and embed services not running).
- tunnel.py undone: 29 of the 133 tests in the two tunnel test files failed, the foreground `down` test and the tailnet-only ones among them.
- Not run: dbt-build, test-warehouse (no model changed).

### Not verified
- No real `tailscale` command ran. The config shapes come from the brief's reading of Tailscale's source and from the stub, not from a real status.
- What the real `funnel --https=443 off` does with only a foreground Funnel up, or with a tailnet-only serve of this env's port, is unobserved.

### Open issues
- The open issue about an unreadable status (go-dark can leave a Funnel up, D160) stands.

## Decisions

## D<n> — 2026-12-23 — Tunnel commands check everything served on the HTTPS address (amends D160)
Decision: the background serve config and every `Foreground` one are read as one list. A Funnel address in any of them counts as published. Anything on port 443 in any of them, public or tailnet-only, that is not a proxy to this env's port is someone else's, raw TCP forwards included; a tailnet-only serve of this env's own port is ours. A config of unreadable shape, nested ones included, is unreadable, never off. A foreground Funnel is reported, not stopped. Tailscale Services entries are ignored.
Alternative: keep ignoring foreground and tailnet-only configs; always run `tailscale funnel reset`.
Why: `tunnel-down` and `go-dark` could say the page was off while a foreground Funnel kept it public, and `tunnel-up` could replace a tailnet-only serve that `tunnel-down` would then delete. A reset would wipe other projects' serve settings.
Tradeoff: `go-live` and `tunnel-up` now refuse in cases where they used to take the address over, and a foreground Funnel has to be stopped by hand in its terminal.

## Resume log entry

## 2026-12-23 — qt-funnel-ownership
- **Built:** The tunnel commands report a failure when a terminal-run Funnel keeps the page public, and leave anything else served on the HTTPS address alone.
- **How:** Python, parsing `tailscale funnel status --json`; pytest with a fake `tailscale` executable.
- **Measured:** none
- **Unverified:** Behaviour against the real Tailscale CLI.
