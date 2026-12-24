# Pending: the usage result writes itself into the documents (branch p4-b3-usage-record, stacked on #102)

For a later session to fold into STATUS.md, decisions.md, docs/golive.md, CLAUDE.md and resume_log.md.

## STATUS

### Done this session
- serve/usage_record.py (new): `make usage-record` / `gcw usage-record`.
- serve/commands.py: four refusal reasons and two line shapes. cli.py, Makefile: the command and target (`SYNTHETIC=1`, `PR=0`).
- tests/test_usage_record.py, tests/test_usage_record_integration.py, tests/usage_record_support.py (new), tests/test_cli_dispatch.py.
- CI fix: merged the #102 branch's test-only fix (3980597, PR #102): two redeploy tests started the real dev database, which CI's integration job cannot do.

### Deviations from brief
- The rows say "links issued", not "links sent out": the database knows a link was made, not that it was sent.
- "How many came back in the second week" is written as active members in days 8-14. The number active in both weeks is not one of D155's counts.
- The percentage, from 5 active members on, is days 8-14 over all active members, rounded down.
- `SYNTHETIC=1` never pushes or opens a PR and labels every row SYNTHETIC.
- Without `SYNTHETIC=1` the command refuses gcw_dev, so synthetic counts cannot be recorded as real.
- The line in docs/plan.md replaces "usage rows still to record"; STATUS.md is not written by the command.
- CI was not watched (the launch prompt said not to).

### Checks (dev stack, synthetic data, 2026-12-24, after the merge)
- `make lint test`: pass; 1657 passed, 1 skipped, 536 deselected.
- `make test-integration` with a `docker` stand-in on PATH that always fails: pass; 496 passed, 40 skipped, no `docker` call.
- `make test-warehouse`: pass; 35 passed, 1 skipped.

### Not verified
- No run against real data, and no real `gh pr create` or `git push` from the command: tests push to a local bare repository and use a stand-in `gh`.

### Open issues
- src/gcwrapped/serve/usage_record.py: "links issued" counts one link per member per thread, while active members are counted by display name (D156), so the two are not a ratio.
- The record is dated in UTC, and its commit is the checkout's HEAD: run it on an up-to-date main.
- After the PR is open, the local branch `usage-record-<date>` stays; it can be deleted once the PR is merged.

## Decisions

### The usage result is written by one command (amends D155 and D164)
`make usage-record ENV_FILE=<file>` refuses until the window is over and once the window is in METRICS.md or on a `usage-record-<start date>` branch. It takes the counts from `usage.read`, writes one METRICS.md "Usage" row, one README "Results at a glance" row and the docs/plan.md status in a new worktree of origin/main, asks `[y/N]`, then commits, pushes and opens the PR. Every sentence is fixed in code and takes only numbers, UTC times and a commit id. A percentage (days 8-14 of active members, rounded down) appears only from 5 active members.
Alternative: copy the counts by hand; write a "came back" count (active in both weeks).
Why: hand copying is where a typing error or a claim nobody counted gets in. A both-weeks count would be a usage number D155 did not fix before launch.
Tradeoff: the README cannot say how many people returned, only how many were active in each week.

## Texts for docs/golive.md

Targets table row:
| `make usage-record` | Once the window is over: writes its counts into METRICS.md, README.md and docs/plan.md in a separate worktree of origin/main, shows the two rows and two resume lines, asks, and opens the PR. `PR=0` leaves the worktree; `SYNTHETIC=1` runs on gcw_dev and never pushes. |

## Texts for CLAUDE.md (Commands)
- `make usage-record ENV_FILE=<file> [PR=0] / SYNTHETIC=1  # the finished window's D155 counts as a PR (METRICS.md, README.md, docs/plan.md), written in a separate worktree of origin/main; refuses while the window is open or once it is recorded; asks [y/N]; SYNTHETIC=1 never pushes. Real-data runs are Ryan's.`

## Resume log

## 2026-12-24 — p4-b3-usage-record
**Built:** One command turns the finished usage window's counts into a pull request against the metrics file and the README.
**How:** Python (subprocess, git worktree, gh CLI), fixed sentence templates, pytest with a local bare git repository and a stand-in `gh`.
**Measured:** none
**Unverified:** The real-data run, including the real push and pull request.
