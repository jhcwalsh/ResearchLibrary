# Session notes

## 2026-11-28: Inbox page for the discovery papers

**Done**
- `src/research_library/discovery/inbox.py`: pure helpers for the page. `inbox_view` filters the
  pending papers by recommendation and topic, groups them by topic (newest first, then fit) and
  counts how many expire at the next run; `keep_message` turns a keep result into one sentence;
  `clean_title` strips HTML tags and entities; `days_left` uses the run's own `EXPIRE_DAYS`.
- `tests/test_discovery_inbox.py` (6 tests). 210 offline tests pass.
- `app.py`: new "Inbox" mode, second in the sidebar. Header count, recommendation and topic
  filters, a bordered card per paper (`render_inbox_card`) with Keep and Dismiss, and "Dismiss
  everything shown" behind a confirm tick. README has a line on it.
- Checked in Chrome: 62 pending, 10 expiring at the next run, cards grouped by topic, an SSRN
  title with `&amp;` shows as "S&P".
- Spec and plan: `docs/superpowers/specs/2026-11-28-inbox-page-design.md`,
  `docs/superpowers/plans/2026-11-28-inbox-page.md`.

**Why**
- The digest was only reachable by asking Claude Desktop "What's new?", so it went unread: 62
  pending, 115 expired, 15 kept, 7 dismissed on the day. The page calls the same keep and dismiss
  functions as the Desktop tools, so the two cannot drift.

**Broken / unsure**
- Keep, Dismiss and bulk dismiss were not clicked in the browser: they change the real inbox and
  Zotero. The functions behind them are tested; the button wiring is not.
- Papers found before the 20 Nov topic rename carry old topic names. Keeping one files it in
  Zotero but it only joins the cached index at the next `research-admin refresh`; the page says so.
- Discovery fetched nothing on 28 Nov and 5 papers on 27 Nov. Probably Thanksgiving; check Monday.

**After review, same day**
- Three fixes from an independent review, each with a test (213 pass): a paper sent in again
  after the run listed it no longer shows twice (it would have crashed the page with a duplicate
  button key); brackets and spaces in a paper's URL no longer break the title link; the
  "dismiss all" tick is tied to the exact list shown, so it cannot survive a filter change.
- Left alone (minor): a summary containing markdown renders as markdown; a paper with no authors
  shows its raw title in the facts line; the button click handlers have no test.

**Saturday email, same day**
- `research-admin weekly [--dry-run]` (`discovery/weekly.py`, `cli.py`): counts, the "keep"
  papers with links and summaries, what expires before the next email, counts per topic for the
  rest, and last week's kept / dismissed / expired. Plain text and HTML, no model calls, nothing
  sent when nothing is pending. Sends through Gmail over SSL with an app password.
- `.env.example` has `GMAIL_USER`, `GMAIL_APP_PASSWORD`, `DIGEST_TO`. James's address stays in
  `.env`, not in git (the repo is on GitHub).
- Windows task "ResearchLibrary Weekly" registered: Saturdays 07:00, start when available.
  First run 5 Dec. README has the command.
- `tests/test_discovery_weekly.py` (10 tests, fake SMTP); 223 pass. Dry run on the real inbox
  printed: 62 waiting, 8 recommended, 45 expiring before the next email.
- Spec: `docs/superpowers/specs/2026-11-28-weekly-email-design.md`.
- **Not done:** no real email has been sent. `.env` has no Gmail settings yet, so until James
  adds them the task logs "not sent: set GMAIL_USER, GMAIL_APP_PASSWORD" and exits 1.

**Email review, same day**
- Independent review of the email, nothing critical. Fixed, each with a test (228 pass): the SMTP
  connection has a 30 second timeout (a dead network would have hung until the task was killed,
  with no log line); only http(s) links are linked, in the email and on the Inbox page; a fit
  score stored as text no longer breaks the email or the page (`inbox.fit_of`); "Last week" looks
  back six days so last Saturday's morning is not counted twice; an app password pasted with any
  kind of spaces still works.
- Left alone (minor): the "keep" list is not capped and carries full summaries, so a big week
  makes a long email; the recipient address is written to `.cache/refresh_log.txt` (not in git).

**Mini hosting: designed and planned, same day (nothing built yet)**
- James wants the inbox on his iPhone. Decided with him: the Mini becomes home for the daily run,
  the inbox, and the Saturday email; the whole Streamlit app is served at
  papers.lazyeconomist.com behind Cloudflare Access; the PC's inbox (Windows tasks, local Inbox
  page, Claude Desktop inbox tools) retires and points at the Mini.
