# Pending documents: p4-b3-invite-messages

Written in place of edits to STATUS.md, decisions.md, resume_log.md, CLAUDE.md and docs/golive.md, because several PRs are open at once. A later session folds these in and deletes this file.

## Decision entries (no D number yet)

## D<n> — 2026-12-23 — invite-links writes a ready-to-paste message for every link (amends D154, D157)
Decision: `invite-links` (and so `go-live`) writes `<invite file stem>-messages.txt` beside the invite file, mode 0600: a fixed first line, one line about marking, then a `### <name> | <chat>` block per link holding one fixed message (`links.MESSAGE`) with the opt-out. A rerun keeps the text of a block whose link is still the member's, replacing only the address; other blocks are fresh or dropped. A block whose link only this file still holds is kept at the end. A file without the first line, one that cannot be decoded, one with a link outside a block and one with two links in a block are refused before anything is issued or replaced. The messages file is replaced before the invite file, both before the commit.
Alternative: match names to links by hand; a "sent" column in the invite file (it is refused as a foreign file); one message per display name (a name is not proof of one person, D156); fresh blocks for a damaged file.
Why: pasting the wrong row sends a member someone else's private card, and the pages no longer show the opt-out (D157). Keeping a block with two links would do the same, and rebuilding it could lose marks or the last copy of a link.
Tradeoff: a second plain-text file holds live links. A change to the message reaches only new links while the old file is there. If only the invite file's write fails, the messages file can hold links that were never committed; the next run drops them.

## docs/golive.md
Replace the `make invite-links` row with:

| `make invite-links` | Issues a link to each eligible member without one and rewrites `GCW_INVITE_FILE` (member name, member id, chat, link) with every working link whose token it holds. Beside it, `<name>-messages.txt` holds a ready-to-paste message for each link: paste one block's message, write SENT in that block and do not delete it. A rerun keeps your marks and edits. It refuses a messages file it did not write, or one with a link outside a block or two links in one. A file written before the `chat` column is read and rewritten with the same links. |

Replace threat model item 5 with:

5. **The invite file and the messages file beside it** hold names and live links in plain text: both stay outside the repo, mode 0600, and anyone who can read either can open every page in it.

## CLAUDE.md
Replace the `make invite-links` line with:

make invite-links [SYNTHETIC=1]  # a link for each eligible member without one; names, ids, chat names and links go to GCW_INVITE_FILE, and a ready-to-paste message per link to <its stem>-messages.txt beside it (both outside the repo, mode 0600; SYNTHETIC=1: a temporary directory), counts to the terminal; a rerun keeps marks and edits in the messages file; an older invite file without chat names is upgraded with the same links (D157)

## docs/resume_log.md

## 2026-12-23 — p4-b3-invite-messages
**Built:** `make invite-links` also writes a ready-to-paste message for each invite link, keeping the owner's marks across reruns (synthetic data).
**How:** Python, psycopg 3, Postgres; atomic file replacement before the transaction commits; blocks matched to stored links by token sha256.
**Measured:** none
**Unverified:** no real-data run.

## STATUS.md sections

### Done this session
- src/gcwrapped/serve/links.py: the messages file (`MESSAGE`, `_blocks`, `_messages_text`, `_replace`); module docstring.
- tests/test_invite_messages.py (new); tests/test_invite_file_failures.py checks both files.

### Deviations from brief
- Also refused, beyond the brief's two cases: a messages file with a link outside a block, or two different links in one block (a deleted heading would otherwise send one member another's link).
- A block starts only at a line shaped `### … | …`, so a `###` note typed inside a block stays in it.
- `safe_text` leaves U+2028 and U+2029, so headings and messages also turn those into spaces.
- The note line and the untitled-chat name are constants beside `MESSAGE`.

### Checks
- make lint: pass. make test: 1568 passed, 1 skipped, 383.46 s.
- make test-integration: 473 passed, 40 skipped (embed and llm services not running, encoder group not installed), 978.53 s.
- dbt tests: not run (no model changed).

### Not verified
- No real-data run. The file appears with the next `make go-live` or `make invite-links`. No message has been pasted from a phone or a Windows editor.

### Open issues
- src/gcwrapped/serve/links.py: a messages file left open in an editor and saved after a rerun overwrites the new one; close it before running `invite-links`.
