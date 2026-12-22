# Resume log

Append-only; the rules are in CLAUDE.md, "Resume log".

## 2026-12-01 — serve-trim-pages-window-reset
**Built:** Serve-mode pages show the chat's name and no captions; the invite file gained a chat column and an older file is upgraded with the same links; `make reset-window` restarts the usage window only while no member has used a link.
**How:** Python, psycopg 3, Streamlit (AppTest), a dbt view and data test on Postgres, Docker Compose, pytest.
**Measured:** none
**Unverified:** Ryan's real `make real-ingest`, `make reset-window` and `make go-live`; how the pages look in a real browser or on a phone.

## 2026-12-01 — serve-trim-pages-window-reset (tunnel ownership)
**Built:** The tunnel targets change a Tailscale Funnel only when it is off or points at their env file's serve port; the test suite fails any test that runs `tailscale` without a stub; the db service restarts with Docker.
**How:** Python, subprocess over the `tailscale` CLI's JSON status, pytest fixtures and pytester, a shell stub on PATH, Docker Compose restart policy, Postgres.
**Measured:** none
**Unverified:** Ryan's real `make real-ingest`, `make reset-window` and `make go-live`; the tunnel targets against a real Tailscale; a Docker restart.

## 2026-12-22 — p4-b3c-serve-browser-check
**Built:** The member Activity page fits a phone: per-member cards instead of a cut-off table, and monthly bars for long chats.
**How:** Python, Streamlit, pandas; headless Chromium through Playwright's Docker image at phone and desktop sizes, with request logging; AppTest integration tests.
**Measured:** none
**Unverified:** a real phone and Safari; the pages with real names and sizes.

