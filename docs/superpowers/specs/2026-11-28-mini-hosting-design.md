# Research Library on the Mini: the inbox on James's phone

*28 November 2026. Decisions marked (James) were his; the rest are my calls.*

## Intent

James wants to read each day's new papers on his iPhone and keep or dismiss them there, from
anywhere, with kept papers ending up in Zotero on his PC without further effort. Today the daily
run, the digests and the keep/dismiss record all live on the PC, so nothing happens when it is
off and nothing is reachable from the phone.

Keep already writes to Zotero's servers through the web API, and desktop Zotero syncs from
there. So a keep made on the Mini reaches Zotero at once whether the PC is on or not. What has to
move is everything else.

## Goals

- **The Mini is home for discovery (James).** The daily run, the digests, the ledger and the
  Saturday email run on the Mini. The PC's copies retire.
- **The whole Streamlit app is served from the Mini (James)** at `papers.lazyeconomist.com`,
  behind James's Cloudflare Access login. Inbox works on the phone as built.
- **A by-day archive.** Pick a date, see that day's digest with each paper marked pending, kept,
  dismissed or expired; Keep and Dismiss live on the pending ones.
- **"Consider this link" on the Inbox page**, since the Claude Desktop tool for it retires.
- **Nothing is lost at the switch.** The PC's `.cache/` (index, embeddings, topic summaries,
  digests, ledger with its 61 pending papers) is copied to the Mini once.
- **The Mini keeps its own library copy current** from Zotero each night, so papers James adds
  on the PC are scored against and not re-suggested.
- **Failures are loud.** A failed nightly job pushes an ntfy alert, as the other Mini jobs do.

## Non-goals

- A phone-first front end. Streamlit as it is; revisit only if it annoys in real use (James).
- Claude Desktop inbox tools that talk to the Mini. They retire on the PC (James); can be
  added later over HTTP with a service token, as cashflowlab does.
- Moving the MCP server. Claude Desktop keeps its library tools (search, ask, topic summaries,
  nearest papers) against the PC's own cache, refreshed by hand as today.
- Syncing caches between PC and Mini after the first copy. Zotero is the only shared state.

## Anti-goals

- **A public page that can write to James's Zotero or spend his API credit.** The container
  port is bound to loopback, the hostname has an Access application, and the app itself refuses
  to serve unless the request carries a valid Access token (below). A forgotten Access policy
  must fail closed.
- **Two inboxes.** After the switch the PC must not run discovery or send the email, and its
  inbox tools and page must say where the inbox went instead of showing stale papers.
- **Secrets in git or in my hands.** James creates `~/apps/papers/.env` on the Mini himself.
- **Surprise spend.** The nightly library refresh calls models only when the Zotero paper count
  has changed.

## Constraints

- The Mini runbook (`MacMiniHosting/mac-mini-hosting-runbook2.md`) is the authority: OrbStack
  containers, one host port per app, dashboard-managed tunnel, `deploy <app>` from PowerShell,
  scheduled work as LaunchAgents in the user session with absolute paths to `docker`.
- Port **8512** (free on the box on 28 Nov; check again before claiming, then add it to the
  runbook table).
- Mini is arm64; the image must build there (`python:3.12-slim`; numpy and pymupdf ship arm64
  wheels).
- The cache lives at `<repo>/.cache` (`analysis.CACHE_PATH`), so in the container it is
  `/app/.cache` and must be a volume or it dies with every deploy.
