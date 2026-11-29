# Research Library on the Mac Mini

The app runs in one container (`papers`, port 8512, loopback only) behind the Cloudflare tunnel
at `https://papers.lazyeconomist.com`, gated by Cloudflare Access. The Mini is home for the daily
paper run, the inbox and the Saturday email. `MacMiniHosting/mac-mini-hosting-runbook2.md` is the
authority for how the Mini works; this file is only what is particular to this app.

| | |
|---|---|
| Folder on the Mini | `~/apps/papers` (a clone of this repo) |
| Container | `papers`, `127.0.0.1:8512`, restarts itself |
| Data | `~/apps/papers/cache` (mounted at `/app/.cache`): index, embeddings, digests, ledger |
| Logs | `~/apps/papers/logs` |
| Secrets | `~/apps/papers/.env` (the app) and `~/apps/papers/.jobs.env` (ntfy topic), both untracked |
| Update | `deploy papers` from PowerShell on the PC |

## 1. First deploy

Check the port is still free (the runbook's table has been wrong before):

```bash
for p in $(seq 8510 8515); do lsof -nP -iTCP:$p -sTCP:LISTEN >/dev/null 2>&1 && echo "$p BUSY" || echo "$p free"; done
```

```bash
mkdir -p ~/apps/papers && cd ~/apps/papers
git clone git@github.com:jhcwalsh/ResearchLibrary.git .
mkdir -p logs
```

Leave `cache/` alone: Docker creates it empty at first start, and step 5 replaces it with the
PC's data.

## 2. The two settings files (James, by hand)

`~/apps/papers/.env`:

| Key | Value |
|---|---|
| `ZOTERO_API_KEY`, `ZOTERO_LIBRARY_ID`, `ZOTERO_LIBRARY_TYPE` | as in the PC's `.env` |
| `ANTHROPIC_API_KEY`, `VOYAGE_API_KEY` | as in the PC's `.env` |
| `UNPAYWALL_EMAIL` | as in the PC's `.env` |
| `GMAIL_USER`, `GMAIL_APP_PASSWORD`, `DIGEST_TO` | as in the PC's `.env` |
| `CF_ACCESS_TEAM_DOMAIN` | `lazyeconomist` |
| `CF_ACCESS_AUD` | the AUD tag from step 4 (the app shows nothing until this is set) |
| `PUBLIC_URL` | `https://papers.lazyeconomist.com` |

`AUTH_MODE` is not in this file: `docker-compose.yml` sets it to `cloudflare`, so the sign-in
check is on unless that line is changed on purpose.

Do **not** set `INBOX_MOVED_URL` here. That one belongs on the PC (step 6).

`~/apps/papers/.jobs.env`:

```
NTFY_TOPIC=<the topic the other Mini jobs push to, or a new one>
```

## 3. Start it

```bash
cd ~/apps/papers && docker compose up -d --build
curl -sI http://localhost:8512/_stcore/health | head -1          # HTTP/1.1 200 OK
docker exec papers python -c "from research_library.analysis import CACHE_PATH; print(CACHE_PATH)"
#   must print /app/.cache/library_index.json  (anything else: the app and the jobs use different folders)
docker exec papers date                                          # Pacific time
```

## 4. Cloudflare (James, dashboard)

Menu names as the runbook recorded them on 17 Oct 2026.

**Tunnel route.** Networking → Tunnels → the tunnel → Published application routes → Add:
subdomain `papers`, domain `lazyeconomist.com`, path empty, type **HTTP**, URL `localhost:8512`.

**Access application.** Access controls → Applications → Create new application → Self-hosted →
Public DNS → destination `papers` + `lazyeconomist.com`. Create the policy **from inside the
application flow**, not from the Policies page: an Allow policy with selector *Emails* and your
address as the value. Set both the selector and the value; a policy saved with an empty rule
denies everyone without complaint.

**AUD tag.** On the application's **Additional settings** tab. Put it in `.env` as
`CF_ACCESS_AUD`, then `docker compose up -d --force-recreate` so the container picks it up.

Check from anywhere without your login, for example the PC's PowerShell:

```powershell
curl.exe -sI https://papers.lazyeconomist.com | Select-Object -First 3    # a 302 to cloudflareaccess.com, never a 200
```

## 5. Move the data across (once)

Do this before using the app on the Mini for anything: the copy replaces whatever is there.
After the PC's morning run has finished, on the PC:

```powershell
Disable-ScheduledTask -TaskName "ResearchLibrary Discover"
Disable-ScheduledTask -TaskName "ResearchLibrary Weekly"
ssh jameswalsh@JHCW-mini.local "cd ~/apps/papers && /usr/local/bin/docker compose stop && rmdir cache"
scp -r C:\Users\james\PycharmProjects\ResearchLibrary\.cache jameswalsh@JHCW-mini.local:~/apps/papers/cache
ssh jameswalsh@JHCW-mini.local "cd ~/apps/papers && ls cache cache/discovery | head -20 && /usr/local/bin/docker compose up -d"
```

`rmdir` only removes an empty folder. If it refuses, something has already been written on the
Mini: stop and look before copying over it. The `ls` should show `library_index.json`,
`embeddings.npz` and, under `discovery`, `seen.json` and the digests, not a nested `.cache`.

## 6. Retire the PC's inbox

Add to the PC's `.env`:

```
INBOX_MOVED_URL=https://papers.lazyeconomist.com
```

Restart Claude Desktop. "What's new?" and the local app's Inbox and Archive pages then only say
where the inbox went, and `research-admin discover`, `weekly` and `nightly` refuse on the PC.

## 7. Scheduled jobs on the Mini

First a rehearsal that writes nothing (the discover line still makes its usual calls to score
what it finds, a few cents):

```bash
docker exec papers research-admin refresh --check
docker exec papers research-admin discover --dry-run
docker exec papers research-admin weekly --dry-run
```

Then install the three LaunchAgents:

```bash
cd ~/apps/papers
cp deploy/com.lazyeconomist.papers.*.plist ~/Library/LaunchAgents/
for j in daily weekly backup; do launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.lazyeconomist.papers.$j.plist; done
launchctl kickstart gui/$(id -u)/com.lazyeconomist.papers.backup && sleep 5 && ls ~/Dropbox/backups/papers/current
```

| Label | When | Runs |
|---|---|---|
| `com.lazyeconomist.papers.backup` | daily 04:30 | `deploy/backup.sh`: mirrors `cache/` to `~/Dropbox/backups/papers/current` |
| `com.lazyeconomist.papers.daily` | daily 05:30 | `deploy/job.sh daily nightly`: refresh if Zotero changed, then discover |
| `com.lazyeconomist.papers.weekly` | Saturday 07:00 | `deploy/job.sh weekly weekly`: the email |

Each logs to `~/apps/papers/logs/<task>.log` and pushes to ntfy on a non-zero exit. Run one by
hand with `~/apps/papers/deploy/job.sh daily nightly`. Remove one with
`launchctl bootout gui/$(id -u)/<label>`.

## 8. Check on the phone

Sign in at `https://papers.lazyeconomist.com`. The Inbox shows the count the PC had. Dismiss one
paper; keep one and watch it arrive in desktop Zotero at its next sync; Archive shows both with
their new status.

Then add port 8512 and the three jobs to the runbook's tables.

## Rolling back

1. Remove `INBOX_MOVED_URL` from the PC's `.env` and restart Claude Desktop.
2. `Enable-ScheduledTask` for "ResearchLibrary Discover" and "ResearchLibrary Weekly".
3. Copy the Mini's `~/apps/papers/cache/discovery/` back over the PC's `.cache\discovery\`, so
   decisions made on the phone are not lost.
4. On the Mini: `launchctl bootout` the three jobs and `docker compose down`.

## Things that will bite

- **Stale lock.** A job killed mid-run leaves `logs/<task>.lock`. The scripts clear one older
  than three hours themselves; delete it by hand to rerun sooner.
- **"Not signed in" for you.** The AUD tag in `.env` does not match the Access application, or
  the container was not restarted after `.env` changed.
- **The Saturday email comes from the Mini only.** If one also arrives from the PC, its Windows
  task is still enabled.
- **A keep while the 05:30 job is writing.** Both rewrite the ledger file; a keep in that minute
  could be overwritten. It would show as pending again; keep it again.
