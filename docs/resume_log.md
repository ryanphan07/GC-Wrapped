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

## 2026-12-22 — qt-test-gaps
**Built:** Tests for behavior that could break unnoticed (multi-file dedup, CLI delete flags, Funnel, invite and label file failures, load errors); they found one bug in the loader's error reporting, marked as a strict xfail.
**How:** Python, pytest, coverage.py branch coverage, hand-made mutation testing in a scratch copy, Postgres triggers to force server errors, Streamlit AppTest, a shell stub for the `tailscale` CLI.
**Measured:** METRICS.md rows of 2026-12-22: branch coverage before and after, deliberate mistakes caught.
**Unverified:** none

## 2026-12-23 — p4-b3e-page-links
**Built:** Each serve-mode page shows a labeled link to the other, visible on a phone without opening the sidebar.
**How:** Python, Streamlit (`st.navigation`, `st.bottom`, `st.page_link`), pytest with Streamlit AppTest, headless Chromium through Playwright.
**Measured:** none
**Unverified:** A real phone; the redeploy on real data.

## 2026-12-23 — qt-fast-ingest-failure
**Built:** A pipeline run over a malformed export file reports its failure sooner; CI fails if that run takes too long.
**How:** Apache Airflow task `retry_delay`, pytest DAG tests inside the Airflow image, a `$SECONDS` timing check in GitHub Actions.
**Measured:** METRICS.md 2026-12-23, time for a failed pipeline run to report (SYNTHETIC, before and after).
**Unverified:** none

## 2026-12-23 — qt-prompt-control-tokens
**Built:** Chat text containing the listed model control tokens now reaches the tagging and answer prompts as plain text.
**How:** Python regular expression shared by both prompt builders; checked against the llama.cpp server's `/tokenize` endpoint.
**Measured:** none
**Unverified:** tokenizer check covers the default model only.

## 2026-12-23 — qt-ingest-error-detail
**Built:** A failed load names the error type, row number and column, and the guarded real-data runner now shows that line.
**How:** Python regex built from closed lists (psycopg and built-in exception classes, load columns); pytest, including a control-character check over tracked source files.
**Measured:** none
**Unverified:** The line in a real-data run.

## 2026-12-23 — qt-consent-mid-run
**Built:** Revoking consent now also stops a tagging or embedding run already in progress: nothing more of that sender is stored, and consent-prune leaves nothing behind.
**How:** Python, psycopg 3, Postgres table locks (ROW EXCLUSIVE against SHARE ROW EXCLUSIVE) with an eligibility check inside the storing transaction; pytest integration tests that change the ledger from a second connection during a model call and watch pg_locks and pg_stat_activity.
**Measured:** none
**Unverified:** none

## 2026-12-23 — qt-activity-emoji-names
**Built:** A member name with a joined emoji shows whole in the serve-mode Activity leaderboard.
**How:** Python, Streamlit, pytest with Streamlit AppTest against Postgres.
**Measured:** none
**Unverified:** A real browser; the redeploy on real data.

## 2026-12-23 — qt-hung-model-server
**Built:** A tagging, tag-eval or embedding run now stops after three timeouts in a row instead of waiting out every remaining request.
**How:** Python exception subclasses and a per-run consecutive-timeout counter; pytest tests against stub llama.cpp HTTP servers and a Postgres test database.
**Measured:** none
**Unverified:** behavior against a real hung llama.cpp server

## 2026-12-23 — qt-funnel-ownership
**Built:** The tunnel commands report a failure when a terminal-run Funnel keeps the page public, and leave anything else served on the HTTPS address alone.
**How:** Python, parsing `tailscale funnel status --json`; pytest with a fake `tailscale` executable.
**Measured:** none
**Unverified:** Behaviour against the real Tailscale CLI.

## 2026-12-23 — qt-serve-refuse-uploads
**Built:** The serve container refuses file uploads and is limited to its memory cap with no swap.
**How:** Streamlit `server.maxUploadSize=0`, Docker Compose `memswap_limit`, a pytest against Streamlit's real upload route with starlette's test client.
**Measured:** none
**Unverified:** The live site until the next redeploy.

## 2026-12-23 — qt-control-token-list
**Built:** Chat text and questions can no longer reach the tagging or answer model as any control token its file lists; CI checks the list against the CI model.
**How:** Python standard library GGUF header reader, a regular expression in the prompt builder, pytest, a GitHub Actions step; llama.cpp `/tokenize` for the local check.
**Measured:** none
**Unverified:** the 2B and reference models' token lists.

## 2026-12-23 — p4-b3-live-commands
**Built:** A redeploy keeps the running pages working while the image builds, and `make usage-summary` prints the usage window's dates and whether it is over.
**How:** Python, Docker Compose build and up as separate steps, a Postgres role password rotated between them, the database clock for the window state; pytest integration tests with a faked compose.
**Measured:** 2026-12-23, page outage across one serve-up, before and after.
**Unverified:** no redeploy of the real stack

