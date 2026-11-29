# Status
Last session: 2026-11-28 — real eval provenance recorded (D143)

## Phase & state
Phase 3: the burst is complete (D119-D143), real results are in METRICS.md; deploy and the usage window are deferred (D119).
embeddings [x] retrieval eval [x real n=41] answers, prompt A/B [x real n=41] hand grading [x real] Ask + Wrapped [x] README [x] eval guards [x] consented views + gated Activity [x] real METRICS rows [x] deploy, usage window (later, D119)

## Done this session
- METRICS.md: one new Retrieval eval row, provenance of the real n=41 eval runs (D143), from Ryan's eval-provenance run. This resolves the pending hashes and last session's real-data step.
- CLAUDE.md: Commands lists eval-provenance, which resolves that open issue.

## Deviations from brief
- none

## Checks (docs only; base a6b7535 plus this PR)
- make lint pass; make test 1207 passed, 319 deselected.
- Integration tests and dbt tests: not run.

## Not verified
- The Ask page with the prompt cache off (D142). README quickstart from a fresh clone.

## Open issues and questions
- With the same model, prompt and retrieval method, answer-eval B and the grading run had different outcome counts (METRICS.md); one run's interval does not cover that variation.
- A migration that alters or drops enrich.message_embeddings must drop analytics.ask_message_embeddings first. Ask is unavailable while dbt rebuilds the views. Gaps in session_id/session_index show sessions with no opted-in message; reply times use others' timestamps (D125). gcw_ask keeps PUBLIC rights in other databases and can change its own settings until the next dashboard-up. The CI tag-eval gate varies between runs.
- Swap often exceeds 256 MiB here at start: a WSL restart before eval-all is still advised (D126). After a failed eval-all do not compare by hand. consent_priorities.csv is never pruned. No promote or re-ingest between grading sessions; a reworded question keeps its grade; revocation plus consent-prune removes eval and grade rows. A worst-case prompt would likely exceed 600 s. tests/synthetic/instagram.py:297 "call ended" misses dbt/seeds/instagram_placeholder_patterns.csv:11.
- Carried: Read(./data/**) does not cover Bash; P2-5c items; stop-word over-redaction (D82); isolation_guard multi-host URLs; real-ingest-synthetic slow; label files of a purged thread stay; metrics.py external-eligible only; Qwen3.5-4B slower than D90's model; test_llm_server_local fails if llm serves another model; PR 47 chores; `make retrieval-misses SYNTHETIC=1` full output only tested in gcw_test.

## Suggested next session
Plan Phase 4 from these candidates (METRICS.md, n=41):
(i) a reranker over vector's top results: at most 5 of vector's 12 misses at 5 sit at ranks 6-50 (ceiling about 34 of 41 at 5);  (ii) the 7 right messages outside the top 50 need another approach (query rewriting or another embedding model);
(iii) right message in context but no citation hit (B: context has gold 32, citation hit 26), declines among them; (iv) deploy (D119).
