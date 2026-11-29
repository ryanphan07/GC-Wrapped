# Status
Last session: 2026-11-29 — Phase 4 Burst 2: the real classifier result is recorded (fails the margin, D152)

## Phase & state
Phase 4 (D144): Burst 1 and its record are done; the LLM tagger stays and nothing is promoted. Only the optional go-live is left. Phase 3 results are in METRICS.md.
S1a [x]  S1b [x: dropped, D151]  real run [x: fails (margin), D152]  record [x]  go-live (optional) [ ]

## Done this session
- METRICS.md: four Tagger classifier rows for Ryan's real run at 6521180: arm a topic accuracy 0.362 against the LLM's 0.462, difference -0.101 [-0.176, -0.025], verdict fails (margin).
- docs/decisions.md: D152 (as given) and D153 (classifier-eval's LLM p50 is the stored predictions file's; it differs from the cd95e19 row because the file holds another tag-eval run's timings, which run is not determined from code).
- README.md: "Tagger classifier (Phase 4)" section, no numbers. CLAUDE.md: Phase 4 and burst plan.
- METRICS.md: dbt and pytest count rows at 8c147e2 (PR #64).
- session_id is thread_id || ':s' || session_index (dbt/models/intermediate/int_messages_sessionized.sql:62), so it is unique across threads: classifier/arms.py:47 grouping CV folds by it alone merges nothing. No issue opened.
- Resolved: no lighter encoder is planned (D152).
- Review fixes: the classifier-eval intervals and paired difference resample single messages, not sessions or threads (src/gcwrapped/tagging/scoring.py:101; n is the message count, src/gcwrapped/tagging/evaluation.py:216 and :277). D152 and README now say how far "measurably worse" holds; D152's leakage sentence is weakened; the p50 ratio reads "about 6200"; CLAUDE.md marks B2 done. README's METRICS.md#tagger-classifier anchor matches the heading.

## Deviations from brief
- D152's header got the date, as the other entries have; the p50 note is its own entry, D153. The computed p50 ratio is given as about 6200, the arm a p50 having three significant figures. As briefed, D152 and one METRICS row, both new in unmerged PR #64, were edited in place.
- Two commits, since the count rows cite the first one and the PR number. Auto mode gave no verdict on the first git commit (the RTK hook rewrote it); it was resubmitted once with the hook's exact input, as the notice said.

## Checks
- make lint pass. make test: 1262 passed, 1 skipped (encoder group not installed), 337 deselected.
- Script over the four new METRICS rows: 72 values from the brief's lines; the 3 it flagged are tails of identifiers the rows hold in full (embed version, model id, verdict file name).
- make metrics (gcw_dev, 8c147e2): dbt 21 models, 201 data tests, 15 unit tests, 239 buildable nodes; pytest 1262 unit + 368 non-unit collected.
- No file under src/, tests/, dbt/, the Makefile or CI changed. Integration tests and dbt build not run locally.

## Not verified
- The real numbers are as Ryan reported them; no real file or database was read. No real-data step.

## Open issues and questions
- CLAUDE.md:15 still says "measurably worse" without D152's caveat; outside the review brief.
- src/gcwrapped/classifier/verdict.py:61: the two-arm winner has no caller with two arms; D151 and D152 do not say whether it stays.
- src/gcwrapped/metrics.py:39: the non-unit count includes encoder tests only where the group is installed.
- With the same model, prompt and retrieval method, answer-eval B and the grading run had different outcome counts (METRICS.md); one run's interval does not cover that variation.
- A migration that alters or drops enrich.message_embeddings must drop analytics.ask_message_embeddings first. Ask is unavailable while dbt rebuilds the views. Gaps in session_id/session_index show sessions with no opted-in message; reply times use others' timestamps (D125). gcw_ask keeps PUBLIC rights in other databases and can change its own settings until the next dashboard-up. The CI tag-eval gate varies between runs.
- Swap often exceeds 256 MiB here at start: a WSL restart before eval-all is still advised (D126). After a failed eval-all do not compare by hand. consent_priorities.csv is never pruned. No promote or re-ingest between grading sessions; a reworded question keeps its grade; revocation plus consent-prune removes eval and grade rows. A worst-case prompt would likely exceed 600 s. tests/synthetic/instagram.py:297 "call ended" misses dbt/seeds/instagram_placeholder_patterns.csv:11.

## Suggested next session
Optional Burst 3 go-live per D144 (Activity and Wrapped only, through a tunnel, Ask off), only after Ryan confirms the consent text members agreed to covers serving pages that way.
