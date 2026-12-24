# Pending notes: p4-b3g-purge-member (P4-B3g), 2026-12-24

Stacked on `p4-b3-readme-final` (PR #104). For a later session to fold into the shared docs.

## Decision entry (no number yet): purge-member deletes one person's data

Ryan asked on 2026-12-24 for a command that deletes one person's messages. `make purge-member
MEMBER=<id> [CONFIRM=1]`, a dry run unless `CONFIRM=1`, one transaction.

- Removes: their `raw.messages` rows; their reactions on other messages in that chat; tags of their
  messages; every vector whose window held one of their messages; their usage rows. Revokes their
  invite link and sets `raw.sender_consent` to `no`.
- Remembers: migration 011 adds `raw.purged_members` (member key and time, no name). Every later
  ingest leaves their messages and reactions out and prints how many messages it left out.
- `consent-load` refuses while the ledger says anything but `no` for a purged member (`failed at
  ledger (PurgedMember)`). A removed row is accepted. The command never edits the ledger.
- The member key is `md5(thread_id || '-' || display name)`, the dbt_utils form (the brief wrote
  `:`), so it is the id in the invite file.

## Using it

1. Find the id: the `member_id` column of the invite file. Someone without a link (consent not yes)
   is not in that file: `printf '%s' '<thread id>-<display name>' | md5sum` gives the id.
2. `make purge-member MEMBER=<id> ENV_FILE=<real env>`, read the counts, then add `CONFIRM=1`.
3. Set their ledger answer to `no`.
4. `make e2e ENV_FILE=<real env>`: rebuilds the built tables and the Airflow image.
5. `make consent-prune APPLY=1 ENV_FILE=<real env>`: hand labels and eval files.
6. Delete their row from the ledger. After step 4, `consent-load` rejects it as `unknown_sender`.
7. A person in two chats has two ids: repeat for each.

## What the command does not reach

- Other people's messages that name them or quote them, chat titles that contain their name, and
  links other people shared.
- The export files on disk. Database backups, if there are any. Postgres's own freed pages and WAL.
- dbt's built tables (their text is still in `analytics`) until the next build.
- Hand labels and eval files until `consent-prune`; `consent_priorities.csv` is never pruned; their
  rows in the invite and messages files until the next `invite-links`.
- Tags of other people's messages that had their text as context (an existing open issue).
- A new display name: it is a new member key. Its messages load with blank consent, so nothing is
  derived from them, but they are in `raw`.
- An Airflow image built before this change does not leave them out. Rebuild (step 4) before any
  scheduled run.
- Deleting their usage rows lowers the D155 counts, and if they were the only friend who used a
  link, `reset-window` (which `redeploy` runs) is no longer refused. Record usage first if the
  window matters.

## For CLAUDE.md "Commands"

```
make purge-member MEMBER=<id> [CONFIRM=1] [SYNTHETIC=1]  # delete one person's messages, reactions, tags, vectors, link and usage rows and set consent to no; later ingests leave them out; dry run unless CONFIRM=1; counts only. Real-data runs are Ryan's.
```

README's statement that `consent-prune` leaves raw messages should point to `purge-member`.

## Deviations from brief

- Member key separator is `-`, not `:`.
- Added `--synthetic` (`SYNTHETIC=1`), which the acceptance commands name.
- A member who only reacted is also found (the brief named the ledger and the messages).
- Two extra fixed output lines: the ledger row after a rebuild, and the next steps.
- `consent-load`'s check is in `purge_member.py`, run through `ledger.run_load`'s start hook, because
  `ledger.py` is protected. One fake in `tests/test_ledger.py` now takes that argument.
- `real_ingest.py` allows the new ingest line; `tests/test_migrate_integration.py` lists migration 011.
- Auto mode denied one Bash command under a deny rule: a new test file in it spelled the real
  database's name as an example of a non-dev database. The test uses `gcw_ci` instead. Nothing in
  that command connected to a database.

## Checks

- `make lint test`: pass; 1680 passed, 1 skipped.
- `make test-integration`: 505 passed, 40 skipped.
- Warehouse: only the new member-key test was run, on the built `gcw_dev`: 1 passed.
- On `gcw_dev`, a throwaway synthetic member: dry run changed nothing; `CONFIRM=1` removed the
  message and the reaction and set consent `no`. The demo rows were then removed. Migration 011 is
  now applied to `gcw_dev`.

## Not verified

- No real-data run. The new ingest line was not seen through Airflow or `real-ingest`.

## Open questions

- `ledger.py` could accept a `no` row for a purged member, so the row need not be deleted after a
  rebuild. It is a protected file, so this needs a brief that allows it.

## Resume log entry

## 2026-12-24 — p4-b3g-purge-member
**Built:** `make purge-member` deletes one person's messages, reactions and derived rows, and later ingests and consent loads cannot bring them back.
**How:** Python, psycopg, a Postgres migration, jsonb rewriting and one transaction rolled back for the dry run.
**Measured:** none
**Unverified:** no real-data run.