- Keep already writes to Zotero's web API, so a keep on the Mini reaches desktop Zotero by its
  own sync. No PC-side reconciling is needed.
- Spec `docs/superpowers/specs/2026-11-28-mini-hosting-design.md` (approved), plan
  `docs/superpowers/plans/2026-11-28-mini-hosting.md` (7 tasks; task 7 is the cutover and waits
  for James to say deploy).
- Found while designing: a keep bumps `unique_papers` but not `total_fetched`, so the next
  `refresh` thinks the library changed and rebuilds everything. True on the PC today. Task 1.
- Watch out: the image must install the package editable, or the app and the nightly job would
  use two different cache folders.
- Email: James tested `research-admin weekly` for real at 22:38; Gmail accepted it.

**Mini build, same day (code only; nothing deployed)**
- Task 1: a keep that creates a new Zotero item now raises `total_fetched` too, so the next
  refresh does not rebuild everything (`keep.py`). New `research-admin nightly [--dry-run]`:
  refresh, then embed and contents only if it rebuilt, then discover; a failed step does not stop
  the rest, and the exit code says whether any failed (`cli.py`, `tests/test_cli_nightly.py`).
- Task 2: `src/research_library/access.py`. With `AUTH_MODE=cloudflare` the app verifies the
  Cloudflare Access token itself (PyJWT, team `lazyeconomist`, the application's AUD tag) and
  shows nothing without one; any failure, including an unreachable certificate endpoint or a
  misspelt mode, refuses. Unset or `off` (the PC) is unchanged. New `app` extra in
  `pyproject.toml` (streamlit>=1.37, pyjwt[crypto]). Checked in Chrome with a second copy on
  port 8599: only "Not signed in" shows. `tests/test_access.py` signs real tokens (11 tests).
- Task 3: `INBOX_MOVED_URL` (for the PC after the switch). When set, the six Claude Desktop
  inbox tools and the app's Inbox page only say "The inbox now lives on the Mini: <url>", and
  `research-admin discover / weekly / nightly` log that and exit 1. Tests clear the setting
  (`tests/conftest.py`) so the PC's `.env` cannot change test results.
- Task 4: a "Consider a link" form at the top of the Inbox page (`inbox.consider`, one Haiku
  call per link, same outcomes as the Claude Desktop tool). `PUBLIC_URL` makes the Saturday
  email's footer link straight to the Inbox there.
- Task 5: "Archive" page after Inbox. Pick a day (defaults to the latest with papers), see its
  fetch counts and each paper marked kept / dismissed / expired with the date and Zotero key;
  pending ones keep their buttons (`inbox.archive_view`, `first_nonempty`, `status_caption`).
  Checked in Chrome: 26 Nov shows the paper James kept, with its key. The first look showed it
  as "Kept 29 Nov" because the ledger stores UTC; decisions are now dated in local time.
- Task 6: `Dockerfile`, `docker-compose.yml` (container `papers`, 127.0.0.1:8512, cache bind
  mount, Pacific time), `.dockerignore`, and `deploy/`: `job.sh` and `backup.sh` (shared
  `lib.sh`: lock, log, ntfy on failure, a lock older than 3 hours is cleared), three LaunchAgent
  plists (backup 04:30, daily 05:30, Saturday email 07:00) and `deploy/README.md` with every
  cutover step, James's dashboard steps and the rollback. `tests/test_deploy_job_script.py`
  drives `job.sh` under Git Bash with stub docker and curl (5 tests). 266 pass.
- **Not verified:** the image has never been built (no Docker on the PC); the first build is on
  the Mini at cutover. The plists parse but have not been loaded by launchd. `backup.sh` has no
  test of its own (it shares `lib.sh` with `job.sh`).

**Next**
- Cut over when James says deploy: `deploy/README.md`, and task 7 of the plan.
- Monday: check discovery fetched papers again after the holiday.

## 2026-11-20: Library update, and a fix to categorisation

**Done**
- `research-admin all` failed at categorising: Haiku hit its 16K output cap (`stop_reason: max_tokens`)
  on 748 papers. `categorize_papers` in `analysis.py` now streams with `max_tokens=64000` and effort
  `low`. Reran: 832 Zotero items → 748 unique papers, 20 topics, embeddings, `paper_index.md` and
  all 20 topic summaries rebuilt. 185 offline tests pass.

**Why**
- The single JSON answer grows by one line per paper, so it was always going to outgrow 16K. The SDK
  needs streaming for a cap that high. Low effort is enough for labelling papers and leaves more room
  for the answer.

**Broken / unsure**
- The topic list is rebuilt from scratch on every refresh, and the names did change this time (19 old,
  20 new). Checked: all 20 new topics are followed (nothing was unfollowed). Discovery's saved search
  queries are stored under the old names, so tomorrow's run writes new ones (a few cheap Haiku calls).

**Next**
- Past ~2000 papers, split categorisation into batches against a fixed topic list.

**Later the same day: topic list stays fixed on refresh**
- `build_index` now keeps the cached topics: papers keep their topic, only new papers go to Haiku
  (`assign_to_categories`, must pick an existing name, falls back to the first topic otherwise),
  and a topic whose papers are unchanged keeps its summary and subtopics without any model calls. A
  topic whose papers have all left the library is dropped. `research-admin refresh --retopic` (or no
  cache) still builds a new topic list. Changed topics get new subtopics, whose names can still
  change. Topics are never split or added automatically, so use `--retopic` when one gets too big.
- `tests/test_fixed_topics.py` (6 tests); 191 offline tests pass. `refresh --force` live: 20 topics
  kept, 0 new papers, 0 model calls.

## 2026-10-23 — Paper Map and a desktop launcher

**Done**
- `Research Library.bat` in the repo root: copy it to the desktop and double-click. It cds to the
  repo (absolute path, edit `APP_DIR` if the repo moves), checks the venv exists, and runs
  `streamlit run app.py` on the default port 8501 with the browser opening. Tested from the real
  desktop folder (`D:\OneDrive\Desktop`): the app answered HTTP 200.
- New "Paper Map" page in `app.py`, second in the sidebar. A d3 force-directed graph of the whole
  library (or one topic): each paper is a dot coloured by topic and sized by its links; a line joins
  it to its *k* most similar papers above a similarity floor, both from `embeddings.npz`. Hover
  shows title and citation and lights up the neighbours, click opens the paper (DOI, URL, else
  Scholar), drag and zoom work, the legend fades topics, and a text box rings papers matching a
  title or author. Under the map, "Pick a paper" lists its 12 nearest papers with scores and topics.
- `src/research_library/linkmap.py` (`build_link_graph`, `nearest_papers`: pure functions over the
  two caches) and `src/research_library/mapview.py` (the HTML/JS template, d3 7.9.0 from cdnjs,
  light and dark colours via `prefers-color-scheme`). Spec in `docs/superpowers/specs/`.
- `tests/test_linkmap.py` (5 tests). 175 offline tests pass. Checked in Chrome on the dark theme:
  map, hover, highlight and the nearest-papers list.
- 24 Oct: new MCP tool `get_nearest_papers` (key, limit) in `tools.py` wraps `linkmap.nearest_papers`:
  the starting paper, then neighbours best first with score, topic, authors, year and link, plus a note
  that similarity is content not citation. 4 tests in `test_semantic_tools.py`; 179 pass. Claude Desktop
  sees it after a restart. README mentions the map, the launcher and the tool.
- 27 Oct: MCP tool `get_topic_summary` (topic name or unique fragment) returns the cached Contents-page
  summary: overview, subtopic notes with counts, start-with papers, a `citations` map (key -> cite, title,
  link) for every bracketed key, and a `stale` flag when the papers changed since it was written.
  `list_categories` now says `has_topic_summary`. 6 tests; 185 pass. Live: all 19 topics have summaries.

**Why**
- "A graphical interface that links the research papers": the session notes already named the
  cross-paper linkage map as the next project, and the embeddings make it free (no model calls).
  Defaults of 4 links per paper and a 0.55 floor give 2082 links over 733 papers with 30 unlinked,
  which reads as clusters rather than a hairball; the sliders let James thin or thicken it.

**Broken / unsure**
- Edges are content similarity, not citations; the caption says so. The map needs internet for
  the d3 script. The iframe picks light or dark from the OS, not from Streamlit's own theme
  setting, so a forced Streamlit theme that differs from the OS would mismatch.
- The faded-neighbour opacity on hover (0.15) is a guess; may want to be lighter on the dark theme.

**Next**
- Try `get_topic_summary` and `get_nearest_papers` from Claude Desktop after a restart.
- Possibly a 2D layout from the embeddings themselves (UMAP) instead of a force layout, if the
  clusters are worth reading spatially.

## 2026-10-16 (later still) — Daily paper discovery

**Done**
- New `research_library.discovery` package (store, sources, scoring, summaries, run, keep, cards, handlers),
  `research-admin discover`, six MCP tools (get_new_papers, keep_new_papers, dismiss_new_papers, consider_paper,
  get/set_followed_topics), preprint support in `zotero_client`, and the repo's first `README.md`. Design and
  plan under `docs/superpowers/`. 173 tests pass.
- Sources: arXiv (q-fin firehose plus one keyword query per topic, HTTPS with a retry), SSRN's listing feed
  (binding 203, titles only: no source carries SSRN abstracts within days of posting), OpenAlex (abstracts,
  mostly journals). OpenAlex has almost no recent SSRN papers and SSRN alert emails do not reach the connected
  Gmail, so those routes were dropped.
- Scoring: per-topic fit, floors calibrated on a 3-day window. With-abstract candidates that belonged scored
  0.49-0.61 (floor 0.50); title-only ones score higher across the board and the relevant ones sat at 0.78-0.83
  (floor 0.76). Within a topic candidates rank by margin over their own floor so SSRN titles do not crowd out arXiv.
- First real run: 297 fetched, 292 new, 15 shown across 10 topics. The inbox renders through `get_new_papers`
  and the cards read well. Scheduled task "ResearchLibrary Discover" runs daily at 06:30 and catches up after sleep.

- Review fix pass (fresh reviewer, no critical findings): keep marks the ledger right after the Zotero write and survives index or embedding failures, so a retry never double-files; consider_paper answers in a sentence on any failure, strips a `doi:` prefix from page meta tags, and puts a previously dismissed paper back in the inbox; the inbox reads only digests with pending entries and vectors are stored at 6 dp; follow.json persists only explicit settings and is re-read before the run saves it; all JSON and npz writes are atomic. 183 tests pass.
**Why**
- James wants the library to feed itself: a daily digest he approves from Claude Desktop, with kept papers
  folded into Zotero and the cached index without a paid rebuild.

**Broken / unsure**
- Floors come from one 3-day sample; watch the first week. SSRN cards have no abstract, so Haiku can only say
  why the title fits. arXiv keyword queries find little in a 1-day window; the q-fin firehose carries the load.
- `consider_paper` on a generic URL depends on publisher citation meta tags. Keeping a paper changes its topic
  fingerprint, so the Contents page shows the "summary predates" caption until `research-admin contents` runs.
- Not yet tried end to end: keeping a paper from Claude Desktop against the live Zotero library.

**Next**
- Tomorrow in Claude Desktop: "what's new", keep one, check it in Zotero and in semantic search.
- The second project: the cross-paper linkage map and topic summaries over MCP.

## 2026-10-16 (later) — Contents page with cited topic summaries

**Done**
- New `src/research_library/contents.py`: Sonnet 5.5 writes, per index category, a 150-250 word
  overview, a note per subtopic and 3-6 "start with" papers, citing Zotero keys in square brackets.
  Cached in `.cache/topic_summaries.json` (gitignored with the rest of `.cache/`) with a fingerprint,
  so a topic is only rewritten when its papers or subtopic grouping change. Four topics run in parallel;
  the file is saved after each one finishes.
- `research-admin contents [--force]` in `cli.py`; `all` now runs it last.
- `links.py`: `paper_link` helper (DOI, else URL, else Scholar search) shared with the app.
- `app.py`: "Contents" is now the first sidebar mode. Filterable topic list on the left; on the right
  the overview with `[KEY]` citations rendered as linked "Ilmanen et al. 2020" names, the start-with
  list, and an expander per subtopic (newest first). Warns when a summary predates the topic's papers.
- `tests/test_contents.py` (9 tests). 133 tests pass.
- Live run wrote all 19 topics in about 50 seconds, none failed. Checked in a browser: overview,
  subtopic expander, a topic with no subcategories, and the filter all render.

**Why**
- The Library Index page is a flat list; this gives a newcomer a way in to each topic, with every
  claim traceable to a paper.

**Broken / unsure**
- Many citations show "n.d." because the year is missing in Zotero. Papers with no author show the
  title twice ("Margin of Safety · Margin of Safety n.d."). Both are data quality, not code.
- Summary quality has had one read-through, not a careful check against the papers.

**Next**
- Fill in missing years and authors in Zotero for the Titans Brief items, then `research-admin contents --force`.
- Consider an MCP tool that returns a topic summary so Claude Desktop can use them too.

## 2026-10-16 — Switched to Claude Haiku 5.5 / Sonnet 5.5

**Done**
- All 7 Claude calls moved from Haiku 4.5 / Sonnet 4.6 to `claude-haiku-5-5` / `claude-sonnet-5-5`
  (`app.py`, `analysis.py`, `tools.py`). New `src/research_library/llm.py` holds the IDs and `response_text()`.
- Effort set explicitly: low for keywords, category rescue and summaries; medium for categorising,
  subcategories and answers. Small `max_tokens` caps (50, 300, 512, 1024) raised to leave room for thinking.
- New `tests/test_llm.py`; the `ask_library` test mocks now return a thinking block first. 124 tests pass.
  One live call to each model checked out.

**Why**
- The 5.5 models think by default, so every `content[0].text` read would have hit an empty thinking block.
- Refusals now raise a clear `RefusalError` instead of a confusing empty answer.

**Broken / unsure**
- No server-side refusal fallback for the Sonnet calls: SDK 0.101 has no `fallbacks` parameter (needs 1.x).
- Categorisation quality on the new models is untested until the next `research-admin refresh --force`.

## 2026-10-15 (later) — PDF downloader fixed

**Done**
- `research-admin download` dry run: 192 papers have a DOI/URL but no PDF (59 with a DOI, 123 URL only).
- `downloads.py`: uploads now go through `zotero_client.attach_pdf`. The old `attachment_simple` call
  sends the full path as the filename, which Zotero rejects, so every upload would have failed.
- Unpaywall contact email now comes from `UNPAYWALL_EMAIL` in `.env` (was `research@example.com`);
  unset means Unpaywall is skipped with one warning. Added to `.env.example`.
- `cli.py`: console logging no longer crashes on titles a cp1252 console can't print (e.g. λ).
- New `tests/test_downloads.py` (8 tests). Downloads must now start with the `%PDF-` signature, so an HTML error page labelled octet-stream is never attached. Installed bs4 directly, not via reinstall, to avoid the exe lock.

- Real run: **25 of 192 PDFs attached** (11 Unpaywall, 10 page scrape, 3 direct, 1 DOI page),
  167 found no PDF, 0 rejected by Zotero. Spot-checked two in Zotero: named files with md5, so stored.

**Why**
- Reuse the August-verified attach path rather than fix a second copy of it.

**Broken / unsure**
- PDFs uploaded through the API have no full text until Zotero desktop syncs and indexes them.
  Embeddings use title + abstract only, so they are unaffected.

## 2026-10-15 — Progress review, index refresh committed

**Done**
- Reviewed the state of the repo. All 111 tests in `tests/` pass.
- Committed the 13 Oct regenerated `paper_index.md`: 543 → 733 papers, 15 → 19 categories.
  Machine Learning & AI in Finance is now the largest category (145 papers).
- Started this file. Pushed the 4 commits that were waiting (voyage-finance-2 switch to full-text fetch fix).

**Why**
- The index rebuild was sitting uncommitted, and nothing since April was on the remote.
- Checked whether the semantic cache was stale before committing: `refresh --check` reports
  817 Zotero items both cached and live, and `embeddings.npz` holds 733 papers / 19 categories,
  all built together at 13 Oct 22:36. So no rebuild was needed.

- Later: reinstalled the package so `research-admin` works, and deleted the five dead root
  `test_*.py` scratch scripts (untracked) plus their `.gitignore` lines.

**Broken / unsure**
- `research-admin.exe` had never been written because Claude Desktop runs `research-library.exe`
  as an MCP server, and Windows locks a running exe, so pip aborted halfway. **Quit Claude Desktop
  before any `pip install -e .`** or the install half-uninstalls and leaves a `~esearch_library` folder.
- This repo has no `.claude/hooks/require-session-notes.sh`, so the notes rule is not enforced here.

**Next**
- The 167 papers with no free PDF are mostly paywalled or book summaries; attach those by hand in Zotero if wanted.

## History

- 2026-08-14 — Nine Zotero write tools (add, tag, collect, attach PDF). A live smoke test found
  three bugs mocks had missed (DOI dedup never fired, `parentid=` keyword, attachment filename path).
  Pinned the flaky fulltext test to known papers; batch fulltext now picks papers that have text.
- 2026-04-21 — Semantic search and index-aware MCP tools, unified `research-admin` CLI,
  embeddings switched to voyage-finance-2.
- 2026-04-04 — Initial Zotero MCP server, Streamlit app, full-text access, library index with
  subcategories, PDF downloader, periodic refresh script.
