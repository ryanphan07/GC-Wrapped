# Pending documents: qt-hung-model-server

Written in place of edits to STATUS.md, decisions.md, METRICS.md and resume_log.md, because several PRs are open at once. A later session folds these in and deletes this file.

## Decision entries (no D number yet)

## D<n> — 2026-12-23 — Three timeouts in a row stop a tag, tag-eval or embed run (extends D89, D102, D103)
Decision: `make tag`, `make tag-eval` and `make embed` count requests that timed out in a row, over one run, and raise `ServerNotResponding` at 3 (`MAX_CONSECUTIVE_TIMEOUTS`, a constant). It subclasses `ProviderUnavailable`, so finished work stays committed, the command prints one fixed line and a rerun resumes. Only timeouts count; an invalid answer, an HTTP error or a success sets the count to 0. For tagging the unit is a message whose last attempt timed out; for embedding it is a request, batch and one-window requests alike. The answer pipeline is unchanged (D116).
Alternative: count every kind of failure; probe `/health` between messages; an Airflow execution timeout on the `tag` task.
Why: a server that accepts connections and never answers cost up to 240 seconds per remaining message (600 per embedding request), and blocked the next daily run (`max_active_runs=1`). Counting every failure would let a few untaggable messages block everything after them on each rerun. A `/health` probe can pass while completions hang. An Airflow timeout covers neither `make tag` by hand nor `make embed`, and cannot tell a slow backlog from a hung server.
Tradeoff: three slow requests in a row now stop a run that might have recovered, and a rerun resumes it. If three consecutive requests time out every time, each rerun stops at the same place. An embed run that stops during the one-window fallback loses that batch's uncommitted vectors, which a rerun computes again.

## STATUS.md sections

### Done this session
- src/gcwrapped/tagging/provider.py: `TagTimeout`, `ServerNotResponding`, `TimeoutStreak`.
- src/gcwrapped/tagging/llamacpp.py, runner.py, evaluation.py: the tag client raises `TagTimeout`; both loops count it.
- src/gcwrapped/retrieval/client.py, embed.py: `EmbedTimeout`; every embed request is counted.
- tests/embedding_stub.py: `slow` mode. tests/test_hung_server.py, tests/test_hung_server_integration.py: new.

### Deviations from brief
- A timed-out embed batch still falls back to one request per window, as before; those requests count, so an always-hung server gets the batch and two windows.
- The integration suite ran past the 900 s foreground limit and finished in the background.

### Checks (dev stack)
- make lint: pass. make test-integration: 446 passed, 14 skipped (embed and llm services not running, encoder group not installed), 1085.89 s.
- make test, first run: 1489 passed, 1 failed, 1 skipped; the failure was the 60 s subprocess limit in tests/test_cli_errors.py::test_importing_every_module_loads_no_settings, on a loaded machine (load average about 7).
- make lint test, second run: pass, 1490 passed, 1 skipped, 286.59 s.
- tests/test_hung_server.py: 5 passed in under 30 s. With runner.py as on main, `test_three_timeouts_in_a_row_stop_tagging_and_keep_the_batch` fails (did not raise).

### Not verified
- No run with a real model server. No real-data step.

### Open issues (add to the carried-forward list)
- tests/test_cli_errors.py `test_importing_every_module_loads_no_settings` can exceed its 60 s limit when the machine is busy.

### Suggested next session
Unchanged.

## CLAUDE.md
Nothing needs changing.

## METRICS.md rows
None.

## resume_log.md entry

## 2026-12-23 — qt-hung-model-server
**Built:** A tagging, tag-eval or embedding run now stops after three timeouts in a row instead of waiting out every remaining request.
**How:** Python exception subclasses and a per-run consecutive-timeout counter; pytest tests against stub llama.cpp HTTP servers and a Postgres test database.
**Measured:** none
**Unverified:** behavior against a real hung llama.cpp server
