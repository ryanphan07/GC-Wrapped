# Go-live (serve mode)

Decisions: D154 (what is served and how), D155 (what is counted), D156 (details), D157 (no captions, the chat's name), D158 (the window's one restart), D159 (details of both), D160 (whose Funnel it is; the database's restart policy), D175 (what the tunnel commands read), D176 (no uploads, no swap), D178 (serve-up's order, the window in usage-summary), D179 (sessions kept 12 hours), D180 (what the labels say), D181 (the first HTML's title and robots tag), D182 (the messages file), D183 (the page check), D184 (no pan or zoom on the charts), D185 (how the link between pages looks), D186 (the window in go-live and serve-status), D187 (the token stays in the address), D188 (only `yes` senders are counted), D189 (`redeploy`), D190 (`usage-record`), D191 (`purge-member`). The manual steps, Tailscale setup included, are in the "Run in your terminal" block of the PR that added this.

## What is served, and to whom

- **Pages:** Wrapped and Activity only. Ask is not part of the serve app, and no model container or model client is involved.
- **Who:** a member whose consent is `yes` and who has a typed message gets one private link, `https://<host>/?k=<token>`. A member is one display name in one thread, the consent ledger's unit, so someone in two threads has two links.
- **What a link shows:** its member's own Wrapped card, and Activity for that thread, each under the chat's name. Activity names and counts only members whose consent is `yes`, and the card's share is of their messages; those who consented for local work only, like everyone else, are in no count.
- **The chat's name** is the export's thread title: the one on the thread's newest counted message that has one, shown as plain text, and only through a link of that chat. It is shown as it is. In a two-person thread, or a group nobody named, Instagram's title can be people's names, whatever their consent: read the invite file's `chat` column before sending links.
- **No captions** (D157): the pages do not say that topics and mood are model estimates, how consent groups names, or how to opt out. Opt-out is in the consent text members agreed to and in the message that carries each link. Deletion is `make consent-prune` (what was derived) or `make purge-member` (the person's messages too, D191).
- **Between the two:** each page has one labeled link to the other, a bordered full-width row fixed at the bottom, because a phone keeps the page list closed; a refusal or failure page has none.
- **Never:** message text, questions or answers, eval or grade data.
- **Consent changes** apply when `consent-load` commits: the views read the ledger on every request. The next click on a revoked member's link is refused.

## Path of a request

Phone → Tailscale Funnel relay (passes encrypted bytes) → `tailscaled` on the laptop (TLS ends here) → `127.0.0.1:GCW_SERVE_PORT` → the `serve` container (`dashboard/serve.py`) → `gcwrapped.serve.session` (reads `?k=`, leaves it on the address, keeps its sha256 in the session) → `gcwrapped.serve.access.read` → Postgres as `gcw_serve` → `serve.*` views.

## Threat model

1. **A forwarded or leaked link** shows one member's card and one thread's Activity until `revoke-link`; tokens are random 256-bit values, and the database keeps only hashes. The token stays in the address bar (D187), so it is also in browser history and in any screenshot or copied address.
2. **A stranger with the hostname** (it is in public certificate logs) gets one refusal page; refusals are counted; there is no rate limit, so a flood can slow the laptop and grow the usage table.
3. **A bug in Streamlit or the app** runs in a container holding one database password, for a role that reads the serving views (every member's rows in them), inserts usage rows and can change only its own settings and password.
4. **Publishing the wrong thing:** only the `serve` service's port is published, and `tunnel-up` refuses unless that container holds it and Funnel is off or already points at it; a background Funnel outlives restarts, so end with `go-dark`, not `make down`.
5. **The invite file and the messages file beside it** hold names and live links in plain text: both stay outside the repo, mode 0600, and anyone who can read either can open every page in it.
6. **Uploads:** the serve app refuses every file (upload limit 0) and its container has 1 GB of memory and no swap, so a stranger cannot store files on the laptop; a flood of sessions or requests is still not limited.

Known exposures: `/_stcore/health` and `/_stcore/metrics` (session counts, no member data) answer without a token, and pages may be framed. The site is down while the laptop sleeps. The database and the serve container come back by themselves when Docker restarts, serve with the same password. `serve-down` and `go-dark` remove the serve container, so it stays down; `make down` removes both.

## Whose Funnel it is (D160)

Funnel is one setting of the whole machine: the public HTTPS address proxies to one local port, whatever env file or target set it. `tunnel-up`, `tunnel-down` and the tunnel steps of `go-live` and `go-dark` read `tailscale funnel status --json` first. That is the whole serve config: the background one, and one for each `tailscale funnel` or `tailscale serve` running in a terminal (without `--bg`). All of them count, and so does a `tailscale serve` open to the tailnet only, which holds the same address.

| What port 443 serves, public or tailnet-only | `tunnel-up`, `go-live` | `tunnel-down`, `go-dark` |
|---|---|---|
| nothing, or only proxies to this env's `GCW_SERVE_PORT` | act | act |
| anything else, a raw TCP forward included | refuse; `go-live` before anything starts | print `tunnel: skipped (another port)` and leave it |
| cannot be read | refuse | refuse; `go-dark` still revokes every link and removes the serve container, then says `go-dark: failed` |

So pass the same `ENV_FILE` to all of them: without the real env file, `tunnel-down` sees the real Funnel as another port's. If `GCW_SERVE_PORT` changed while a Funnel was up, or the status cannot be read and the address must go, run `tailscale funnel reset` by hand; it wipes the whole serve config, other projects' settings included.

A Funnel running in a terminal belongs to that terminal, and no target stops it. If it publishes this env's port, `tunnel-down` and `go-dark` fail and say the Funnel could not be turned off: stop it in that terminal, then run the target again. Tailscale Services entries are not read; this project makes none.

## Targets

All take `ENV_FILE=...`; those that touch the database take `SYNTHETIC=1` (gcw_dev only). Each prints fixed lines. After any `make dbt-build` while links are live, run `make serve-status` and read the `pages` line.

| Target | What it does |
|---|---|
| `make serve-up` | Starts the db and the serve container on 127.0.0.1, applies migrations and sets up `gcw_serve` with a new password, then checks inside the container that the pages can read their data and record a visit; refused if not. Needs a built warehouse. |
| `make serve-down` | Stops and removes the serve container. |
| `make serve-status` | Says whether serve and the tunnel are up, how many links work, when the last usage row was written, the usage window (`window start`, `window end`, `window: open` or `over`; `not started`; `unknown` if it cannot be read) and whether the pages can read their data and record a visit (`pages: ok`, `failed`, `unknown` or `down`). |
| `make invite-links` | Issues a link to each eligible member without one and rewrites `GCW_INVITE_FILE` (member name, member id, chat, link) with every working link whose token it holds. Beside it, `<name>-messages.txt` holds a ready-to-paste message for each link: paste one block's message, write SENT in that block and do not delete it. A rerun keeps your marks and edits. It refuses a messages file it did not write, or one with a link outside a block or two links in one. A file written before the `chat` column is read and rewritten with the same links. |
| `make revoke-link MEMBER=<id>` | Revokes that member's link; the next `invite-links` issues a new one if they are still eligible. |
| `make revoke-all` | Revokes every link. |
| `make tunnel-up` | Publishes the serve port with Tailscale Funnel; refuses without the CLI, a login, Funnel or a running serve container, while the HTTPS address serves something else, or if its status cannot be read. |
| `make tunnel-down` | Turns the public address off if it serves only this env's serve port; leaves anything else alone. Refuses if the status cannot be read, and fails if the address stays public, as with a Funnel running in a terminal. |
| `make tunnel-status` | Says whether the serve port is published. |
| `make go-live` | `serve-up`, `invite-links`, `tunnel-up`, `serve-status`; the first success starts the usage window. A later one leaves it, and says so if it is over: page loads are then not counted (`make reset-window`, then `go-live`, if no link has been used). Stops before the tunnel and the window if the page check in `serve-up` does not pass. `SYNTHETIC=1 TUNNEL=0` runs on this machine only and changes nothing in Tailscale. |
| `make go-dark` | `revoke-all`, `tunnel-down`, `serve-down`, each tried even if an earlier one fails. With `SYNTHETIC=1` the database is gcw_dev and `tunnel-down` still goes by the port: a Funnel pointing at another env's serve port stays up. |
| `make usage-summary` | Prints `window start`, `window end` (both UTC), `window: open` or `window: over`, then the D155 counts. It prints while the window is open too; read the counts as final only once it says `over`. |
| `make reset-window` | Deletes the usage window's stored start, so the next `go-live` sets a new one (D158). Refused once any link other than the owner's has loaded a page; refused requests do not count against it. Changes no link. |
| `make redeploy` | Checks first (env file, checkout on `main` and level with origin, Docker, disk, port, tunnel, invite file, settings), then `consent-coverage`, `real-ingest`, `reset-window`, `go-live` and a check of the result. Asks before going on with senders who have not answered or answered `local`, and before keeping an old window. A stop says what is public and the `FROM=<step>` command to continue with. `SYNTHETIC=1 TUNNEL=0` runs it on gcw_dev. |
| `make usage-record` | Once the window is over: writes its counts into METRICS.md, README.md and docs/plan.md in a separate worktree of origin/main, shows the two rows and two resume lines, asks, and opens the PR. `PR=0` leaves the worktree; `SYNTHETIC=1` runs on gcw_dev and never pushes. |

## Settings

- `GCW_INVITE_FILE`: required without `SYNTHETIC=1`. It must not exist yet or be one `invite-links` wrote. With `SYNTHETIC=1` it is ignored and the file is `gcw-synthetic-eval-<uid>/invite-links.csv` in the temporary directory.
- `GCW_OWNER_MEMBER`: the owner's member id, from the invite file; `usage-summary` and `reset-window` refuse without it and treat every link under that display name as the owner's.
- `GCW_SERVE_PORT`: default 8601, the dev stack's. A real-data env file must set another one, or `serve-up` and `go-live` refuse. It is also what makes a Funnel this env's (D160).
- `GCW_PUBLIC_URL`: overrides the Tailscale host (`https://….ts.net` or a local `http` address).
- Write absolute paths: make reads the env file, and `$` is make syntax there.

`consent-prune APPLY=1` also deletes the links and usage rows of members who are no longer eligible. It leaves the invite file alone; the next `invite-links` drops their row and their block in the messages file. Run `usage-summary` knowing that deleted usage rows are no longer counted.
