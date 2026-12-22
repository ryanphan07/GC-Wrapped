# Pending documents: qt-test-gaps (PR #72)

Written in place of edits to STATUS.md, decisions.md, METRICS.md and resume_log.md, because several PRs are open at once. A later session folds these in and deletes this file.

## Decision entries (no D number)
None. No behavior, schema, interface or rule changed.

## STATUS.md sections

### Done this session
- Brief `.briefs/30-test-gaps.md`: tests only, PR #72.
- New: `tests/test_instagram_multifile.py`, `test_cli_dispatch.py`, `test_tunnel_failures.py`, `test_invite_file_failures.py`, `test_label_file_safety.py`, `test_serve_usage_failures.py`, `test_load_error_paths.py`, `test_database_name_guards.py`.
- `tests/test_redaction.py`: one test (a name shared by two members of another thread).
- 12 deliberate mistakes in a scratch copy: 10 caught by the existing tests, 2 not (message files read in text order; the duplicate counter restarting in each file). Both are caught now. The PR body has the table.

### Deviations from brief
- One read-only search was denied by the port deny rules (its pattern held the real stack's port numbers); the one test function was searched by name instead.
- Coverage ran through `uv run --with coverage==7.17.0` (throwaway environment outside the repo; no dependency added). "After" is the baseline data plus a run of the new tests and `test_redaction.py`.
- New test files instead of edits to existing ones, to avoid conflicts; one test appended to `test_redaction.py`.
- `test_cli_dispatch.py` replaces the command functions with recorders: the CLI's flag forwarding is what it tests.

### Checks (dev stack, 9ebb56c)
- make lint: pass. make test: 1424 passed, 1 skipped.
- make test-integration: 412 passed, 7 skipped, 1 xfailed.
- `make test` in a tracked-files copy with no `.env` and only the default group: 1424 passed, 4 skipped (run before the load test's xfail split, which touches only an integration test).
- Not run: dbt-build, test-warehouse, test-encoder (no source or model change).

### Not verified
- Nothing needs a real-data run.

### Open issues (add to the carried-forward list)
- src/gcwrapped/load.py:105 `_CONTEXT_COLUMN` holds a literal backspace byte (0x08) where `\b` was meant, so `LoadError.field` is always None. Strict xfail: `tests/test_load_error_paths.py::test_a_copy_error_names_the_column`. Fix: replace the byte and remove the xfail.
- Lines the unit and integration suites still never run: src/gcwrapped/retrieval/commands.py:248 (the window members behind a `retrieval-misses` count), src/gcwrapped/retrieval/client.py:84 (embed timeout and non-JSON answers), src/gcwrapped/tagging/evaluation.py:101 and src/gcwrapped/labeling/sampling.py:86 (temporary-file cleanup), src/gcwrapped/dashboard/queries.py:33 (warehouse tests only), src/gcwrapped/cli.py:377 onward (parse-check, migrate, last-run and ingest error lines, and dispatch of metrics, text-audit, label and a few other commands). classifier/encoder.py and fitcheck.py need the optional encoder group (CI job `encoder`).

### Suggested next session
Unchanged, plus the one-byte fix in load.py.

## METRICS.md rows (table under "## Pipeline")

| metric | value | date | how measured | commit |
|---|---|---|---|---|
| Branch coverage of src/gcwrapped, unit and integration suites, before the qt-test-gaps tests (synthetic data) | 94% total; lines missed 404 of 8027; branches missed 154 of 1582; 1765 passed, 7 skipped, 1 deselected | 2026-12-22 | coverage 7.17.0 with branch and subprocess measurement over pytest -m "not warehouse and not bench and not encoder", dev stack, run by Claude Code | c9484fc |
| Branch coverage of src/gcwrapped after the qt-test-gaps tests (synthetic data) | 95% total; lines missed 347 of 8027; branches missed 119 of 1582 | 2026-12-22 | the row above's data plus coverage of the new test files and tests/test_redaction.py, appended (no source file changed), run by Claude Code | 9ebb56c (PR #72) |
| Deliberate mistakes in 12 functions (parsing, dedup keys, consent, ranking, verdict rules, serve access) caught by a failing test | before 10 of 12; after 12 of 12 | 2026-12-22 | one mistake at a time in a scratch copy; a survivor was rerun against the whole unit and integration suite; after: the two survivors rerun with the new tests, run by Claude Code | 9ebb56c (PR #72) |

## resume_log.md entry

## 2026-12-22 — qt-test-gaps
**Built:** Tests for behavior that could break unnoticed (multi-file dedup, CLI delete flags, Funnel, invite and label file failures, load errors); they found one bug in the loader's error reporting, marked as a strict xfail.
**How:** Python, pytest, coverage.py branch coverage, hand-made mutation testing in a scratch copy, Postgres triggers to force server errors, Streamlit AppTest, a shell stub for the `tailscale` CLI.
**Measured:** METRICS.md rows of 2026-12-22: branch coverage before and after, deliberate mistakes caught.
**Unverified:** none
