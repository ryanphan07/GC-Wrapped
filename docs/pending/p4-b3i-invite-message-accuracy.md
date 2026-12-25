# Pending notes: p4-b3i-invite-message-accuracy (P4-B3i), 2026-12-24

For a later session to fold into the shared docs.

## Decision entry (no number yet): the invite message matches what is counted and deleted

The message `invite-links` writes now says the chat's stats count only people who said yes (#101),
and that leaving deletes the person's messages, and what was worked out from them, from the app's
database (`make purge-member`, #105). It promises nothing about the export file on disk. Blocks
already in the messages file are not rewritten (D182): they hold Ryan's `SENT` marks and edits.

## For STATUS

- If a messages file with unsent old text exists: move it (not the invite file) out of its folder and
  run `make invite-links`. Links stay the same; edits in the moved file are not carried over.
- Docker did not answer, so only the new test that needs no database ran from
  `tests/test_invite_messages.py`; the rest rely on the PR's `integration` job.
- No resume log entry: a wording fix.
