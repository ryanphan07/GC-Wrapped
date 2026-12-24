# GC Wrapped

GC Wrapped turns an Instagram group-chat export into a Postgres warehouse (dbt), tags messages by topic and sentiment, answers questions about the chat with citations to the source messages, and shows the result in a Streamlit dashboard: chat activity, a per-member "Wrapped" card and an Ask page. The tagging, embedding and answer models run on one machine with llama.cpp and use only messages whose sender opted in. The tagging model, the retrieval method and the answer prompt are chosen by eval rules written down before the runs. It is a local application: nothing is hosted elsewhere, and the quickstart runs on synthetic data. An optional [serve mode](#serve-mode) shows two read-only pages from the same machine to the members of a chat.

<img src="docs/img/wrapped-phone.png" width="300" alt="One member's Wrapped card in serve mode, as a phone shows it. Synthetic data.">

- **Private links.** Each member who answered `yes` in the consent ledger gets their own link to their Wrapped card and their chat's Activity page.
- **What a link never shows:** message text, questions or answers, or the name of a member who did not answer `yes`. A chat's title is shown as it is, though, and an unnamed chat's title can be people's names.
- **Removing a member:** set their consent to `no` and load it, and their link is refused from the next click; [what was derived from their messages is then deleted](#deleting-data) with further commands.

No message text leaves the laptop. What a link sends to its member's browser is what the two pages show: counts and times, topic and mood estimates, reaction emoji, member names and the chat's name.

## Results at a glance

A snapshot of measured rows from [METRICS.md](METRICS.md), copied as recorded. Real-data rows were run by the repo owner on the 11 consented chats; questions and labels are hand-written by one annotator, so intervals are wide. Brackets are 95% intervals.

| Area | Result | Measured |
| --- | --- | --- |
| [Data](METRICS.md#pipeline) | 10,796 messages from 11 Instagram group chats; all 58 consent-ledger rows (one per chat and sender) opted in; loading the same export again inserts 0 | 2026-11-15 |
| [dbt](METRICS.md#dbt) | 28 models, 219 data tests, 15 unit tests; CI builds the project on every push | 2026-12-24 |
| [Tests](METRICS.md#pipeline) | pytest tests collected: 1665 unit, 571 non-unit | 2026-12-24 |
| [Tagging](METRICS.md#tagging-eval) | Qwen3.5-4B topic accuracy 0.462 [0.392, 0.533] on 199 hand labels (majority baseline 0.241); 6,015 messages tagged locally, 0 failures | 2026-11-24 |
| [Retrieval](METRICS.md#retrieval-eval) | Vector recall@5 0.707 [0.555, 0.824], MRR@10 0.526 on 41 hand-written questions; p50 0.425 s per question; hybrid did not clear its win rule | 2026-11-28 |
| [Answers](METRICS.md#answer-eval) | Prompt A/B: citation hit rate 0.463 → 0.634, paired difference +0.171 [0.073, 0.293]; prompt B promoted by its pre-registered rule | 2026-11-28 |
| [Hand grading](METRICS.md#answer-eval) | One grader, 41 questions, 26 of them answered: accuracy 0.512 [0.365, 0.657] over all 41; over the 26 answered, precision 0.808 and supported by the cited messages 0.885 | 2026-11-28 |
| [Classifier](METRICS.md#tagger-classifier) | Logistic regression on stored vectors: topic accuracy 0.362 vs the LLM's 0.462, difference −0.101 [−0.176, −0.025]; failed its pre-registered margin, so the LLM tagger stays | 2026-11-29 |

Everything runs on one laptop with local models, at $0 in API cost.

## Worth a look in the code

- [dbt/models/marts/ask_messages.sql](dbt/models/marts/ask_messages.sql): consent enforced by the database. The role that answers questions can read messages only through this view, and [CI](.github/workflows/ci.yml) checks what that role cannot read or write.
- [The revocation test in CI](.github/workflows/ci.yml): one synthetic sender is switched to "no", and their card and vectors are gone without a rebuild.
- [src/gcwrapped/retrieval/window.py](src/gcwrapped/retrieval/window.py): each message is embedded with its neighbors, taken only from people who opted in.
- [tests/isolation_guard.py](tests/isolation_guard.py): keeps the tests away from a real database.
- [docs/decisions.md](docs/decisions.md): the decision log: the win rules, written before the runs they judge, and the variants that lost.

## Architecture

```mermaid
flowchart TB
  src["Instagram JSON export"]
  subgraph airflow["Airflow DAG"]
    parser["Parser with thread allowlist"]
    raw[("Postgres: raw schema")]
    dbt["dbt: staging, intermediate, marts, serve views"]
  end
  ledger["Per-sender consent ledger"]
  tagger["Tagging: local llama.cpp"]
  embedder["Embeddings: local llama.cpp"]
  enrich[("Postgres: enrich schema, pgvector")]
  retrieval["Retrieval: vector or hybrid"]
  answers["Answers with citations: local llama.cpp"]
  dashboard["Streamlit dashboard: Activity, Wrapped, Ask"]
  serve["Serve mode: Activity and Wrapped by private link"]

  src --> parser --> raw --> dbt
  ledger --> raw
  dbt --> tagger --> enrich
  dbt --> embedder --> enrich
  enrich -->|"tags, via dbt"| dbt
  embedder -->|"question vector"| retrieval
  enrich --> retrieval --> answers --> dashboard
  dbt --> dashboard
  dbt --> serve
```

GitHub Actions runs lint, tests, dbt builds, end-to-end runs and the tagging and retrieval eval gates, all on synthetic data.

Business logic lives in the `gcwrapped` Python package. Airflow tasks only call its `gcw` CLI and dbt, so everything also runs and is tested without Airflow. The Airflow image keeps `gcwrapped` and dbt in their own virtualenv, built from `uv.lock`, so their dependencies cannot conflict with Airflow's pins. The reasons behind each design choice are in [docs/decisions.md](docs/decisions.md).

## Pipeline

1. **Parse.** The parser reads Meta's "Download your information" JSON export ([format spec](docs/formats/instagram-schema.md)). It repairs Meta's text encoding and otherwise stays faithful to the source; cleaning happens in dbt. Only threads on the allowlist are opened.
2. **Load.** SQL migrations create the schema. Messages are bulk-copied into `raw.messages` in one transaction, keyed by a hash of the thread, time, sender display name, content, attachments and shared link. Re-ingesting the same export inserts nothing. An overlapping export inserts only new messages, except that a message is inserted again if its sender has changed their display name or its content has changed since. Every run is recorded in `raw.load_runs`.
3. **Model.** dbt builds staging views, an intermediate model for conversation sessions, turns and reply time, and the marts, with data tests and unit tests. The only marts that hold message text, or search data derived from it, are the two consent-filtered views the Ask page reads (`ask_messages` and `ask_message_embeddings`). The dashboard's read-only role is granted selected mart relations only.
4. **Orchestrate.** The `gcw_pipeline` DAG runs `check_landing`, `migrate`, `ingest`, `dbt_deps_and_build` and `summarize` over a landing folder with one subfolder per export. An optional tagging task runs after the dbt build when a local model URL is configured. `make e2e` starts the database and dashboard and runs the DAG once.

## Enrichment and evals

**Tagging.** Each consented, user-typed message gets one topic and one sentiment from fixed lists. The local model sees the message and a little preceding context, and its output is constrained by a JSON schema. Placeholders that Instagram generates itself, such as "liked a message", are filtered out by one dbt model whose patterns are a seed.

**Tag eval.** `make tag-eval` runs one model over a hand-labeled set (one annotator), stores its predictions without message text, and reports accuracy and macro-F1 with bootstrap confidence intervals. `make tag-compare` applies a non-inferiority rule: a faster challenger replaces the default only if it is faster by a set factor and the paired interval shows it is not worse than a set margin on either task. `make tag-promote` refuses a model the latest verdict did not name.

**CI gates.** Every push and pull request runs the production prompt and client with a very small Qwen3.5 model over committed synthetic labels, and the production window builder, embedding model and vector search over committed synthetic questions. The build fails if a score drops below the floor committed in `tests/fixtures/eval/`, or if a retrieval question is dropped. A pass shows that the pipeline works, not that quality on real chats holds.

How retrieval and answers are measured is described under [Evaluation](#evaluation).

## RAG

- **Message windows.** Each eligible message gets one vector, computed from that message plus its eligible neighbors in the same thread and conversation session, one `sender: text` line each. Short replies carry little meaning alone, and one vector per message keeps eval gold and citations at message level. A local Qwen3 embedding model produces the vectors, stored in pgvector and searched exactly, with no approximate index.
- **Vector and hybrid.** Vector search ranks windows by cosine distance. Hybrid fuses that ranking with a Postgres full-text ranking over the same window text by reciprocal rank fusion. Vector is the default unless a comparison promotes hybrid.
- **Consent at query time.** A stored vector is searchable only if its message and every message in its window are eligible now, so a revocation applies before anything is deleted.
- **Grammar-constrained citations.** The messages of the top results are read again, grouped into excerpts and numbered. llama.cpp compiles a JSON schema into a grammar, so the model can only cite numbers it was shown, and it must decide whether it can answer and what it cites before writing the text. The code rejects an answer with no citations or with a marker that is not in its citation list; an abstention prints "not in the chat". The grammar does not guarantee that a cited message supports the claim, which is what hand grading checks.
- **Chat text as data.** The prompt marks excerpts as quoted data, each message is flattened to one numbered line, and chat-template tokens in messages are broken up. This limits prompt injection; the grammar bounds the shape of whatever the model writes.
- **Corpus guard.** The retrieval and answer evals refuse to run unless every eligible message has a current vector. Stored runs carry a hash of the searchable corpus, and comparisons refuse two runs over different corpora.

## Evaluation

This describes how each retrieval and answer number is made. The numbers themselves, each with its date, commit, models and dataset, are in METRICS.md under [Retrieval eval](METRICS.md#retrieval-eval), [Answer eval](METRICS.md#answer-eval) and [Serving](METRICS.md#serving).

**Questions.** The real eval set is hand-written by the repo owner, one annotator. `make label-questions` shows a message from a sample drawn once with a fixed seed, and its neighbors; the question is written in the annotator's own words, and the gold messages are the one shown plus any neighbors marked as also answering it. Questions favor single-message answers, and the set is small, so intervals are wide; its size is in each METRICS.md row. The synthetic set committed in `tests/fixtures/eval/` is what CI and the quickstart use.

**Retrieval.** recall@k is the share of questions with a gold message among the first k results. MRR@10 is the mean of 1 / rank of the first gold message in the first 10, or 0 if none is there. `make retrieval-misses` breaks a stored run down further, as counts: where the right message ranked, its length, and misses where it sat inside a retrieved window.

**Answers.** `make answer-eval` answers each question once. "Context has gold" means a gold message was among those the model was shown; "citation hit" means it answered and cited at least one. The gap between the two separates generation misses from retrieval misses. Invalid and timed-out outputs are counted apart. None of this says an answer is correct.

**Intervals.** Rates over questions (recall@k, citation hit, abstentions, failures, the grading rates) have 95% Wilson score intervals, which keep a width when every question passes or fails. MRR@10 and the paired differences have 95% bootstrap intervals.

**Win rules, fixed before each run.** Both keep the baseline unless the variant clears every condition. The verdict is recorded either way, and the matching promote command refuses anything the latest verdict did not name.

- Retrieval: hybrid replaces vector only if the paired interval of the recall@5 difference lies entirely above zero and hybrid's p95 search latency is under a fixed limit. On the real set the interval did not lie above zero, so vector stayed.
- Answer prompt: prompt B replaces baseline A only if the paired interval of the citation-hit difference lies entirely above zero, its invalid plus timed-out rate is within a fixed margin of A's, and its p95 time is within a fixed multiple of A's. On the first, small real run the citation-hit condition failed and A stayed; on the larger set B met all three and was promoted.

`make eval-all` runs the retrieval and answer evals and comparisons in order and stops at the first failure; on real data it also promotes the winners.

**Hand grading.** The automatic eval cannot tell whether an answer is right. `make grade-answers` shows each answer with the messages it cites, in the terminal, in a fixed seeded order. The grader marks it correct, partial or wrong, and says whether the cited messages support it. Only grades, IDs and numbers are saved. `make grade-summary` reports:

- answer accuracy: correct over all graded questions. Every question was written from a message, so an abstention or a failed request counts as not correct, and so does partial.
- precision: correct over answered questions.
- supported rate: answers whose citations support them, over answered questions.

Grading generates the answers again, since answers are never stored, so its outcome counts can differ from an `answer-eval` run on the same setup. Each is reported as its own run.

**Memory guard.** Every retrieval and answer eval pass prints the host's available memory and swap in use at its start and end, and refuses to start, or fails and stores nothing, when swap use crosses the fixed limits, so `eval-all` stops before any later comparison or promotion and the whole run is repeated. Each answer eval pass starts a new model server. `answer-eval` and `ask` also count invalid outputs per fixed reason, as a diagnostic only.

**Same inputs.** The evals refuse a partly embedded corpus, and the comparisons refuse two runs over different corpora or questions. `make eval-provenance` prints a hash of the question set for the questions file and for each stored run, with each run's corpus hash and embed version, and says whether they all agree.

**Checking speed changes.** A change meant to alter speed and no result is checked two ways on synthetic data: `make answer-identity SYNTHETIC=1` hashes what search returns and what the model would be sent, so the hash must match before and after; `make bench-retrieval` times search on a synthetic warehouse at real corpus size and checks that the query variants return the same results.

## Tagger classifier

**Question.** Tagging the whole chat with the local LLM is slow. Can a cheap classifier on the vectors already stored for retrieval replace it? It is logistic regression, one model for topic and one for sentiment, trained on the LLM tagger's own tags and scored only on the hand labels. `make classifier-eval` runs it; it promotes nothing.

**Leakage-safe split.** A stored vector includes the text of neighboring messages, and messages in one conversation tend to share a topic. So training drops every hand-labeled message, every other message in a conversation session that holds one, and every message whose tagger input holds one. A second, looser split is reported beside it and decides nothing.

**Win rule, fixed before the real run.** Topic accuracy on the hand labels, paired against the LLM's stored predictions. The classifier passes only if the interval of the accuracy difference stays above a fixed non-inferiority margin, its own accuracy is clearly above always guessing the most common topic, and its median inference time is a small fraction of the LLM's.

**Verdict.** The classifier failed the margin: its topic accuracy is below the LLM's and the interval of the difference stays below zero (the interval treats messages as independent, so the true one is likely wider: the failed margin stands either way, but "measurably worse" depends on it). It passed the other two checks and is much faster at inference, which does not count the embedding it reuses. The LLM tagger stays and nothing is promoted. A second arm, a small fine-tuned encoder, was dropped before any eval because it failed its pre-registered fit check on this laptop's memory. The numbers are in METRICS.md under [Tagger classifier](METRICS.md#tagger-classifier).

## Serve mode

Serve mode lets each member see their own results through a private link, over [Tailscale Funnel](https://tailscale.com/kb/1223/funnel), which relays encrypted traffic to the laptop, where TLS ends. It is separate from the local dashboard:

- A link opens its member's Wrapped card and the Activity page of that chat, each under the chat's name, with no explanatory captions.
- No served page or database view holds message text, and the Ask page and the models are not part of it.
- The app connects as a database role that reads only the serving views, and records which link loaded which page and when.
- What would be counted was [fixed before launch](docs/decisions.md#d155--2026-11-29--usage-metrics-for-the-go-live-window-fixed-before-launch).

The threat model and the commands are in [docs/golive.md](docs/golive.md). To try it on synthetic data, without Tailscale: `make go-live SYNTHETIC=1 TUNNEL=0`, then `make go-dark SYNTHETIC=1`.

## Privacy

- **Thread allowlist.** Ingestion is deny by default. It loads only thread IDs listed in `GCW_THREAD_ALLOWLIST`, fails if the list is empty, and has no bypass. Threads are selected by folder name before any file inside is opened. The format survey tools (`make inspect`, `make parse-check`) are the exception: they read a whole export, print aggregates and store nothing.
- **Per-sender consent ledger.** A CSV outside the repo holds one row per thread and sender: `yes` (local work, and redacted external calls), `local` (this machine only), `no` or blank. Blank or missing means no. One dbt view, `fct_message_eligibility`, is the single definition, and it gates labeling, tagging, embeddings, answers, Wrapped cards and the Activity marts. As of the last dbt build, nothing the dashboard's reader role can read counts or names a sender who has not opted in. After a revocation, Wrapped cards drop the sender when `consent-load` commits, and the Activity tables at the next build. Activity totals are opted-in totals, a reaction counts only when both people opted in, and a session's opener is blank if that person did not. Conversation sessions and reply times are still worked out over all messages, so another sender's timestamp, never their name, text or a count of their messages, can shape them; session numbers can therefore have gaps. A dbt test checks the reader-visible relations against the ledger.
- **Local models only.** The llama.cpp services publish on `127.0.0.1`. The client accepts only local hosts and compose service names, ignores proxy settings and follows no redirect.
- **No cached prompts exposed.** Both services run with the slots endpoint disabled, so nothing on the machine can ask a server for the prompt it last processed.
- **The expected model, one stack at a time.** Before a command or the Ask page sends text to a server, it checks that the server reports the expected model. Commands that start or use the model services refuse while another GC Wrapped stack's model containers are running, judged from container names and compose-project labels only. The Ask page and the Airflow tag task run inside their own stack's network, so they make the model check only.
- **Redaction gate before any hosted API.** `gcwrapped.redaction` is the only allowed route for message text to leave the machine: member names become pseudonyms, identifiers such as phone numbers, emails and URLs become placeholders, and a pinned spaCy model looks for other names. The quality gate that name detection must pass before a hosted provider is enabled is not built, so no message text is sent anywhere and the hosted provider is a stub that always raises. Known gap: nicknames and misspellings outside the member directory can slip through. `make redaction-audit` redacts every ingested message in memory and prints counts only.
- **Fixed-line outputs.** The ingestion, eval, consent and maintenance commands print counts and fixed labels, never message text or sender names, and an unhandled `gcw` error prints its exception type only. A real-data pipeline run goes through `make real-ingest`, which writes the full output to a private log and prints only lines that match fixed patterns. The places that show chat text do so on purpose and on the local screen: the labeling tools, `make ask`, `make grade-answers` and the Ask page. Generated answers are not stored.
- **Leak tests.** Tests plant marker strings in synthetic names and messages and fail if one appears in a command's output.
- **Dashboard access.** The dashboard is bound to `127.0.0.1`, and its container gets no pipeline credentials. It sends no usage statistics and looks up no public IP at startup. The one lookup Streamlit still makes later, when a browser connection arrives from a foreign origin, goes to a host name the container resolves to itself, so it fails and nothing leaves the machine. Activity and Wrapped connect as `gcw_reader`, which cannot read `raw` or staging. Ask needs message text, so it connects as `gcw_ask`, a role with read-only transactions by default and `SELECT` on exactly what answering reads: `analytics.ask_messages`, `analytics.ask_message_embeddings`, `enrich.tag_default`, `enrich.retrieval_default` and `enrich.answer_prompt_default`. It has no right to write, even in a session that turns read-only off. The database, not only the application, enforces consent for this role: the message view holds only opted-in senders' typed messages; the vector view holds rows whose centre message is opted in, and a row's vector and lexemes are readable only while every message in its window is. A revocation therefore reaches the role when `consent-load` commits. It cannot read `raw`, the vector table or any table that holds every sender. Every answer, from `make ask`, the evals or the page, reads through the same views. `make dashboard-up` creates or updates the role from `GCW_ASK_PASSWORD`, which must differ from the other passwords.
- **Coding-assistant boundary.** The AI coding assistant used on this repo is a third-party API. It works on synthetic data only; real-data commands are run by the repo owner, who shares aggregate numbers.

### Deleting data

There is no self-service deletion. A member asks, and the owner runs the commands. To remove what was derived from their messages:

```
# 1. set the sender's rows in the consent ledger to "no"
make consent-load ENV_FILE=<env file>
make consent-prune ENV_FILE=<env file>              # dry run: counts only
make consent-prune ENV_FILE=<env file> APPLY=1      # delete
make real-ingest ENV_FILE=<env file>                # rebuilds the dbt tables
```

After `consent-load`, search, answers, new tagging runs and Wrapped cards already exclude the sender; the Activity page and the other dbt tables follow at the rebuild (the last command above). `consent-prune` requires `GCW_LABEL_DIR`. It also removes the vectors of other senders' messages whose window included one of the ineligible messages; `make embed` recreates them without it. On the synthetic stack, rebuild with `make dbt-build` instead of `make real-ingest`.

| | `consent-prune APPLY=1` | `purge-unlisted CONFIRM=1` |
|---|---|---|
| Applies to | messages that are no longer eligible | threads no longer on the allowlist |
| Deletes | tag rows; embedding rows whose window includes such a message; and, in `GCW_LABEL_DIR`, the hand tag labels, question gold references (and questions left without gold or source), stored tag, retrieval and answer eval rows, and hand grades that refer to one; the invite links and usage rows of a member who may no longer be served | raw messages with their reactions, tag rows, embedding rows and consent rows of those threads |
| Keeps | the raw messages and reactions; dbt tables until the next build; the consent ledger; ID-only sample and skip files; experiment verdicts; the consent priority list | load-run records; the consent ledger CSV; everything in `GCW_LABEL_DIR`; the export files |

- An old-format retrieval or answer eval file that refers to an ineligible message is deleted whole.
- Neither command rebuilds dbt tables. Until the next dbt build, tables such as the tag aggregates still hold what they were last built from.
- After `purge-unlisted`, run `consent-prune` to clear the private files, then rebuild the dbt tables.

#### Deleting a person's messages

`consent-prune` leaves the raw messages. `make purge-member` deletes one person's messages, their reactions, the tags and vectors made from their messages and their usage rows, revokes their link and sets their consent to `no`. Later ingests leave them out.

1. Find their id: the `member_id` column of the invite file. Someone without a link is not in it: `printf '%s' '<thread id>-<display name>' | md5sum` gives the id.
2. `make purge-member MEMBER=<id> ENV_FILE=<env file>`, read the counts, then run it again with `CONFIRM=1`.
3. Set their ledger answer to `no`.
4. `make real-ingest ENV_FILE=<env file>` (synthetic stack: `make e2e`): rebuilds the dbt tables and the Airflow image.
5. `make consent-prune APPLY=1 ENV_FILE=<env file>`: hand labels and eval files.
6. Delete their row from the ledger; after step 4, `consent-load` rejects it as `unknown_sender`.

A person in two chats has two ids: repeat for each. It does not reach other people's messages that name or quote them, chat titles, the export files or backups ([the full list](docs/decisions.md#d191--2026-12-24--purge-member-deletes-one-persons-data-extends-d91-d101)).

## Results

Measured results, each with its date, commit and dataset, are in [METRICS.md](METRICS.md); [Results at a glance](#results-at-a-glance) above copies a few of them. [docs/STATUS.md](docs/STATUS.md) is the note the last build session left for the next one.

## Quickstart on synthetic data

Requires Docker with compose, make, git and [uv](https://docs.astral.sh/uv/). Models run on the CPU; the model downloads are large, and the tagging and eval steps are slow.

```
git clone https://github.com/ryanphan07/GC-Wrapped.git && cd GC-Wrapped
cp .env.example .env        # then change POSTGRES_PASSWORD, GCW_READER_PASSWORD and GCW_ASK_PASSWORD
make sync                   # uv sync --group dbt --group dashboard

make e2e                    # synthetic exports and ledger, database, dashboard, one DAG run
make consent-load           # load the synthetic consent ledger

make llm-model                                     # tagging and answer model
make llm-model MODEL=qwen3-embedding-0.6b-q8_0     # embedding model

make embed SYNTHETIC=1      # one vector per eligible message
make tag                    # topic and sentiment per eligible message
make dbt-deps
make dbt-build              # brings the consent ledger and the new tags into the marts

make dashboard-up           # starts the model services and the dashboard
```

Open <http://localhost:8501> (Activity), <http://localhost:8501/wrapped> and <http://localhost:8501/ask>.

- With the default `.env`, `make e2e` regenerates `data/landing` and writes the synthetic consent ledger named by `GCW_CONSENT_LEDGER`, so a separate `make synth` is not needed. It does not load the ledger, download models, tag or embed. Until consent is loaded, no sender is eligible: there are no Wrapped cards, and Activity stays empty until the ledger is loaded and the marts are rebuilt. The Ask page needs `make dashboard-up`, on a built warehouse.
- If a default port is taken, set it in `.env`: `POSTGRES_HOST_PORT` together with `POSTGRES_PORT`, `DASHBOARD_PORT`, `GCW_LLM_PORT` (default 8081) or `GCW_EMBED_PORT` (default 8082).
- `GCW_DB_NAME` alone decides which database gcw, dbt and the dashboard use. `.env.example` documents every variable.

Terminal questions and evals (try questions from `tests/fixtures/eval/questions.csv`):

```
make ask SYNTHETIC=1            # interactive; a blank line ends it
make eval-all SYNTHETIC=1       # retrieval and answer evals and comparisons; promotes nothing, needs little swap in use
make eval-provenance SYNTHETIC=1  # hashes of the questions and the stored runs
make grade-answers SYNTHETIC=1  # optional hand grading
make grade-summary SYNTHETIC=1
make tag-eval MODEL=qwen3.5-4b-q4_k_m SYNTHETIC=1
make down                       # stop every service
```

Optional Airflow UI: `make airflow-up`, open <http://localhost:8080>, then unpause and trigger `gcw_pipeline`.

### Development

```
uv sync --all-groups
make lint test
make e2e                    # database up and gcw_dev marts built
make test-integration       # uses a separate gcw_test database
make test-warehouse         # reads the gcw_dev marts
make dbt-debug
```

Integration tests that need the model servers are skipped when those servers are not running.

### Running on real data

Real data gets its own compose project, with its own containers, Postgres volume and superuser password, so the dev credentials cannot reach it. Exports and the env file live outside the repo, and the file is passed as `ENV_FILE`; host-side commands read settings from that file (plus the process environment), so it must be complete. It sets:

- `COMPOSE_PROJECT_NAME=gc-wrapped-real` and `GCW_DB_NAME=gcw_real`
- its own `POSTGRES_USER`, `POSTGRES_PASSWORD`, `GCW_READER_PASSWORD` and `GCW_ASK_PASSWORD`
- `POSTGRES_HOST_PORT` and `DASHBOARD_PORT` that differ from the dev stack's (`make real-ingest` requires this), with `POSTGRES_PORT` equal to the former
- `GCW_LLM_PORT` and `GCW_EMBED_PORT`, different from the dev stack's, so neither stack's client can reach the other's server
- `GCW_LANDING_HOST_DIR`: an absolute path to a folder with one subfolder per export
- `GCW_THREAD_ALLOWLIST`: the thread IDs you have consent to ingest
- `GCW_LOG_DIR`, `GCW_CONSENT_LEDGER` and `GCW_LABEL_DIR`: paths outside the repo for the private run log, the ledger, and labels and eval files

Only one stack's model servers may run at a time: run `make down` for the dev stack before the real model, eval or dashboard commands, and the reverse afterwards. Run the evals on an otherwise idle machine; if a pass is refused or fails on memory, free memory (restarting the machine or WSL clears swap) and repeat the whole `make eval-all`.

Run these in your own terminal, never through a coding assistant:

```
make check-landing ENV_FILE=<env file>     # counts only
make real-ingest ENV_FILE=<env file>       # guards, then e2e; prints summary lines only
make consent-template ENV_FILE=<env file>  # then fill in the ledger
make consent-load ENV_FILE=<env file>
make down ENV_FILE=<env file>              # stop the real stack when done
```

`make real-ingest` refuses a dev env file, the dev project name, ports or database, an invalid or empty allowlist, and a log directory that is missing or inside the repo. The model, tagging, embedding, eval and dashboard commands above take the same `ENV_FILE`, without `SYNTHETIC=1`. The real evals need hand labels first (`make label-tags`, `make label-questions`), and new tags reach the marts at the next `make real-ingest`. After updating the code, run `make real-ingest` before the retrieval, answer or dashboard commands: search and answers read dbt views, which that build creates.

## Screenshots

![Activity page](docs/img/dashboard.png)

*Activity, in the local dashboard: counts and timings per thread, over opted-in senders only. Synthetic data.*

![Wrapped page](docs/img/wrapped.png)

*Wrapped, in the local dashboard: one member's card. The phone picture at the top shows serve mode's version of the card. Synthetic data.*

![Ask page](docs/img/ask.png)

*Ask: an answer with the messages it cites. Synthetic data.*