## 2026-12-23 — p4-b3-session-ttl
**Built:** A serve-mode page survives a locked phone or an app switch: a disconnected session is kept up to 12 hours.
**How:** Streamlit server option set in docker compose; pytest; a throwaway websocket client speaking Streamlit's protobuf messages, run against two servers with and without the option.
**Measured:** METRICS.md 2026-12-23, serve container memory with 128 closed sessions
**Unverified:** A real phone; the live site until the next go-live.

## 2026-12-23 — p4-b3-honest-stats
**Built:** The Wrapped card states busiest day and hour separately and labels its totals as typed messages; the served daily chart shows days without messages as zero.
**How:** Python, pandas `resample`, Streamlit; pytest unit and integration tests on synthetic data.
**Measured:** none
**Unverified:** The pages on a real phone after the next `make go-live`.

## 2026-12-23 — qt-serve-page-title
**Built:** the dashboard image's first HTML is titled `GC Wrapped` and carries a `noindex, nofollow` robots tag.
**How:** Python, Docker build step, Streamlit's installed `index.html`, pytest.
**Measured:** none.
**Unverified:** the real serve image after the next redeploy.

## 2026-12-23 — p4-b3-invite-messages
**Built:** `make invite-links` also writes a ready-to-paste message for each invite link, keeping the owner's marks across reruns (synthetic data).
**How:** Python, psycopg 3, Postgres; atomic file replacement before the transaction commits; blocks matched to stored links by token sha256.
**Measured:** none
**Unverified:** no real-data run.

## 2026-12-23 — p4-b3-page-check
**Built:** `make go-live` refuses, and `make serve-status` reports, when the served pages cannot read their data or record a visit.
**How:** Python, psycopg 3 (LIMIT 0 reads, a rolled-back insert, connect and statement timeouts) run through `docker compose exec` as the serving role; pytest against Postgres.
**Measured:** none
**Unverified:** A real-data go-live.

## 2026-12-24 — p4-b3-still-charts
**Built:** The served Activity page's charts carry no pan or zoom binding.
**How:** Python, Streamlit `st.vega_lite_chart`, hand-written Vega-Lite specs, Streamlit AppTest.
**Measured:** none
**Unverified:** Touch behaviour and appearance on a real phone.

## 2026-12-24 — p4-b3-page-button
**Built:** the link between serve mode's Wrapped and Activity pages is a bordered full-width row with an arrow.
**How:** Python, Streamlit (`st.container`, `st.page_link`), pytest with Streamlit AppTest.
**Measured:** none
**Unverified:** how it looks and taps on a phone.

## 2026-12-24 — p4-b3e-keep-secret-in-url
**Built:** a served page reloads from its own address: the link's token stays in the query string and the page link carries it across pages.
**How:** Python, Streamlit (`st.query_params`, `st.session_state`, `st.page_link`), pytest with Streamlit AppTest.
**Measured:** none
**Unverified:** refresh and "Open in Safari" on a real phone.

## 2026-12-24 — p4-b3f-serve-full-consent-only
**Built:** Serve mode's pages count only senders who consented to sharing, including the share on each Wrapped card.
**How:** dbt SQL views (a window function for the share), a dbt data test against the consent ledger, pytest integration tests on Postgres.
**Measured:** none
**Unverified:** the real warehouse rebuild and the live pages.

## 2026-12-24 — p4-b3-redeploy-command
**Built:** One command redeploys serve mode: it checks every precondition, runs consent coverage, ingest, window reset and go-live in order, and on a failure says what is public and how to continue.
**How:** Python (subprocess, contextlib stdout redirection, regex line allowlist), git, Docker Compose, a stub `tailscale` in pytest, a GitHub Actions step on the synthetic stack.
**Measured:** none
**Unverified:** The real-data run, with the Tailscale tunnel on.

## 2026-12-24 — p4-b3-usage-record
**Built:** One command turns the finished usage window's counts into a pull request against the metrics file and the README.
**How:** Python (subprocess, git worktree, gh CLI), fixed sentence templates, pytest with a local bare git repository and a stand-in `gh`.
**Measured:** none
**Unverified:** The real-data run, including the real push and pull request.

## 2026-12-24 — p4-b3-readme-final
**Built:** The README pictures can be retaken with one script, and a test checks that every relative link, anchor and repo path in the README exists.
**How:** Python, Playwright (Chromium), pytest.
**Measured:** METRICS.md 2026-12-24: the dbt count rows and pytest tests collected.
**Unverified:** none

## 2026-12-24 — p4-b3g-purge-member
**Built:** `make purge-member` deletes one person's messages, reactions and derived rows, and later ingests and consent loads cannot bring them back.
**How:** Python, psycopg, a Postgres migration, jsonb rewriting and one transaction rolled back for the dry run.
**Measured:** none
**Unverified:** no real-data run.
