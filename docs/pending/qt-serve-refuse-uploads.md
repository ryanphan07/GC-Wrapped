# Pending: the public serve container refuses every upload (branch qt-serve-refuse-uploads)

For a later session to fold into STATUS.md, decisions.md, golive.md and resume_log.md.

## STATUS

### Done this session
- docker-compose.yml, `serve` only: `--server.maxUploadSize=0` (was 1), `memswap_limit: 1g`, comment updated.
- tests/test_serve_upload_limit.py: compose lines, and Streamlit's real upload route at the shipped limit.
- Resolved: "docker-compose.yml `serve`: `mem_limit` alone allows as much swap again; uploads not tried against it."

### Deviations from brief
- The test turns Streamlit's XSRF check off (and restores it): a stranger gets a token with the page, so it stops no upload.
- The first run was cut off during `make serve-up` (Claude Code shut down); it was rerun on resume.

### Checks (dev stack, 2026-12-23)
- make lint: pass. make test: 1486 passed, 1 skipped.
- make test-integration: 440 passed, 14 skipped (encoder group, llm and embed services not running).
- dbt-build: PASS=265, ERROR=0.
- `docker inspect gc-wrapped-serve-1`: Memory 1073741824, MemorySwap 1073741824, health healthy, restart unless-stopped, command holds `--server.maxUploadSize=0`.
- With the flag set back to 1, both refusal cases of the new test failed (204, not 413).

### Not verified
- The running live site: the change reaches it only with Ryan's next redeploy (`make go-live`).
- No upload was sent to the dev container itself; the route is tested in process.
- The dev build retagged the shared image `gcw-dashboard`; serve-up rebuilds it.

## Decisions

### The public serve container refuses every upload and gets no swap (amends D168)
`--server.maxUploadSize=0` makes Streamlit's upload route answer 413 for any file holding a byte; an empty file is still accepted and holds none. No page uploads. A reverse proxy could remove the route but is one more thing to run. `memswap_limit` equals `mem_limit`, so at 1g Docker ends the container, which the restart policy brings back, instead of swapping. Session and request counts stay unlimited.

## golive.md, threat model (one line to add)
- **Uploads:** the serve app refuses every file (upload limit 0) and its container has 1 GB of memory and no swap, so a stranger cannot store files on the laptop; a flood of sessions or requests is still not limited. (Live only from the next redeploy.)

## Resume log entry
## 2026-12-23 — qt-serve-refuse-uploads
**Built:** The serve container refuses file uploads and is limited to its memory cap with no swap.
**How:** Streamlit `server.maxUploadSize=0`, Docker Compose `memswap_limit`, a pytest against Streamlit's real upload route with starlette's test client.
**Measured:** none
**Unverified:** The live site until the next redeploy.
