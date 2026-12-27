# Research Library

A personal Zotero library of investing and finance papers, served to Claude.

- **MCP server** (`research-library`): Claude Desktop reads, searches and writes the Zotero library,
  asks questions answered from the papers, reads the cited topic summaries (`get_topic_summary`),
  finds the papers nearest to one it names (`get_nearest_papers`), and works through the daily
  discovery inbox.
- **Streamlit app** (`app.py`): search by meaning, inside the PDFs as well as the abstracts (with topic, year and has-a-PDF filters), and ask, browse, a Contents page with cited topic summaries,
  and a Paper Map that draws the library as a graph of similar papers. `Research Library.bat`
  launches it; copy it to the desktop.
- **Admin CLI** (`research-admin`): builds and refreshes the cached index, embeddings and summaries,
  fetches PDFs, and runs daily paper discovery.

## Setup

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e .[dev]
copy .env.example .env   # then fill in the keys
```

`.env` needs Zotero API credentials, an Anthropic key, a Voyage key and a contact email
(`UNPAYWALL_EMAIL`, also used for OpenAlex). `.env.example` shows the shape.

Quit Claude Desktop before any `pip install -e .`: it runs `research-library.exe` as an MCP server,
Windows locks a running exe, and the install aborts halfway.

Claude Desktop config (`%APPDATA%\Claude\claude_desktop_config.json`):

```json
"research-library": {
  "command": "C:/Users/james/PycharmProjects/ResearchLibrary/.venv/Scripts/research-library.exe"
}
```

## Admin commands

| Command | What it does |
|---|---|
| `research-admin refresh [--force\|--check\|--retopic]` | Rebuild the library index from Zotero when the paper count changed. The topic list stays fixed: papers keep their topics, Haiku sorts only new papers into the existing ones, and Sonnet re-summarises only topics whose papers changed. `--retopic` works out a new topic list from scratch |
| `research-admin embed [--force]` | Recompute voyage-finance-2 embeddings from the cached index |
| `research-admin links` | Regenerate `paper_index.md` |
| `research-admin contents [--force]` | Write the cited topic summaries for the app's Contents page |
| `research-admin download [--download] [--limit N]` | Find free PDFs for papers that have none (dry run by default) |
| `research-admin discover [--days N] [--force-queries] [--dry-run]` | Daily paper discovery (below) |
| `research-admin taste` | Check the inbox's top, middle and low tiers against past decisions: each kept or dismissed paper is scored using only the decisions before it, and the share kept in each tier is printed, with how many pending papers sit in each tier now. Reads only; no model calls |
| `research-admin abstracts [--apply] [--summaries] [--limit N] [--no-pdf]` | Fill in abstracts that Zotero records lack. Without `--apply` nothing is written to Zotero: each paper with no abstract is looked up on Crossref (by DOI, SSRN id or an exact title match, checked against the authors) and OpenAlex; failing that, Haiku copies the abstract out of the paper's own PDF text, and the copy is kept only if it is found in that text; where the paper prints none, Haiku writes a short summary, labelled as one. The plan goes to `.cache/abstract-backfill-plan.json` to be read. `--apply` writes that plan to Zotero, filling only fields that are still blank (a found DOI too, on item types that have the field) and listing what it set in `.cache/zotero-abstract-backfill-<date>.json`; summaries are written only with `--summaries`, though a DOI found for such a paper is written either way. Afterwards run `refresh --force` and `embed --force` where the index is built, then `pull` on the PC |
| `research-admin pdfs` | Record which papers have a PDF in Zotero, for the search page's filter (the nightly job does this) |
| `research-admin fulltext [--limit N]` | Read the text of PDFs from Zotero's full-text index, cut it into passages and embed them, for searching inside the papers. Only papers not yet in the store are read, so the first run does the whole library (about $1 of Voyage calls) and later runs only new papers (the nightly job does this) |
| `research-admin evalsearch [--make N]` | Score the search ranking: for each saved question (`eval/search_questions.json`, written by Haiku from sampled papers) report where its paper lands, on abstracts only and with the PDF text |
| `research-admin briefing "<topic>" [--refresh]` | Build a briefing on a topic from the library: the closest papers are read (abstract plus the most relevant PDF passages), Claude drafts it, and every claim is checked word for word against the paper it cites before it is stored in `.cache/briefings/`. Calls Claude (about $0.30). Run it on the Mini; it refuses where `PULL_FROM` is set. The web app's Briefings page has the same Build button |
| `research-admin briefings` | List the stored briefings |
| `research-admin pull` | On the PC: copy the Mini's index, embeddings, PDF record and PDF text here over scp (`PULL_FROM` in `.env`), so Claude Desktop sees the papers kept on the Mini. Nothing is replaced unless the index and embeddings both arrive. A Windows scheduled task ("ResearchLibrary Pull", 6:45am daily) runs it each morning and logs to `.cache/pull.log` |
| `research-admin all [--force]` | refresh, embed, links, contents in order |

Every command logs to `.cache/refresh_log.txt`.

## Daily paper discovery

Each morning `research-admin discover` searches arXiv (all of q-fin plus keyword searches),
SSRN's finance working-paper feed, OpenAlex, and every journal from Portfolio Management Research
(pm-research.com: JPM, Financial Data Science, Fixed Income and the rest, found on OpenAlex by
the publisher's DOI prefix, no login needed) for papers posted since the last run, drops anything
the library owns, scores each candidate against the library's embeddings, picks about three per
followed topic, has Haiku summarise them, and writes a digest under `.cache/discovery/`. Nothing is
added to Zotero by the run.

In the app, the **Inbox** page lists the pending papers, grouped by topic with filters for
recommendation and topic, and has Keep and Dismiss buttons on each one. It does the same job as
the Claude Desktop tools below.

In Claude Desktop:

- "What's new?" calls `get_new_papers`: the inbox of pending papers, grouped by topic, each with an
  id, summary, fit score, nearest owned papers and a recommendation. Top picks come first and
  the less likely papers are counted; "show me the less likely ones" asks for `tier="low"`.
- "Keep the second and fourth" calls `keep_new_papers`: files them in Zotero as preprints with the
  topic as a tag, tries to attach the PDF, and folds them into the cached index and embeddings.
- `dismiss_new_papers` drops the rest; unanswered papers expire after 14 days.
- "Consider this link" calls `consider_paper` for a DOI, arXiv or SSRN link someone sent.
- `get_followed_topics` / `set_followed_topics` choose which topic areas to search.

Schedule it once with PowerShell (runs at 06:30, catches up if the PC was asleep):

```powershell
$action  = New-ScheduledTaskAction -Execute "cmd.exe" -Argument '/c cd /d C:\Users\james\PycharmProjects\ResearchLibrary && .venv\Scripts\research-admin.exe discover' -WorkingDirectory 'C:\Users\james\PycharmProjects\ResearchLibrary'
$trigger = New-ScheduledTaskTrigger -Daily -At 06:30
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName "ResearchLibrary Discover" -Action $action -Trigger $trigger -Settings $settings -Description "Daily paper discovery for the research library"
```

### Top picks

Every pending paper gets an interest score from four rules (`discovery/taste.py`): how like it
is to the papers already kept or dismissed (the ten most similar decided papers), Haiku's
keep or skip verdict, where it is from (journals up, arXiv's maths-heavy sections down), and
its topic (`lean_up` and `lean_down` phrases in the follow settings). Three points or more is a
**top pick**, under half a point is **less likely**, the rest sit in the middle. The Inbox page,
the Saturday email and `get_new_papers` all lead with top picks and fold the less likely papers
away, counted and one step from view; each card says why it is ranked where it is. The score is
worked out when the inbox is viewed, so each keep or dismiss changes it. "Dismiss everything
shown" counts as half a dismissal. Nothing is dismissed automatically, and the nightly pick of
up to 15 papers is unchanged. `research-admin taste` reports how the tiers have matched past
decisions. Design: `docs/superpowers/specs/2026-12-26-inbox-top-picks-design.md`.

### Saturday email

`research-admin weekly` emails what is waiting: the counts, a short written overview of the week's
new papers (one Haiku call), the top picks in full (up to 30, each with a link, the reasons and
one line of its summary), the middle tier by topic (a link and one line each), the less likely
papers as a count per topic, and last week's kept, dismissed and
expired. It sends through Gmail, so `.env` needs `GMAIL_USER`, `GMAIL_APP_PASSWORD` (a Google
[app password](https://myaccount.google.com/apppasswords)) and optionally `DIGEST_TO`.
`research-admin weekly --dry-run` prints the email and sends nothing. No email goes out when
nothing is pending.

```powershell
$action  = New-ScheduledTaskAction -Execute "cmd.exe" -Argument '/c cd /d C:\Users\james\PycharmProjects\ResearchLibrary && .venv\Scripts\research-admin.exe weekly' -WorkingDirectory 'C:\Users\james\PycharmProjects\ResearchLibrary'
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Saturday -At 07:00
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
Register-ScheduledTask -TaskName "ResearchLibrary Weekly" -Action $action -Trigger $trigger -Settings $settings -Description "Saturday email of the research library's discovery inbox"
```

## On the Mini

The app can also run on the Mac Mini at `https://papers.lazyeconomist.com`, behind Cloudflare
Access, with the daily run, the inbox and the Saturday email living there instead of on the PC
(`research-admin nightly` is its daily job). [`deploy/README.md`](deploy/README.md) has the
steps, the settings and the rollback.

## Tests

```powershell
python -m pytest -q
```

Tests marked `integration` call the live Zotero API; the rest run offline.

## Notes

`SESSION_NOTES.md` is the running log of what changed and why. Design documents live under
`docs/superpowers/specs/`.
