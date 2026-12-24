# Pending: the redeploy is one command (branch p4-b3-redeploy-command, stacked on #98)

For a later session to fold into STATUS.md, decisions.md, docs/golive.md, CLAUDE.md and resume_log.md.

## STATUS

### Done this session
- serve/redeploy.py (new): `make redeploy` / `gcw redeploy`: preflight, five steps, a fixed-shape summary.
- cli.py, Makefile: the `redeploy` command and target (`SYNTHETIC=1`, `TUNNEL=0`, `FROM=<step>`).
- ci.yml: a redeploy step after the serve-mode step, in the same job.
- CI fix: the two tests in tests/test_redeploy_integration.py started the real dev database through consent-coverage, which CI's integration job cannot do; they now stub that start.
- tests/test_redeploy.py, tests/test_redeploy_integration.py (new), tests/test_cli_dispatch.py.

### Deviations from brief
- `SYNTHETIC=1` ingests with `make e2e`, because the guarded real-data runner refuses the dev env file; its output goes through the same line filter.
- `SYNTHETIC=1` does not check the git checkout, and stands in one synthetic member as owner and a temporary directory for the label directory.
- The consent sentence is "the pages name none of them, and count nothing of those with no answer", not "shown in Others": it stays true if #101 merges.
- The preflight's disk check starts a throwaway container from the database image, because Docker Desktop keeps images on its own disk.
- CI was not watched (the launch prompt said not to).

### Checks (dev stack, synthetic data, 2026-12-24)
- `make lint test`: pass; 1640 passed, 1 skipped, 535 deselected.
- `make test-integration`: pass; 495 passed, 40 skipped.
- dbt tests, inside the synthetic redeploy: PASS=265 WARN=0 ERROR=0.
- `make redeploy SYNTHETIC=1 TUNNEL=0`: ok, exit 0, 275 s by the shell's clock. It took the "a member already used a link" path, because the dev database holds old synthetic usage rows; the new-window path is covered by the integration test and the CI step.

### Not verified
- No run against real data. `make redeploy ENV_FILE=<real env file>` is Ryan's.
- The run with the tunnel on: tests use a stub `tailscale`.
- The CI step has not been run outside CI.

### Open issues
- src/gcwrapped/serve/redeploy.py:441: consent coverage runs before the ingest, so a sender who first appears in the new export is not in its question. They are still in no page until they answer.
- src/gcwrapped/serve/redeploy.py:453: once #101 merges, the consent sentence could also say that `local` senders are not counted.

### Suggested next session
Fold the pending documents; then Ryan's redeploy.

## Decisions

### The redeploy is one command (amends D154 and D158)
`make redeploy ENV_FILE=<file>` checks every precondition at once, then runs consent-coverage, real-ingest, reset-window, go-live and a check of the result (window open, at least one working link, pages `ok`, tunnel up), each through its own function. It prints only lines that wholly match a fixed pattern; the one exception is the `continue:` line, which repeats the ENV_FILE the caller typed.
It asks `Continue? [y/N]`, no answer meaning no, in three cases: senders who answered `local` or have not answered; reset-window refusing because a member used a link (yes keeps the old window); origin unreachable.
A stop names the step, what is public now (asked of Tailscale and Docker, not inferred) and `FROM=<step>`, which repeats the preflight. A stop at the ingest says the old pages may already show some new data.
The free-disk floor is 5 GiB.
Alternative: a shell script or a make target chaining the four commands.
Why: a chain cannot ask about one refusal and stop on every other, cannot say what is public, and passes on whatever the commands print.
Tradeoff: redeploy depends on private helpers of the modules it calls, and on the wording of consent-coverage's count lines.

## Texts for docs/golive.md

Targets table row:
| `make redeploy` | Checks first (env file, checkout on `main` and level with origin, Docker, disk, port, tunnel, invite file, settings), then `consent-coverage`, `real-ingest`, `reset-window`, `go-live` and a check of the result. Asks before going on with senders who have not answered or answered `local`, and before keeping an old window. A stop says what is public and the `FROM=<step>` command to continue with. `SYNTHETIC=1 TUNNEL=0` runs it on gcw_dev. |

## Texts for CLAUDE.md (Commands)
- `make redeploy ENV_FILE=<file> [FROM=step] / SYNTHETIC=1 TUNNEL=0  # the redeploy as one command: preflight, consent-coverage, real-ingest (SYNTHETIC=1: make e2e), reset-window, go-live, check; fixed lines; asks [y/N] before going on where the choice is the owner's; a stop says what is public and how to continue. Real-data runs are Ryan's.`

## Resume log

## 2026-12-24 — p4-b3-redeploy-command
**Built:** One command redeploys serve mode: it checks every precondition, runs consent coverage, ingest, window reset and go-live in order, and on a failure says what is public and how to continue.
**How:** Python (subprocess, contextlib stdout redirection, regex line allowlist), git, Docker Compose, a stub `tailscale` in pytest, a GitHub Actions step on the synthetic stack.
**Measured:** none
**Unverified:** The real-data run, with the Tailscale tunnel on.
