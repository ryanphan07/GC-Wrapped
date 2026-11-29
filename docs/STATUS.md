# Status
Last session: 2026-11-28 — S9 wrap-up: real results recorded, `make eval-provenance` (D143), burst closed

## Phase & state
Phase 3: the burst is complete (D119-D143), real results are in METRICS.md; deploy and the usage window are deferred (D119).
embeddings [x] retrieval eval [x real n=41] answers, prompt A/B [x real n=41] hand grading [x real] Ask + Wrapped [x] README [x] eval guards [x] consented views + gated Activity [x] real METRICS rows [x, hashes pending] deploy, usage window (later, D119)

## Done this session
- METRICS.md: new rows only: real misses breakdown (both methods); real retrieval rerun and comparison; answer-eval A and B and their comparison; hand grading; D142 on real data. This resolves last session's real-data step (eval-all, grade-answers, grade-summary, retrieval-misses) and "grading keys by hand".
- src/gcwrapped/eval_provenance.py (new), cli.py, Makefile: `make eval-provenance [SYNTHETIC=1]`, reads files only. answers/comparison.py: `_question_set` renamed `question_set`, no other change.
- tests/test_eval_provenance.py (new), tests/test_answers_integration.py (one test after real eval runs in gcw_test).
- README.md: Evaluation section (win-rule, interval, grading and guard paragraphs moved into it and extended); one quickstart line. docs/decisions.md: D143. CLAUDE.md: burst marked complete.

## Deviations from brief
- Task 3: MRR@10 has a bootstrap interval, not Wilson (D117); README says so. No README line called real evals pending.
- Task 2: answer blocks also print the model id (every registered model's run of the current prompt versions is listed, as no database is read). "all agree" compares every run with the questions file too.
- Task 1: the brief gave no embed version for the 31891c5 rows; they say it is the version that code computes (checked this session). Model sha256 values are the registry's.
- Task 4 (iii): context-has-gold minus citation-hit also covers invalid outputs and answers citing another message, not only declines; worded so below.

## Checks (dev stack, synthetic; base 31891c5 plus this PR)
- make lint pass; make test 1207 passed, 319 deselected; make test-integration (db, llm, embed up) 318 passed, 1208 deselected.
- make dbt-build: PASS=239 WARN=0 ERROR=0 TOTAL=239.
- make eval-all SYNTHETIC=1 passed under the D126 guard (swap in use 142-161 MiB over the passes): recall@5 vector 0.968, hybrid 0.935; A answered 25, abstained 6, invalid 0, citation hit 25; B answered 27, abstained 3, invalid 1 (marker not cited), citation hit 27; winners vector and a.
- make eval-provenance SYNTHETIC=1 after it: 31 questions; question-set sha256 ffc473f272f7 for the file and all four runs, corpus hash d45dea8ab979, embed version e3ac6a56e412; all agree: yes; eval-provenance: ok.

## Not verified
- Real data (Ryan): after merge, `make eval-provenance ENV_FILE=$HOME/gcw-private/real.env`, before any further eval, consent-prune or question edit (a rerun replaces its stored run).
- The Ask page with the prompt cache off (D142). README quickstart from a fresh clone.

## Open issues and questions
- CLAUDE.md Commands does not list eval-provenance (the brief allowed no other CLAUDE.md change).
- With the same model, prompt and retrieval method, answer-eval B and the grading run had different outcome counts (METRICS.md); one run's interval does not cover that variation.
- A migration that alters or drops enrich.message_embeddings must drop analytics.ask_message_embeddings first. Ask is unavailable while dbt rebuilds the views. Gaps in session_id/session_index show sessions with no opted-in message; reply times use others' timestamps (D125). gcw_ask keeps PUBLIC rights in other databases and can change its own settings until the next dashboard-up. The CI tag-eval gate varies between runs.
- Swap often exceeds 256 MiB here at start: a WSL restart before eval-all is still advised (D126). After a failed eval-all do not compare by hand. consent_priorities.csv is never pruned. No promote or re-ingest between grading sessions; a reworded question keeps its grade; revocation plus consent-prune removes eval and grade rows. A worst-case prompt would likely exceed 600 s. tests/synthetic/instagram.py:297 "call ended" misses dbt/seeds/instagram_placeholder_patterns.csv:11.
- Carried: Read(./data/**) does not cover Bash; P2-5c items; stop-word over-redaction (D82); isolation_guard multi-host URLs; real-ingest-synthetic slow; label files of a purged thread stay; metrics.py external-eligible only; Qwen3.5-4B slower than D90's model; test_llm_server_local fails if llm serves another model; PR 47 chores; `make retrieval-misses SYNTHETIC=1` full output only tested in gcw_test.

## Suggested next session
Ryan: merge, run eval-provenance, paste its lines; the next session records them. Then plan Phase 4 from these candidates (METRICS.md, n=41):
(i) a reranker over vector's top results: at most 5 of vector's 12 misses at 5 sit at ranks 6-50 (ceiling about 34 of 41 at 5);  (ii) the 7 right messages outside the top 50 need another approach (query rewriting or another embedding model);
(iii) right message in context but no citation hit (B: context has gold 32, citation hit 26), declines among them; (iv) deploy (D119).
