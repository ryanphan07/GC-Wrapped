# Pending document updates: qt-open-issue-fixes (2026-12-22)

For a later session to fold into the usual documents. Brief: `.briefs/50-small-fixes.md`.

## Decision entry (no D number yet)
### — 2026-12-22 — Synthetic call text, the non-unit test count, the two-arm winner
- The synthetic generator writes "The audio call ended." for a call, which the D95 seed recognizes, so
  synthetic calls are no longer user text. The seed is unchanged.
- `make metrics`: "pytest non-unit tests collected" is the integration, warehouse and bench tests.
  `tests/test_encoder.py` is in neither pytest number, installed or not.
- `classifier.verdict.winner` no longer has D147's tie-break between arms (a) and (b): arm (b) was
  dropped (D151). Two passing arms raise ValueError. D147 itself is unchanged; a second arm would
  need the rule written again.

## STATUS.md sections
### Done this session
- tests/synthetic/instagram.py: call text; tests/test_eval_fixtures.py: every generated call matches a
  seed pattern, and the earlier-threads digest updated (the call text is the only difference).
- src/gcwrapped/metrics.py, tests/test_metrics.py: encoder tests left out of the non-unit count.
- src/gcwrapped/classifier/verdict.py, tests/test_classifier.py: two-arm path removed.
- Resolved: the "call ended" seed mismatch, the non-unit count, the two-arm winner without a caller.

### Deviations from brief
- docs/formats/instagram-schema.md records only that `call_duration` exists, not the text of a call, so
  it could not decide which wording is right. The generator was changed to the seed's wording, as the
  brief directs. Nothing here shows what a real export writes.
- `winner` itself has a caller (classifier/scores.py); only its two-arm branch had none, so only that
  branch and its `b_minus_a_lower` argument were removed.

### Checks (dev stack)
- make lint pass; make test 1363 passed, 1 skipped (encoder group not installed).
- make test-integration 405 passed, 7 skipped.
- make dbt-build PASS=265 ERROR=0; make test-warehouse 35 passed, 1 skipped. Run on the existing
  gcw_dev, not a reset one.
- metrics.pytest_counts() without and with the encoder group (temporary venv): unit 1363, non-unit 447
  both times; a plain collection gave 1810 and 1824.
- Eval gates: CI only; see the PR's checks.

### Not verified
- Real data: nothing to run.

### Open issues and questions
- A gcw_dev built before this change keeps its old "call ended" rows beside the new ones (the content
  is part of the dedup key).

## METRICS.md rows
None.

## resume_log.md entry
None: small fixes, nothing new working end to end and no measured result.
