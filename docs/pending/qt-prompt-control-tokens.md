# Pending: qt-prompt-control-tokens (fold into the shared documents)

## Decision (docs/decisions.md, number to be assigned)

## D<unnumbered> — 2026-12-23 — Chat text cannot act as model control tokens
Decision: `break_control_tokens` (`src/gcwrapped/tagging/prompt.py`) puts a space after the `<` of `<|` and of `<think>`, `<tool_call>`, `<tool_response>` and their closing forms, and changes nothing else. The tagger applies it to the message and each context line; the answer prompt applies it to senders, message text and the question. This amends D89 ("raw text") for these strings only and extends D114. Prompt versions do not change.
Alternative: a new prompt version; removing the strings; breaking every `<`.
Why: a message must reach the model as plain text. A message without these strings gives exactly the same prompt as before, so stored tags and eval runs stay valid, while a new version would discard hours of tagging. Removing text would change what was said, and breaking every `<` would change ordinary messages.
Tradeoff: a message that does contain one keeps its old tag until it is tagged again, and one prompt version then covers two forms of such a message. The list is of named forms, so a new model's tokens need checking. The embedding text is unchanged.

## STATUS (docs/STATUS.md)
- Done: `tagging/prompt.py` (`break_control_tokens`, used by `build_user_content`), `answers/prompt.py` (`_one_line` uses it), tests in `test_tagging.py`, `test_answers.py`, `test_llm_server_local.py`.
- Deviations from brief: the existing attack test passes unchanged, as asked. `tag_labels.csv` holds message IDs, not texts, so the test looks each ID's text up through `eval_message_ids` and uses it as both message and context. The branch was created before the edits, not at session end.
- Checks: make lint pass; make test 1375 passed, 1 skipped; make test-integration 416 passed, 3 skipped (the dev llm service was up; the embed service was not); tests/test_llm_server_local.py 11 passed against the dev llm service.
- Not verified: the live tokenizer check ran on the default model (Qwen3.5-4B) only. No real-data step.
- Open issue: `src/gcwrapped/tagging/prompt.py` does not break `<tts_pad>`, `<tts_text_bos>`, `<tts_text_eod>` or `<tts_text_bos_single>`, which the served default model's `/tokenize` also reads as one special token each. Planning decides whether to add them. That probe tried a short list of names, not the whole vocabulary.

## Resume log (docs/resume_log.md)
## 2026-12-23 — qt-prompt-control-tokens
**Built:** Chat text containing the listed model control tokens now reaches the tagging and answer prompts as plain text.
**How:** Python regular expression shared by both prompt builders; checked against the llama.cpp server's `/tokenize` endpoint.
**Measured:** none
**Unverified:** tokenizer check covers the default model only.
