# Status
Last session: 2026-11-29 — Phase 4 S1a + S1b: classifier arm (a) and make classifier-eval; encoder fit check run once, failed on memory

## Phase & state
Phase 4 (D144): a tagger classifier trained on the LLM's tags, scored on the hand labels. Arm (a) only; PR #63 awaits review. Phase 3 results are in METRICS.md.
S1a [x]  S1b [x: fit check failed, arm (b) dropped, D151]  real run [ ]  record [ ]  go-live (optional) [ ]

## Done this session
- src/gcwrapped/classifier/: split, loader, logistic regression, verdict, scores, report, command, stand-ins (S1a); encoder, encoder_model, fitcheck (S1b). scripts/encoder_fitcheck.py.
- Makefile, cli.py: classifier-eval, encoder-model, encoder-fitcheck, test-encoder. CI job `encoder`. pyproject.toml: `classifier` group (in dev), optional `encoder` group.
- tagging/evaluation.py: paired_difference made public. metrics.py: unit count excludes encoder tests. consent_prune.py unchanged (covers the new files, tested).
- CLAUDE.md, METRICS.md (SYNTHETIC fit-check row), decisions D144-D151.

## Deviations from brief
- classifier-eval also refuses another stack's model containers and an eligible message missing from fct_messages; tagger contexts and windows are today's; 4 BLAS threads (D149).
- Fit check entry point is scripts/ (the generator is under tests/); it also refuses swap over the D126 limit and other stacks. Before it, the real model was loaded once as a smoke test (no training).
- Part 2 code was written while Part 1 CI ran; it passed before the fit check. The synthetic output below is joined with " | " to fit 40 lines.

## Checks (dev stack, db only)
- make lint pass. make test: 1262 passed, 1 skipped (without the encoder group, as CI). make test-integration: 330 passed, 6 skipped (llm, embed not running). make test-encoder: 14 passed. CI on Part 1: 14 of 14 checks passed.
- CI fix 1: lint-test (no torch) failed on 787ca7a because encoder.py imported torch at import time; torch and transformers are now imported where used. The fit check ran on 21f23d9, before this; it was not rerun.
- make encoder-fitcheck (once, 21f23d9): time, swap, latency pass; peak RSS 3.656 GiB over 3.0: fit check fail (METRICS.md). So classifier-eval has no arm (b).
- make classifier-eval SYNTHETIC=1 after Part 2, exit 0. Scores mean nothing (stand-in teacher, 17 distinct training texts):
  - `target database: gcw_dev | labels source: synthetic | embed version: e3ac6a56e412 | teacher model id: synthetic-stand-in | teacher prompt version: 000000000000 | eval labels: 60 | eval labels dropped (not local-eligible): 0 | eval labels without a stored LLM prediction: 0 | eval labels scored: 60 | messages without a current vector: 0 | eligible messages with a teacher tag: 223 | primary training messages: 137 | primary excluded (eval message): 60 | primary excluded (session of an eval message): 25 | primary excluded (tagger input holds an eval message): 1 | secondary training messages: 138 | secondary excluded (eval message): 60 | secondary excluded (window holds an eval message): 24 | secondary excluded (tagger input holds an eval message): 1`
  - `primary training teacher topic plans: 1 | primary training teacher topic school: 4 | primary training teacher topic work: 21 | primary training teacher topic food: 31 | primary training teacher topic entertainment: 9 | primary training teacher topic sports_fitness: 16 | primary training teacher topic relationships: 6 | primary training teacher topic banter: 5 | primary training teacher topic news: 0 | primary training teacher topic other: 44 | primary training teacher sentiment positive: 62 | primary training teacher sentiment neutral: 17 | primary training teacher sentiment negative: 58 | eval labels without a teacher tag: 0 | eval messages where the teacher topic differs from the stored LLM prediction: 57 | eval messages where the teacher sentiment differs from the stored LLM prediction: 40`
  - `arm a topic C: 10 | arm a topic class weight: balanced | arm a topic CV macro-F1 against the teacher: 0.301 | arm a topic CV accuracy against the teacher: 0.364 | arm a sentiment C: 10 | arm a sentiment class weight: balanced | arm a sentiment CV macro-F1 against the teacher: 0.568 | arm a sentiment CV accuracy against the teacher: 0.634 | arm a fits that stopped at the iteration limit: 0 | arm a training seconds: 2.41`
  - `llm topic accuracy: 0.667 | llm topic accuracy 95% interval: [0.550, 0.783] | llm topic macro-F1: 0.665 | llm topic macro-F1 95% interval: [0.515, 0.768] | llm sentiment accuracy: 0.667 | llm sentiment accuracy 95% interval: [0.550, 0.783] | llm sentiment macro-F1: 0.668 | llm sentiment macro-F1 95% interval: [0.540, 0.777] | llm p50 seconds per message: 1.000000 | llm p95 seconds per message: 1.000000 | topic majority baseline accuracy: 0.100 | sentiment majority baseline accuracy: 0.367`
  - `arm a topic accuracy: 0.017 | arm a topic accuracy 95% interval: [0.000, 0.050] | arm a topic macro-F1: 0.006 | arm a topic macro-F1 95% interval: [0.000, 0.019] | arm a sentiment accuracy: 0.350 | arm a sentiment accuracy 95% interval: [0.233, 0.467] | arm a sentiment macro-F1: 0.335 | arm a sentiment macro-F1 95% interval: [0.219, 0.450] | arm a p50 seconds per message: 0.000417 | arm a p95 seconds per message: 0.000833 | arm a topic accuracy minus llm: -0.650 | arm a topic accuracy minus llm 95% interval: [-0.783, -0.517] | arm a secondary split topic accuracy: 0.050 | arm a secondary split topic accuracy 95% interval: [0.000, 0.117] | arm a check lower bound of the difference at least -0.05: fail | arm a check lower bound of accuracy above the majority baseline: fail | arm a check p50 at most 0.1 of the llm p50: pass | arm a verdict: fails (margin, majority) | winner: none | verdict file: classifier-20261129T111232458902Z.json | classifier-eval: ok`

## Not verified
- make classifier-eval on real data (Ryan, after merge; block in the PR body).

## Open issues and questions
- Planning: try a lighter encoder (e.g. frozen word embeddings) under a new decision and fit check, or stop at arm (a)? verdict.py's two-arm winner has no caller with two arms. src/gcwrapped/metrics.py:39: the non-unit count includes encoder tests only where the group is installed.
- With the same model, prompt and retrieval method, answer-eval B and the grading run had different outcome counts (METRICS.md); one run's interval does not cover that variation.
- A migration that alters or drops enrich.message_embeddings must drop analytics.ask_message_embeddings first. Ask is unavailable while dbt rebuilds the views. Gaps in session_id/session_index show sessions with no opted-in message; reply times use others' timestamps (D125). gcw_ask keeps PUBLIC rights in other databases and can change its own settings until the next dashboard-up. The CI tag-eval gate varies between runs.
- Swap often exceeds 256 MiB here at start: a WSL restart before eval-all is still advised (D126). After a failed eval-all do not compare by hand. consent_priorities.csv is never pruned. No promote or re-ingest between grading sessions; a reworded question keeps its grade; revocation plus consent-prune removes eval and grade rows. A worst-case prompt would likely exceed 600 s. tests/synthetic/instagram.py:297 "call ended" misses dbt/seeds/instagram_placeholder_patterns.csv:11.

## Suggested next session
Ryan's real run of make classifier-eval, then Burst 2 (METRICS.md rows, README, decisions).
