# Pending: a phone that was locked keeps its page (branch p4-b3-session-ttl)

For a later session to fold into STATUS.md, decisions.md, METRICS.md and resume_log.md.

## STATUS

### Done this session
- docker-compose.yml, `serve` only: `--server.disconnectedSessionTTL=43200`, one comment sentence.
- tests/test_serve_session_ttl.py: the flag is on `serve` only; the installed Streamlit has the integer option.

### Deviations from brief
- The throwaway check ran `dashboard/serve.py` on the host with the flags read from docker-compose.yml, not in a container (the brief does not say which).
- "Open and close 128 sessions" was sequential: one open session at a time.

### Checks (dev stack, synthetic data, 2026-12-23)
- make lint: pass. make test: 1567 passed, 1 skipped. make test-integration: 450 passed, 40 skipped (encoder group, llm and embed services not running).
- `docker compose --env-file .env --profile serve config` shows the flag once.

### Not verified
- No real phone or Safari: the check used a websocket client that sends the old session id.
- The live site: the flag reaches it with the next `make go-live`.

### Open issues
- A browser refresh still gives the refusal page: the token stays off the address bar. Whether to change that is Ryan's choice.
- At most 128 disconnected sessions are kept (Streamlit's fixed cap), so enough later sessions can push out a friend's before 12 hours. Strangers' refused visits are sessions too, and there is no rate limit.
- A container restart or redeploy still drops every session.

## Decisions

### The public serve app keeps a disconnected session for 12 hours
`--server.disconnectedSessionTTL=43200` on the `serve` service only (Streamlit's default is 120 s). A locked phone or an app switch lost the session, and with the token off the address bar the next tap got the refusal page. 12 hours lets a link opened at midday work in the evening. The 128-session cap bounds memory, so a shorter time would not lower the worst case. It is not in `.streamlit/config.toml`: the local dashboard's Ask sessions hold question text and must not be kept longer. A kept session is not kept access: every page load looks the link up again. The token stays off the address bar, so a refresh is still refused.

## METRICS
Row to add: 2026-12-23, feddb90 (PR branch), synthetic data, dev `serve` container, `docker stats --no-stream`: 70.3MiB of 1GiB before any session; 84.46MiB after 128 sessions opened and closed one at a time; 83.77MiB 135 s later.

## Resume log

## 2026-12-23 — p4-b3-session-ttl
**Built:** A serve-mode page survives a locked phone or an app switch: a disconnected session is kept up to 12 hours.
**How:** Streamlit server option set in docker compose; pytest; a throwaway websocket client speaking Streamlit's protobuf messages, run against two servers with and without the option.
**Measured:** METRICS.md 2026-12-23, serve container memory with 128 closed sessions
**Unverified:** A real phone; the live site until the next go-live.
