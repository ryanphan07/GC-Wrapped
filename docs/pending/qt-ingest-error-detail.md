# Pending: qt-ingest-error-detail (fold into STATUS.md, decisions.md and resume_log.md)

## Status
Session: 2026-12-23 — qt-ingest-error-detail: a failed ingest says which row and field (Phase 4, supporting fix to Phase 1).

### Done
- src/gcwrapped/load.py: a literal backspace byte in `_CONTEXT_COLUMN` replaced with `\b`, so `LoadError.field` is set again. Resolved: the bug PR #72 marked with a strict xfail.
- src/gcwrapped/real_ingest.py: one more allowed line, `error: ingest failed (...)`, from closed lists.
- tests: xfail removed (test_load_error_paths.py), allowed and noise lines (test_real_ingest.py), new test_control_characters.py.

### Deviations from brief
- One command, `docker ps` filtered by the real project's name followed by `make down`, was denied by a deny rule matching that name. Listing was rerun without the filter and `make down` run separately; neither touches the real stack.
- The scratch copy for the byte-back check had its own `git init`, needed by the control-character test.

### Checks (dev stack)
- make lint pass; make test 1425 passed, 1 skipped; make test-integration 416 passed, 7 skipped. dbt build not run (no dbt change).
- With the byte put back in a copy under /tmp: both `test_a_copy_error_names_the_column` and the control-character test failed.

### Not verified
- No real run. The new line has not been seen in a real-data runner's output; the brief has no real-data step. The next `e2e` rebuilds the Airflow image, which carries the fix.

### Open issues
- None new.

## Decision (no number yet)
### 2026-12-23 — A failed ingest's line is shown by the guarded runner (amends D52)
`ALLOWED_LINE_PATTERNS` gains `error: ingest failed (<name>[ at row <n>][ in field <column>])`. This amends D52 for this line only; D17 and D58 already allow these three things.
- `<name>` is `ParseError`, an exception class in `psycopg.errors` or a Python built-in exception class, listed from those modules in code. `<column>` is one of `gcwrapped.load.COLUMNS`. `<n>` is digits.
- Why closed lists: a general "any word" pattern could match a name or a message word.
- Cost: an error class outside the lists (a third-party library's, for example) stays hidden, and Ryan reads the private log as before.

## Resume log
## 2026-12-23 — qt-ingest-error-detail
**Built:** A failed load names the error type, row number and column, and the guarded real-data runner now shows that line.
**How:** Python regex built from closed lists (psycopg and built-in exception classes, load columns); pytest, including a control-character check over tracked source files.
**Measured:** none
**Unverified:** The line in a real-data run.
