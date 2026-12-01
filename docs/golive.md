# Go-live (serve mode)

Decisions: D154 (what is served and how), D155 (what is counted), D156 (details), D157 (no captions, the chat's name), D158 (the window's one restart), D159 (details of both). The manual steps, Tailscale setup included, are in the "Run in your terminal" block of the PR that added this.

## What is served, and to whom

- **Pages:** Wrapped and Activity only. Ask is not part of the serve app, and no model container or model client is involved.
- **Who:** a member whose consent is `yes` and who has a typed message gets one private link, `https://<host>/?k=<token>`. A member is one display name in one thread, the consent ledger's unit, so someone in two threads has two links.
- **What a link shows:** its member's own Wrapped card, and Activity for that thread, each under the chat's name. Activity names members whose consent is `yes`; those who consented for local work only are counted together as "Others"; everyone else is in no count (D128).
- **The chat's name** is the export's thread title: the one on the thread's newest counted message that has one, shown as plain text, and only through a link of that chat. It is shown as it is. In a two-person thread, or a group nobody named, Instagram's title can be people's names, whatever their consent: read the invite file's `chat` column before sending links.
- **No captions** (D157): the pages do not say that topics and mood are model estimates, how consent groups names, or how to opt out. Opt-out is in the consent text members agreed to and in the message that carries each link. Deletion is `make consent-prune`.
- **Never:** message text, questions or answers, eval or grade data.
- **Consent changes** apply when `consent-load` commits: the views read the ledger on every request. The next click on a revoked member's link is refused.

## Path of a request

Phone → Tailscale Funnel relay (passes encrypted bytes) → `tailscaled` on the laptop (TLS ends here) → `127.0.0.1:GCW_SERVE_PORT` → the `serve` container (`dashboard/serve.py`) → `gcwrapped.serve.session` (takes `?k=` off the address bar, keeps its sha256) → `gcwrapped.serve.access.read` → Postgres as `gcw_serve` → `serve.*` views.

## Threat model

1. **A forwarded or leaked link** shows one member's card and one thread's Activity until `revoke-link`; tokens are random 256-bit values, and the database keeps only hashes.
2. **A stranger with the hostname** (it is in public certificate logs) gets one refusal page; refusals are counted; there is no rate limit, so a flood can slow the laptop and grow the usage table.
3. **A bug in Streamlit or the app** runs in a container holding one database password, for a role that reads the serving views (every member's rows in them), inserts usage rows and can change only its own settings and password.
4. **Publishing the wrong thing:** only the `serve` service's port is published, and `tunnel-up` refuses unless that container holds it; a background Funnel outlives restarts, so end with `go-dark`, not `make down`.
5. **The invite file** holds names and live links in plain text: it stays outside the repo, mode 0600, and anyone who can read it can open every page.

Known exposures: `/_stcore/health` and `/_stcore/metrics` (session counts, no member data) answer without a token, and pages may be framed. The site is down while the laptop sleeps. The serve container comes back by itself when Docker restarts, with the same password; the database has no restart policy, so until it is started the pages say they could not be loaded. `serve-down` and `go-dark` remove the container, so it stays down.

## Targets

All take `ENV_FILE=...`; those that touch the database take `SYNTHETIC=1` (gcw_dev only). Each prints fixed lines.

| Target | What it does |
|---|---|
| `make serve-up` | Starts the db and the serve container on 127.0.0.1, applies migrations and sets up `gcw_serve` with a new password. Needs a built warehouse. |
| `make serve-down` | Stops and removes the serve container. |
| `make serve-status` | Says whether serve and the tunnel are up, how many links work and when the last usage row was written. |
| `make invite-links` | Issues a link to each eligible member without one and rewrites `GCW_INVITE_FILE` (member name, member id, chat, link) with every working link whose token it holds. A file written before the `chat` column is read and rewritten with the same links. |
| `make revoke-link MEMBER=<id>` | Revokes that member's link; the next `invite-links` issues a new one if they are still eligible. |
| `make revoke-all` | Revokes every link. |
| `make tunnel-up` | Publishes the serve port with Tailscale Funnel; refuses without the CLI, a login, Funnel or a running serve container. |
| `make tunnel-down` | Turns the public address off. |
| `make tunnel-status` | Says whether the serve port is published. |
| `make go-live` | `serve-up`, `invite-links`, `tunnel-up`, `serve-status`; the first success starts the usage window. `SYNTHETIC=1 TUNNEL=0` runs on this machine only, without Tailscale. |
| `make go-dark` | `revoke-all`, `tunnel-down`, `serve-down`, each tried even if an earlier one fails. `SYNTHETIC=1` narrows only the database: `tunnel-down` still turns off this machine's Funnel, a real one included. |
| `make usage-summary` | Prints the D155 counts and nothing else. |
| `make reset-window` | Deletes the usage window's stored start, so the next `go-live` sets a new one (D158). Refused once any link other than the owner's has loaded a page; refused requests do not count against it. Changes no link. |

## Settings

- `GCW_INVITE_FILE`: required without `SYNTHETIC=1`. It must not exist yet or be one `invite-links` wrote. With `SYNTHETIC=1` it is ignored and the file is `gcw-synthetic-eval-<uid>/invite-links.csv` in the temporary directory.
- `GCW_OWNER_MEMBER`: the owner's member id, from the invite file; `usage-summary` and `reset-window` refuse without it and treat every link under that display name as the owner's.
- `GCW_SERVE_PORT`: default 8601, the dev stack's. A real-data env file must set another one, or `serve-up` and `go-live` refuse.
- `GCW_PUBLIC_URL`: overrides the Tailscale host (`https://….ts.net` or a local `http` address).
- Write absolute paths: make reads the env file, and `$` is make syntax there.

`consent-prune APPLY=1` also deletes the links and usage rows of members who are no longer eligible. It leaves the invite file alone; the next `invite-links` drops their row. Run `usage-summary` knowing that deleted usage rows are no longer counted.
