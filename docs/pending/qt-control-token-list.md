# Pending notes: qt-control-token-list (2026-12-23)

For a later session to fold into the shared docs.

## Decision (no number yet)
### — 2026-12-23 — The control tokens to break come from the model file (extends D171)
Decision: `break_control_tokens` breaks every control and user-defined token (GGUF types 3 and 4) that the model file lists, by putting a space after its `<`: `<|` in general, and the six Qwen tags and four `tts` strings by name. `scripts/control_tokens.py` reads the list from a registered model's GGUF header; `tests/fixtures/control_tokens.json` holds it, and the CI `eval-gate` job runs `--check` against the CI model. Prompt versions and the embedding text do not change.
Alternative: add only the four known names; break every `<`; refuse messages that hold a token.
Why: a list read from the model shows what is left out, which a list typed from memory cannot. A message without these strings gives exactly the same prompt, so stored tags and eval runs stay valid. Breaking every `<` would change ordinary messages, and refusing a message would drop what someone said.
Tradeoff: a new model needs its list added to the fixture and its names to the pattern; `--check` makes finding a difference a one-command step. A message holding a `tts` string keeps its old tag until it is tagged again.
Measured this session (`uv run python scripts/control_tokens.py --check <id>`): 33 tokens for `qwen3.5-4b-q4_k_m` and 33 for `qwen3.5-0.8b-q4_k_m`, the same list.
Against the earlier note: its four unbroken strings are correct, and the model files list no other unbroken one. Its "default model only" now also covers the CI model. The 2B and reference models are still unchecked.

## Status
Done: `scripts/control_tokens.py`, the fixture, the wider pattern in `src/gcwrapped/tagging/prompt.py`, tests, one CI step.
Resolved open issue: `src/gcwrapped/tagging/prompt.py` not breaking the four `tts` strings.
Deviations from brief: none. Added beyond the listed tests: a missing model file and the output without `--check`.
Checks: `make lint` pass; `make test` 1535 passed, 1 skipped (encoder group). `tests/test_llm_server_local.py`: first run 35 passed, 2 failed with `ChatTimeout` while other work loaded the laptop (load average about 15 to 18 on 16 cores); those 2 passed on a rerun after the load fell (2 passed). Integration, warehouse and dbt tests not run locally.
Not verified: no tag or answer eval was run on real data, and none is needed for unchanged prompts.

## Resume log entry
## 2026-12-23 — qt-control-token-list
**Built:** Chat text and questions can no longer reach the tagging or answer model as any control token its file lists; CI checks the list against the CI model.
**How:** Python standard library GGUF header reader, a regular expression in the prompt builder, pytest, a GitHub Actions step; llama.cpp `/tokenize` for the local check.
**Measured:** none
**Unverified:** the 2B and reference models' token lists.
