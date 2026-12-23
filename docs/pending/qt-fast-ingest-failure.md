# Pending entries: qt-fast-ingest-failure (PR #77)

A later session folds these into the shared documents.

## METRICS.md — row for "## Pipeline"

| metric | value | date | how measured | commit |
|---|---|---|---|---|
| SYNTHETIC: time for a failed pipeline run to report (CI step "third run, an allowlisted thread with a malformed message file"), before and after `retry_delay` went from Airflow 3.3.2's default 300 s to 30 s; synthetic sentinel landing, GitHub-hosted ubuntu-latest runner, one run each | before: 327 s (step times; `pipeline seconds: 326.75`; run 51123809460, ebe0136); after: 63 s (`third run seconds: 63`; `pipeline seconds: 61.73`; run 51349090386, a194b1c) | 2026-12-23 | CI job `real-ingest-synthetic`, pull_request runs: step timestamps (before), `$SECONDS` around the command (after) | ebe0136 (PR #67) (before); a194b1c (PR #77) (after) |

## docs/decisions.md — entry, not yet numbered

## D<n> — 2026-12-23 — A failed pipeline task is retried once, after 30 seconds
Decision: every task in `gcw_pipeline` keeps one retry, with `retry_delay` 30 s instead of Airflow's default of 5 minutes. CI fails the malformed-file run at 200 s or more.
Alternative: no retries; or sorting errors into permanent and temporary ones.
Why: a malformed file fails the same way both times, so the wait gained nothing. No retries would give up the second try for a short outage such as `dbt deps` failing to download. The tasks are shell commands, so sorting errors needs an exit-code scheme for a gain of about 30 s.
Tradeoff: an outage longer than 30 s now fails that day's run. The next run re-ingests the whole landing folder and inserts only what is missing, so no data is lost.

## docs/resume_log.md — entry

## 2026-12-23 — qt-fast-ingest-failure
**Built:** A pipeline run over a malformed export file reports its failure sooner; CI fails if that run takes too long.
**How:** Apache Airflow task `retry_delay`, pytest DAG tests inside the Airflow image, a `$SECONDS` timing check in GitHub Actions.
**Measured:** METRICS.md 2026-12-23, time for a failed pipeline run to report (SYNTHETIC, before and after).
**Unverified:** none

## docs/STATUS.md — this session

- Done: `airflow/dags/gcw_pipeline.py` (`RETRY_DELAY`), `airflow/tests/test_gcw_pipeline_dag.py` (delay asserted per task), `.github/workflows/ci.yml` (third run timed, limit 200 s).
- Cause confirmed: nothing under `airflow/` set `retry_delay`; the built image reports Airflow 3.3.2 with a 300 s default; the CI log of run 51123809460 is silent for about 301 s between the two ingest attempts (the retry itself is not logged on the terminal).
- Deviations from brief: the session-end documents are in this file, as the brief asked.
- Checks: `make lint` pass; `make test` 1360 passed, 1 skipped; DAG tests in the image 6 passed; CI green on a194b1c (PR #77).
- Not run locally: integration, warehouse and dbt tests (no code under `src/` or `dbt/` changed); CI ran its own jobs.
- Not verified: nothing for Ryan to run.
- Open issues: none new.
