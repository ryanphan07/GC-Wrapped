# Status
Last session: 2026-11-29 — Phase 4 S1a: leakage-safe split, classifier arm (a), make classifier-eval (checkpoint 1)

## Phase & state
Phase 4 (D144): a tagger classifier trained on the LLM's tags, scored on the hand labels. Phase 3 is complete; its results are in METRICS.md.
S1a [x]  S1b [ ]  real run [ ]  record [ ]  go-live (optional) [ ]

## Done this session
- src/gcwrapped/classifier/: split (D145), warehouse loader (current vectors only), logistic regression arm (D146), D147 verdict, scores, report, command, synthetic stand-ins.
- Makefile, cli.py (lazy import): make classifier-eval [SYNTHETIC=1]. pyproject.toml: `classifier` group (scikit-learn, numpy, threadpoolctl) in dev.
- tagging/evaluation.py: _difference is now public paired_difference (no behavior change). consent_prune.py unchanged: it covers the new files (tested).
- CLAUDE.md: Phase 4, bursts, the command, the D148 PR rule. decisions.md: D144-D149.

## Deviations from brief
- classifier-eval also refuses another stack's model containers (it times inference), and refuses if an eligible message is missing from analytics.fct_messages. A stale-window vector counts as missing (D149).
- Tagger contexts and windows are today's, not the ones at tagging time (not stored). Training uses 4 BLAS threads.
- CLAUDE.md Stack line also names scikit-learn.

## Checks (this branch, dev stack, db only)
- make lint pass. make test: 1258 passed, 337 deselected. make test-integration: 330 passed, 6 skipped (llm and embed not running).
- make classifier-eval SYNTHETIC=1 exit 0, fixed lines only. Excerpt: primary training 137 (excluded: eval 60, session 25, tagger input 1), secondary 138; arm a topic accuracy 0.017, llm stand-in 0.667, majority 0.100, "fails (margin, majority)", winner none, "classifier-eval: ok". Synthetic scores mean nothing: stand-in teacher, 17 distinct training texts.

## Not verified
- make classifier-eval on real data (Ryan, after merge).

## Open issues and questions
- With the same model, prompt and retrieval method, answer-eval B and the grading run had different outcome counts (METRICS.md); one run's interval does not cover that variation.
- A migration that alters or drops enrich.message_embeddings must drop analytics.ask_message_embeddings first. Ask is unavailable while dbt rebuilds the views. Gaps in session_id/session_index show sessions with no opted-in message; reply times use others' timestamps (D125). gcw_ask keeps PUBLIC rights in other databases and can change its own settings until the next dashboard-up. The CI tag-eval gate varies between runs.
- Swap often exceeds 256 MiB here at start: a WSL restart before eval-all is still advised (D126). After a failed eval-all do not compare by hand. consent_priorities.csv is never pruned. No promote or re-ingest between grading sessions; a reworded question keeps its grade; revocation plus consent-prune removes eval and grade rows. A worst-case prompt would likely exceed 600 s. tests/synthetic/instagram.py:297 "call ended" misses dbt/seeds/instagram_placeholder_patterns.csv:11.
- Carried: Read(./data/**) does not cover Bash; P2-5c items; stop-word over-redaction (D82); isolation_guard multi-host URLs; real-ingest-synthetic slow; label files of a purged thread stay; metrics.py external-eligible only; Qwen3.5-4B slower than D90's model; test_llm_server_local fails if llm serves another model; PR 47 chores; `make retrieval-misses SYNTHETIC=1` full output only tested in gcw_test; the Ask page with the prompt cache off (D142) and the README quickstart from a fresh clone are unverified.

## Suggested next session
S1b (this branch): encoder fit check, then arm (b) if it passes. Then Ryan's real run and Burst 2.
