# Plan of record

The project brief Ryan wrote on 2026-10-29, kept here so planning sessions can read it (D161). Where the build has moved away from it, the decision that moved it is linked; CLAUDE.md "Current phase" and `docs/STATUS.md` say where things stand, and measured numbers live only in METRICS.md.

## Why this project exists
It replaces a class project on Ryan's resume (new-grad SWE, Data and AI/ML roles) and fills four gaps:
1. Data-engineering tools: dbt, Airflow, warehouse modeling, ETL.
2. AI-engineering depth: RAG, embeddings, vector search, evals.
3. A deployed personal project (his other projects run locally only).
4. Real users.

What makes it valuable: deployed, measured (evals), and used by real people.

## What it is
A platform that ingests group chat exports, models them into a warehouse, enriches messages with an LLM, answers questions about the chat with citations, and shows each member a "Wrapped"-style profile. The fun part is the hook; the engineering underneath is the substance. Similar "chat Wrapped" products exist; the pipeline, evaluated RAG and privacy design are the differentiators (D7).

## Stack: proposed vs built
| Area | Brief proposed | Built |
| --- | --- | --- |
| Ingestion | One platform (iMessage, Discord or WhatsApp) | Instagram DMs, JSON export (D8) |
| Orchestration | Airflow | Airflow, landing-zone DAG (D2) |
| Warehouse | Postgres + pgvector | Postgres 17 + pgvector (D3) |
| Transformations | dbt with tests | dbt with tests |
| LLM | Hosted API plus a local llama.cpp mode | Local llama.cpp only, $0 (D84); hosted stays off unless the D76 NER gate passes |
| Backend / frontend | FastAPI, React | Streamlit dashboard (D119, D123) |
| Deploy | Docker on AWS or a simpler host | Per-member links over Tailscale Funnel, Activity and Wrapped only (D144, D154) |
| CI | Tests, dbt tests, evals | GitHub Actions: lint, tests, dbt build, synthetic end-to-end runs, eval gates (D100, D108) |

## Phases
- **Phase 1, Pipeline.** Parse one export, clean, dedupe, load into Postgres; Airflow; dbt models (messages, per-person activity, reply times, threads, activity over time) with tests; a simple dashboard. Done when a fresh export runs end to end with one command and the tests pass. Status: complete.
- **Phase 2, Enrichment + evals.** LLM tags each message (topic, sentiment; inside jokes deferred, D85) with structured outputs; per-person profiles; 100-200 hand labels; an eval harness reporting tagging accuracy that catches regressions in CI. Done when the eval score is reported automatically on every change. Status: complete (D69-D101).
- **Phase 3, RAG + privacy + deploy.** pgvector embeddings; "ask the group chat" with citations; a retrieval eval set measuring recall@k and answer correctness; redaction before any external call, opt-in consent, local-model mode; deploy, invite friends, track usage. Done when the app is live, friends use it, and retrieval numbers are recorded. Status: built and measured locally; deploy moved to Phase 4 (D119).
- **Phase 4, Tagger classifier + go-live.** A classifier trained on the LLM tagger's labels against a pre-registered win rule; go-live optional and last (D144). Status: classifier recorded (D152); serve mode live since 2026-11-30 with a usage window (D154, D155, D158); usage rows still to record.

## Privacy rules (non-negotiable)
- Only chats whose members agreed; per-sender explicit opt-in (D69, D88).
- Redact names, phone numbers, emails and addresses before any third-party API call.
- Each person can see and delete their own data.
- Never commit chat data; sample data is synthetic.
- Document all of this in the README; it is a strong interview story.

## Metrics to capture (METRICS.md)
Messages processed, chats and platforms, pipeline runtime; dbt model and test counts; tagging accuracy before and after prompt or model changes; retrieval recall@k and answer accuracy; query latency p50 and p95, cost per query; active users and queries per week.

## Bullet templates (only with real numbers)
- "Built an Airflow + dbt pipeline processing [N] messages into tested Postgres warehouse models"
- "Built a RAG Q&A system with source citations, reaching [X]% recall@5 on a [N]-question hand-labeled eval set"
- "Deployed to [N] active users with a PII redaction layer and opt-in consent"

Recruiting is happening now: anything unfinished stays off the resume.