- `streamlit` is not in `pyproject.toml` today (it is only in the PC's venv). The image needs it
  declared.
- Tests stay offline and green (228 today).

## Approaches

1. **One container for the app, nightly work run into it by a LaunchAgent** (picked). The
   `states` app's shape: `docker compose` serves Streamlit; a LaunchAgent runs a script that
   does `docker exec papers research-admin ...`, logs to `~/apps/papers/logs/`, and pushes ntfy
   on failure. One image, one place the code runs, the same alerting as every other job.
2. A second "runner" container with cron inside (the `brief` shape). Rejected: a second
   service and an in-container scheduler to keep alive, for two short jobs a day.
3. No container: a venv and LaunchAgents (the `macrolake` shape). Rejected: the app is a web
   page behind the tunnel, which the runbook does with containers, and `deploy papers` would
   not work.

## Design

### Container

- `Dockerfile` (python 3.12-slim; installs the package with the `pdf` extra plus streamlit and
  the Access-check dependency), `docker-compose.yml`, `.dockerignore`, as the runbook lays out.
- Service and container name `papers`; `127.0.0.1:8512:8512`; `restart: unless-stopped`;
  `env_file: .env`; `TZ=America/Los_Angeles` so "today" and the 14-day expiry mean the same
  thing they do on the PC.
- `.cache` is a bind mount, `~/apps/papers/cache:/app/.cache`, not a named volume: it has to
  be seeded by `scp` once and backed up by a host script, and a host folder makes both plain.
- `paper_index.md` is written inside the container and not kept; nothing on the Mini reads it.
- `~/apps/papers` is the git clone, so `cache/`, `logs/` and `.jobs.env` go in `.gitignore`
  (`.env` is there already) and `deploy papers` pulls cleanly.
- `.env` is in `.dockerignore`, so the image holds no `.env` and compose's `env_file` and
  `environment` are the only source of settings in the container (the code's
  `load_dotenv(override=True)` finds nothing to override with).

### Access check (fail closed)

- New setting `AUTH_MODE`: `off` (default, the PC) or `cloudflare` (the Mini).
- In `cloudflare` mode `app.py` reads the `Cf-Access-Jwt-Assertion` header from
  `st.context.headers`, verifies it against
  `https://lazyeconomist.cloudflareaccess.com/cdn-cgi/access/certs` with the application's AUD
  tag (`CF_ACCESS_AUD`), and stops with a plain "not signed in" page if it is missing or bad.
  With `AUTH_MODE=cloudflare` and no `CF_ACCESS_AUD` the app refuses to render at all.
- `st.context.headers` needs Streamlit 1.37 or later; declare that floor.
- This is cashflowlab's check, done in Streamlit. PyJWT with its crypto extra is the one new
  dependency.

### Inbox page additions

- **Consider a link.** A text box and button at the top of the Inbox page calling
  `keep.consider_reference`; the outcome ("added to today's inbox", "already in the library",
  or the one-line error) shows the way keep outcomes do. This makes one Haiku call per link.
- **Archive.** A new "Archive" mode after "Inbox": a date picker over `store.digest_dates()`
  (newest first, default the latest with anything in it), the day's stats line, then the same
  cards with a status badge from the ledger. Pending cards keep their buttons; others show
  what happened and when, and a kept card shows its Zotero key.

### Nightly jobs (LaunchAgents on the Mini)

| Label | When | Does |
|---|---|---|
| `com.lazyeconomist.papers.daily` | daily 05:30 | `refresh` (rebuilds only if the Zotero count changed; then `embed --force` and `contents` only if it rebuilt), then `discover` |
| `com.lazyeconomist.papers.weekly` | Saturday 07:00 | `weekly` |
| `com.lazyeconomist.papers.backup` | daily 04:30 | mirror `~/apps/papers/cache` to `~/Dropbox/backups/papers/` |

- One script per job under `deploy/`, modelled on `states/scripts/refresh_states.sh`: absolute
  `/usr/local/bin/docker`, a lock file, a log under `~/apps/papers/logs/`, ntfy push on
  non-zero exit with the log tail, topic in `~/apps/papers/.jobs.env`.
- `research-admin refresh` needs a way to tell the script "I rebuilt" so embed and contents run
  only then. Not an exit code: non-zero means failure to the alerting wrapper. A line on stdout
  or a marker file.
- **A keep must not trigger a rebuild.** Today `keep.append_to_index` adds the paper and bumps
  `unique_papers` but not `total_fetched`, and `refresh` compares the Zotero count with
  `total_fetched`, so the night after any keep would rebuild the index, re-embed the library and
  rewrite topic summaries. Fix: when a keep creates a new Zotero item (status `kept`, not
  `already_owned`), bump `total_fetched` too. The paper is already in the index and the
  embeddings, so nothing is lost. A PDF attachment does not count (`refresh` counts
  non-attachment items).
- The weekly email's footer link becomes `PUBLIC_URL` from `.env` when set
  (`https://papers.lazyeconomist.com`), else the localhost line it has today.

### The PC after the switch

- New setting `INBOX_MOVED_URL` in the PC's `.env`. When set:
  - the six discovery tools in `handlers.py` answer "The inbox now lives on the Mini: <url>"
    and do nothing else;
  - the app's Inbox mode shows the same line as a link instead of the stale list;
  - `research-admin discover` and `weekly` refuse with that line and exit non-zero.
- The Windows tasks "ResearchLibrary Discover" and "ResearchLibrary Weekly" are disabled (not
  deleted) at the switch.
- Kept papers reach the PC's index the way any Zotero addition does: `research-admin refresh`.

### Cutover, in order

1. Build and deploy to the Mini with an empty cache; app reachable on the Mini's loopback only.
2. James: create `.env` on the Mini (Zotero, Anthropic, Voyage, Gmail, `AUTH_MODE`,
   `CF_ACCESS_AUD`, `PUBLIC_URL`), the tunnel route and the Access application (dashboard).
3. Stop the PC tasks, then `scp` the PC's `.cache/` to `~/apps/papers/cache/` (after that
   morning's PC run, so nothing is mid-write), then set `INBOX_MOVED_URL` on the PC.
4. On the Mini, by hand: `research-admin refresh --check` (read-only) then
   `research-admin discover --dry-run`. Then install the LaunchAgents.
5. Check on the phone: sign in, Inbox shows the same pending count, dismiss one, keep one and
   see it arrive in desktop Zotero.
6. Update the runbook: port table and scheduled-jobs table.

Rolling back is: unset `INBOX_MOVED_URL`, re-enable the two Windows tasks, copy the Mini's
`cache/discovery/` back.

### Cost

Nightly: nothing extra on a day the library is unchanged, and a keep made through the app does
not count as a change (above). On a day James added papers in Zotero himself: a Haiku call for
the new papers' topics, a Voyage re-embed of the library (about 750 abstracts), and a Sonnet
summary for each topic that gained a paper. The builder confirms figures against current
pricing and records them in the session notes.

## Left to the builder

- Exact Dockerfile and how streamlit and PyJWT are declared (an `app` extra is my suggestion).
- How `refresh` reports "rebuilt" to the script.
- Caching of the Access certificates and the layout of the "not signed in" page.
- Archive page layout and badge wording.
- Whether the three job scripts share one helper.
- A `deploy/README.md` with the dashboard steps written out for James, as cashflowlab has.

## Later, not now

- Claude Desktop inbox tools against the Mini.
- A phone-first Inbox page.
- An ntfy push each morning when the digest has something marked "keep".
