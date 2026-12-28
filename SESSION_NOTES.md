# Session notes

## 2026-12-26: Weekly email moved to me.com; design for inbox top picks

**Done**
- The Saturday email was sent every week but never reached the walsh.nu mailbox: it is in
  Gmail's Sent folder with no bounce, so that mail server takes it and drops or hides it.
  Resent this week's by hand to the me.com address, which arrived, then changed `DIGEST_TO`
  in the Mini's `.env` and restarted the container. Old `.env` saved on the Mini as
  `~/papers.env.before-digest-to-20261226` (holds secrets; delete once happy).
- Counted the nightly log by week: about 1,000 new papers a week fetched, 95 to 100 shown,
  and last week 95 expired unread.
- Tested rules against the 227 keep or dismiss decisions on the Mini (analysis scripts are in
  the session scratchpad, not the repo). Wrote the design:
  `docs/superpowers/specs/2026-12-26-inbox-top-picks-design.md`. Nothing built yet.
- Build: task 1 of 7, the interest score (`discovery/taste.py`, `lean_up`/`lean_down` in `store.DEFAULTS`, `tests/test_discovery_taste.py`).
- Build: task 2, `store.decided_candidates` (past decisions with their papers) and a `bulk` mark on dismiss-all (`store.set_status`, `keep.dismiss_candidates`).
- Build: task 3, `inbox.inbox_view` gives every card its interest and splits the shown cards into `top`, `middle_groups` and `low_groups`, with a tier filter.
- Build: task 4, the Inbox page in `app.py`: Top picks first, the low tier in a closed expander, a Tier filter, reasons on each card, dismiss-all marked as bulk. Seen in Chrome on a local copy of the Mini's inbox (6 top picks, 24 folded, filter works); no button pressed.
- Build: fix to task 4: the page's cached history of decisions was keyed on an underscore argument, which Streamlit ignores, so it would never have refreshed; renamed, with `tests/test_app_cache.py`.
- Build: task 5, the Saturday email (`weekly.build_weekly`): Top picks (up to 30) with reasons, Worth a look by topic, Less likely as counts; new subject line. Read from a copy of the Mini's inbox: 11 top picks of 55, about 19 KB of HTML against 257 KB.
- Build: task 6, the Claude Desktop inbox (`cards.format_inbox`, `get_new_papers` gains `tier`): top picks first, an Interest line on each card, the less likely ones counted.
- Build: task 7, `research-admin taste` (replays past decisions; on the Mini's history it gives top 64%, middle 37%, low 12% kept, as in the design), a `tiers:` line in the nightly log, and the README. 500 tests pass.
- Build: after review (a fresh Sonnet reviewer; nothing critical): the like rule now prepares the history once (`taste.prepare`), so 2,000 decisions against 200 papers takes 0.2s, not about 17s. Page re-checked in a browser: 11 top picks, 18 less likely, as the email and `taste` say. Open for James: a paper with no signal at all counts as less likely; deferred minors are in the final message. 502 tests pass.
- Shipped: pushed and deployed to the Mini on 27 Dec (`8bead48`). Checked there: container up, site answers, `research-admin taste` gives the same tier table on the live history; 12 top, 18 middle, 18 low pending. The live Inbox page was not looked at after sign-in.

**Why**
- James said 100 a week is too many and asked for rules drafted from his history. Four rules
  (like what he has kept, Haiku's verdict, source, topic lean) sort papers into top, middle
  and low: he kept 64%, 37% and 12% of them, against 33% overall.

**Broken / unsure**
- Design approved by James on 26 Dec; build plan written at
  `docs/superpowers/plans/2026-12-26-inbox-top-picks.md` (seven tasks). Not started. The source and topic rules and the cut-offs were chosen
  after seeing all the data, so they will do somewhat worse on new papers.
- 102 of 135 dismissals came in one 12-minute sitting, probably "Dismiss everything shown".
- A code review found that a failed source logs the full request address, including the
  contact email, and a failed night pushes the log tail to ntfy. Not fixed.
- An "AI Digest" email from another app bounced on 6 Dec: addressed to `wealsh.nu`, a typo.

**Next**
- Build top picks from the plan once James has read it and picked how to run it.
- Strip the request address from the "source failed" log line.

## 2026-12-24: OpenAlex gets one retry; the run says what each duplicate check caught

**Done**
- Read the Mini's nightly log for 19 to 23 Dec: all five runs exited 0. On 23 Dec OpenAlex
  refused the request (429), so that source brought nothing; the same happened on 13 Dec.
- `src/research_library/discovery/sources.py`: new `_openalex_get` waits 30 seconds
  (`OPENALEX_RETRY_WAIT`) and asks once more when a request fails. Used by both
  `fetch_openalex` and `fetch_journals`, which now take `sleep`.
- `merge_candidates` and `drop_owned` take an optional `counts` dict. `run.py` logs it:
  "168 fetched, 152 new (9 folded across sources, 5 already held, 2 already seen; the looser
  title match caught 1)".
- Six new tests in `tests/test_discovery_sources.py` and `tests/test_discovery_run.py`.
  467 pass.

**Why**
- OpenAlex only supplies 3 to 6 papers a night, but a single refusal lost all of them.
- The log gave totals only, so there was no way to tell whether the 18 Dec looser title
  match ever catches anything.

**Broken / unsure**
- Journals were not asked for a retry but share the OpenAlex request, so they got it too.
- A second refusal still drops the whole OpenAlex source for the night, as before.
- Pushed and deployed (e183758) on 25 Dec; the site answers, not checked in a browser.
  The retry has not been seen against a real refusal.
- 10 to 15 inbox papers have expired unread every day since 16 Dec.

**Next**
- Read the new log line on the Mini after a few nights.

## 2026-12-18: Discovery's "already held" check uses the looser title match

**Done**
- `drop_owned` in `src/research_library/discovery/sources.py` now matches titles the way the
  library folds its own duplicates (`analysis._title_keys`): the first 60 characters, or the
  whole title with spaces and punctuation removed. So "Self Driving" from a source is caught
  when the library holds "Self-Driving". Applies to both the library check and the
  "already seen" check against the ledger.
- Three new tests in `tests/test_discovery_sources.py` (hyphen vs library, hyphen vs seen,
  long titles differing only at the end stay apart). 459 pass.

**Why**
- The 12 Dec dedup fix only covered the library's own index; discovery could still offer a
  paper already held under a hyphen variant.
- `_title_key` and `candidate_id` are untouched, so stored candidate ids do not change.

**Broken / unsure**
- Checked against the local ledger (199 entries) and index (799 papers): no entry matches
  anything new, so today it changes nothing in practice. The Mini's ledger was not checked.
- Pushed and deployed (e132722); the site answers, not checked in a browser.
- Later the same day: `merge_candidates` (folding the same paper across sources in one run)
  got the same match, with two more tests. 461 pass. Pushed and deployed (19c35a3) on
  19 Dec; the site answers, not checked in a browser.
- 19 Dec: folded the 11 oldest entries of this file (15 Oct to 29 Nov) into History.

**Next**
- Watch the next discovery run: it is the first real test of both title checks.

## 2026-12-13: The PDF step asks twice, so readable papers with no abstract get a summary

**Done**
- Looked at the 51 papers the backfill found nothing for. 15 have no PDF text (5 are web
  pages, 6 are journal items with a DOI but no PDF). 36 had a readable opening and still got
  nothing: Haiku answered "none" for articles that simply print no abstract.
- `read_opening` in `src/research_library/abstracts.py` now asks a second question when the
  first answer is "none": new `summarise_opening`, which offers only a summary or
  "unreadable". The first question is unchanged. Three new tests; 455 pass.
- Tried on the 36 and, as a check, on the 23 papers whose abstract was copied from the PDF:

  | Version | Of the 36, get a summary | Of the 23, still an abstract |
  |---|---|---|
  | As it was | 3 | 22 |
  | One question, reworded (3 tries) | 23 to 35 | 16 to 18 |
  | Two questions | 34 | 22 |
- Plan rebuilt with the two-question step over the 142 papers still blank: 3 abstracts
  copied from the PDF, 122 summaries, 17 with nothing. All written to Zotero (`--apply`, then
  `--apply --summaries`): 3 abstracts, 122 labelled summaries, 9 DOIs, none failed. Of the 307
  papers blank on 12 Dec, 168 now have a real abstract, 122 a summary, 17 nothing.
- Pushed and deployed (f73a4fd), index rebuilt on the Mini and pulled: 799 papers, all 125 of
  today's texts in the index word for word, and a search finds one of the new summaries.
- Committed `docs/superpowers/specs/2026-11-08-topic-briefings-design.md`, the fuller
  November design for briefings that had sat untracked. The 7 Dec file is the stage-one cut.
- `apply_plan` now writes the DOI found for a paper even when its summary is held back
  (one new test, 456 pass; README row says so). Not deployed. The 17 DOIs unwritten on 12 Dec
  are traced: 9 sat on held summaries and went in today; 8 are on item types with no DOI field.

**Why**
- Rewording the single question (calling the third answer "unreadable", with and without
  firmer wording) got the 36 their summaries but turned 4 to 6 real abstracts into
  summaries. Asking twice cannot lose an abstract, because the first question is the same.
- The two still "unreadable" have wrong titles and are front matter: AWMNPQ8I, 438BCGEP.

**Broken / unsure**
- Single runs, and Haiku is not steady: the same paper can flip between runs.
- About 340 Haiku calls went on the trials. No summary was checked against its PDF, and
  about 35 of the 122 speak of "the opening text"; each starts with the summary label.
- What was set: `.cache/zotero-abstract-backfill-20261213-103925.json` and `-104138.json`.
  The 12 Dec plan is kept as `.cache/abstract-backfill-plan-20261212.json`.
- Wrong or cut-off titles in Zotero: AWMNPQ8I, 438BCGEP, 68HLCCHG, 62MQJPJR, LL2I2D4H.

**Next**
1. The 17 still blank: find PDFs for the 6 journal items with a DOI, delete the 5 web pages.
2. Give discovery's "already in the library" check the looser title match.
3. Fix the wrong or cut-off titles in Zotero listed above.

## 2026-12-12: Abstracts written to Zotero; duplicates now fold across a hyphen

**Done**
- PR #2 (abstract backfill) merged and pulled. `research-admin abstracts` run on the PC: 307
  papers looked up, then `--apply` without `--summaries` wrote 165 abstracts and 78 DOIs to
  Zotero, none failed. The 91 Haiku summaries were held back. What was set is listed in
  `.cache/zotero-abstract-backfill-20261212-223433.json`.
- Index and embeddings rebuilt on the Mini (`refresh --force`, `embed --force`), then pulled
  to the PC. 164 of the 165 abstracts are in the pulled index word for word; the other key
  (E7WDSQH7) was folded into its duplicate. A search on wording from a new abstract finds it.
- `deduplicate` in `src/research_library/analysis.py` now folds two records when either the
  old 60-character key or the whole title as letters and digits only is the same, so
  "Self-Driving" and "Self Driving" are one paper. New `tests/test_deduplicate.py` (6 tests,
  the first the index's duplicate folding has had). 452 pass.
- Pushed and deployed (81aca4c): the Mini has PR #2 and the fix. Index rebuilt there again
  and pulled: 799 papers, DT2TSGDT and J3238PUV folded into their twins, and the search
  that showed the paper twice now shows it once.

**Why**
- The search check showed the same paper twice (28K5AZCZ and DT2TSGDT): the old key dropped
  the hyphen but kept the space, so the two titles differed.
- A first try, the first 50 letters and digits alone, was run against the real 887 records
  and wrongly merged "Expected Returns for Private Equity" with "... for Private Real
  Estate", and a book with its Titans Brief. So the new key is the whole title, never cut.
- `_title_key` itself is untouched: discovery hashes it into the candidate ids it stores.

**Broken / unsure**
- The deploy was checked from the container and its log only; the site was not opened in a
  browser (it answers with the Cloudflare Access redirect).
- Both copies of the two folded papers are still in Zotero; only the index folds them.
- 7FD7RAHB's DOI leads to a slightly different title ("Aggregate" for "Macro"); left alone.
- 17 of the 95 DOIs the plan found were not written; not traced. The summaries are written
  from each PDF's opening pages only and none was checked against its paper.
- Discovery's "already in the library" check still uses the old key, so a hyphen variant
  could still reach the inbox.
- This file holds 19 full entries; the rule is 10. The older ones need folding into History.

**Next**
1. Decide on the 91 summaries (`abstracts --apply --summaries`), after reading a sample.
2. Look at the 51 papers nothing was found for, and the 17 DOIs not written.
3. Give discovery's "already in the library" check the looser title match too.

## 2026-12-11: Abstract backfill command (not yet run against Zotero)

**Done**
- Gap measured from the cached index (776 papers): 308 have no abstract, and 265 of those have a
  PDF; 223 have no PDF (56 of them Titans Briefs); 476 have no DOI.
- New `src/research_library/abstracts.py` and `research-admin abstracts [--apply] [--summaries]
  [--limit N] [--no-pdf]`. The default is a dry run: for each paper with no abstract it asks
  Crossref (by DOI, SSRN id or title) and then OpenAlex, and failing that has Haiku copy the
  abstract out of the PDF text already in the full-text store, or write a labelled summary
  where the paper prints none. The plan is saved to `.cache/abstract-backfill-plan.json`.
  `--apply` writes that plan to Zotero, fills only blank fields, and lists what it set in
  `.cache/zotero-abstract-backfill-<date>.json`. README has the row. 32 tests in
  `tests/test_abstracts.py`; 433 pass.
- Trial of the published-record step on the real 308, from a copy of the index, nothing
  written: 137 abstracts (OpenAlex 99, Crossref 38), 95 DOIs, no failed lookups. A random 24
  of the title matches were read against their Crossref records and all 24 were the right
  paper. Of the 171 left, 156 have PDF text for the Haiku step and 15 have nothing to read.

**Why**
- Plan first, apply from the saved plan, so what goes into Zotero is what was read.
- Papers are folded the way the index folds duplicates before looking for blanks. Filling a
  blank copy whose twin has an abstract would change which copy the index keeps, and with it
  the paper's key, topic and PDF text.
- A title match needs the same words and a shared surname; with no authors on the Zotero
  record, a title of five words or more and years within three. A DOI already on the record
  is trusted when the titles agree, and reported (not used) when they do not.
- Crossref holds subtitles apart ("Commercial Real Estate" + "New Paradigm or Old Story?"),
  so title plus subtitle is compared too. Without that, 5 records with correct DOIs were
  reported as pointing at a different paper.
- A paper can have a working-paper DOI and a journal DOI. The DOI comes from the record
  nearest the Zotero year (the journal one on a tie); the abstract from whichever has one.
- OpenAlex's "abstract" for 9 Portfolio Management Research editorials was the author note
  ("1. Bob Jones 1. is Chairman..."). Those are refused, and the trailing "TOPICS:" list that
  70 of the abstracts found carry is cut off.
- The copy check asks for 85% of the words in runs of four or more found in order in the
  PDF's opening. On the real library no published abstract passed against another paper's
  opening (10,506 pairs), and one merged word in a short abstract no longer fails it.
- Crossref allows one search a second: at 0.3s, 25 of 308 lookups got a 429. Now one paper
  a second, with a wait and retry on 429 and 5xx.
- Nothing here touches the cached index. `refresh --force` re-reads Zotero and keeps topics
  and summaries (topic fingerprints are built from keys, not abstracts), then `embed --force`.

**Broken / unsure**
- The Haiku step has only run against a fake client: the session that wrote it had no key.
  Run `research-admin abstracts --limit 20` first and read the plan before the full run.
- `pyproject.toml` says `mcp>=1.0.0`. A fresh install now gets mcp 2.x, where
  `Server.list_tools` is gone, `research_library.server` fails to import and 3 tests fail.
  Seen in a clean environment; not changed here. `mcp>=1.0.0,<2` avoids it.
- 54 papers have an abstract under 150 characters (a line of blurb). Left alone.
- One record's DOI leads to a retitled paper: 7FD7RAHB ("Tradable Macro Risk Factors...",
  Crossref "Tradable Aggregate Risk Factors..."). The dry run reports it.

**Next**
- On the PC: `research-admin abstracts --limit 20`, read the plan, then the full dry run
  (about 10 minutes of lookups plus about 160 Haiku calls), then `--apply`.
- On the Mini: `docker exec papers research-admin refresh --force` and `embed --force`;
  `research-admin pull` on the PC.
- Then `research-admin download` (dry run) to see how many of the papers with no PDF the new
  DOIs open up.

## 2026-12-07: Topic briefings, stage one built

**Done**
- Nightly log read: arXiv returned 22 papers, so the 4-day look-back works. Inbox duplicate
  fix pushed and deployed (4643644).
- Design approved by James: `docs/superpowers/specs/2026-12-07-topic-briefings-design.md`.
  Plan: `docs/superpowers/plans/2026-12-07-topic-briefings.md` (9 tasks).
- New package `src/research_library/briefings/`: `store.py` (files, index, build lock,
  forgiving lookup), `gather.py` (ranking, each paper's text, staleness), `verify.py`
  (word-for-word passage check, verdicts), `write.py` (prompts, JSON reading, cost counting).
  Tests in `tests/test_briefings_*.py`.
- Tasks 5 and 6: `briefings/build.py` (the whole build with injected model and embedding
  calls; failed builds keep their removed claims in the index), commands `research-admin
  briefing "<topic>" [--refresh]` and `briefings` in `cli.py` (the build refuses where
  `PULL_FROM` is set), and `pull.py` now copies the Mini's briefings folder, replacing the
  local one only when every listed briefing arrived. 393 pass.
- Tasks 7 and 8: Claude Desktop tools `get_briefing` and `list_briefings` (read-only,
  `briefings/handlers.py`, declared in `tools.py`); a "Briefings" page in `app.py` with a
  Build box, build status with a Refresh button, the briefing with cite links and the
  passages behind each claim, a stale note with Rebuild, and the removed claims. Builds run
  in a background thread (`build.start_build`). Seen in Chrome against a briefing made from
  the real library by a fake model (no Claude call); page text read, screenshots timed out.
  README lists the two commands. 402 pass.
- Task 9, review (sonnet, fresh context). It found no way for an unchecked claim to be
  stored. Fixed, each with a test that failed first: index updates now take a lock file
  (threads and the CLI could overwrite each other's change); the pull moves the old
  briefings folder aside and puts it back if the swap fails, and no error escapes it;
  `start_build` claims the slug before the thread starts, so a double press cannot start
  two paid builds; a failed rewrite costs only the partial claims; a checker that is down
  is reported as that; a cut-off model reply says so; a damaged briefing file is reported
  by the Desktop tool and replaced by a build; detail passages render as quotes under their
  claim (`build.claims_markdown`). 414 pass.

**Why**
- Built on the Mini, library-only first (James's calls). A Haiku screen decides which papers
  bear on the question because similarity scores cannot tell a thin topic from an absent one
  ("momentum crashes" 0.28 at best, "protein folding" 0.34).
- Passage check lower-cases and rejoins hyphenated line breaks on both sides, a little more
  forgiving than the design's "whitespace and quotes"; a stitched quote still fails.
- Model calls are streamed and follow the repo's pattern (Sonnet writes, Haiku checks). No
  refusal fallback is set; a refusal raises and the build is recorded as failed.

**Broken / unsure**
- No real briefing has been built yet; prompts are untested against the models. The first
  real build needs James's go (about $0.30).
- Haiku checks run one after another; a build may take several minutes.
- Review notes left as they are: the passage shown is real text from the cited paper and the
  checker judged that paper to support the claim, but nothing checks that the passage is the
  supporting part. A one-word topic matches any briefing whose topic contains the word.
- After the review fixes the page loaded without error in Chrome, but I could not confirm by
  eye that the detail passages show as quotes (screenshots time out).

**Next**
- James's go for a push and deploy, then the first real build on the Mini (about $0.30).

## 2026-12-06: Morning pull on the PC; arXiv fetch made sturdier

**Done**
- Pushed and deployed the 4-day arXiv look-back (1bb6362). The 6 Dec nightly had already run
  on the old code (0 arXiv papers); the 7 Dec run is the first real test.
- New Windows scheduled task "ResearchLibrary Pull": daily 6:45am, runs `research-admin
  pull`, output to `.cache/pull.log`, catches up if the PC was off. Run once: all six files
  copied, 776 papers. README notes it. The task lives on this PC, not in git.
- arXiv fetch (`discovery/sources.py`, `discovery/run.py`): retries of the nightly fetch
  now wait 30s then 90s (were 6s and 12s); a refused topic search stops the topic searches
  and keeps what was found, with a line in the log, where before it threw away the q-fin
  papers too; window times are sent in GMT. 3 tests added, 335 pass.
- Inbox duplicate fixed (`sources.drop_owned`): a new paper is also dropped when its title
  matches anything already in the ledger. SSRN re-posted one paper under a new id a day later
  (7741998, then 7744858) and both got in. 1 test added, 336 pass. Not deployed; the two
  copies already in the live inbox are untouched.
- Listed the 13 PDFs with no text (read-only): 11 are 2026 papers kept from the inbox whose
  PDF Zotero has never indexed (indexing happens in the Zotero desktop app, not for files
  added over the API); 2 have unusable text (99XQWW26 a scan, Q5YQFX78 a 2-page table).
- 7 Dec: nightly log read, arXiv returned 22 papers (fix confirmed). Inbox duplicate fix
  pushed and deployed (4643644). Topic briefings redesigned for the Mini, stage one only
  (`docs/superpowers/specs/2026-12-07-topic-briefings-design.md`); waiting on James's approval.
  Nothing built. The 8 Nov design file is still untracked and untouched.

**Why**
- 1 Dec lost every arXiv paper because one of 20 topic searches got a 429 after the main
  search had worked. Short waits did not outlast arXiv's rate limit.
- The inbox's "Consider a link" lookup keeps its short waits so the page does not hang.

**Broken / unsure**
- arXiv changes are not deployed. A night where arXiv refuses the main search still gets 0;
  the look-back picks those papers up the next night.
- The pull task runs only while James is logged in (it uses his ssh key).

**Next**
- Push and deploy the arXiv changes; read the 7 Dec nightly log (check scheduled, 9:07am).
- Restart Claude Desktop after a pull to load the new files.

## 2026-12-05: arXiv was returning almost nothing; search now looks back 4 days

**Done**
- Nightly log checked (read-only): the 5 Dec run finished clean with the new PDFs and
  full-text steps (602 PDFs; store 540 papers, 9,991 passages; 13 PDFs with no text).
- arXiv fetch fixed (`discovery/sources.py`, `ARXIV_LAG_DAYS = 4`): the search now starts 4
  days before the run's window. Test in `tests/test_discovery_sources.py` updated. 332 pass.

**Why**
- The Mini's log showed arXiv at 0 papers on five of six nights. Two were rate-limit errors,
  but the rest were clean zeros. arXiv's search lists a paper only once it is announced, a
  day or more after submission (on 5 Dec the newest q-fin paper listed was 2 days old), so
  a "since the last run" window on the submission date missed nearly everything. About 8
  q-fin papers a day were being lost.
- Same remedy as the journals' 3-day look-back: fetch wider, let the ledger drop repeats.
  Run against arXiv for last night's window: 49 papers, was 0.

**Broken / unsure**
- Not deployed; the Mini still runs the old fetch.
- Papers fetched but not shown re-compete for up to 4 nights (as journals do).
- The window's times are the Mini's local time but arXiv reads them as GMT. Harmless now the
  look-back covers it; not changed.
- The 429/403 rate-limit errors from arXiv will still happen now and then.

**Next**
- Push and deploy (commits 90148fb, 930461e and this one are local only).
- Check the next nightly log for a non-zero arXiv count.

## 2026-12-04: Desktop search, record fixes, email overview, ranking check

**Done**
- Search-inside-the-PDFs (1ba1f1e) pushed and deployed; the two store files copied to the
  Mini's `cache/` and checked with a real search in the container.
- Claude Desktop's `semantic_search` tool now uses the app's ranking (`library_search`), with
  PDF passages when the store exists; results may carry `passage` and `matched`.
  `fulltext.cached_fulltext()` keeps the store in memory until the file changes. The tool's
  two old tests were rewritten for the new behaviour, one added. 318 pass.
- Zotero records fixed (James's say-so): 11 wrong titles replaced with the title read from
  each PDF's first page (e.g. "DAVID CHAMBERS, ELROY DIMSON, AND ANTTI ILMANEN" is now "The
  Norway Model"); garbled authors on TDC7URSY set to Ang and Piazzesi; "Street, Franklin"
  (an address) removed from TNQCTXMF. Old values in
  `.cache/zotero-title-fixes-20261204-before.json`. The `<i>` tags in 27 titles are Zotero's
  own italics, so they stay in Zotero and `app.py` strips them from result headings instead.
- 25 of the 26 kept SSRN papers with no abstract in Zotero now have one, copied from the
  Mini's backfilled digests; "The Making and Meaning of ESG" has none on Crossref.
- Cached index patched for those 36 papers on the PC and the Mini (one-off script; copy kept
  as `library_index.before-resync-20261204.json`), then `embed --force` on both.
- Saturday email opens with "This week in brief": one Haiku call (`weekly.write_overview`)
  writes a paragraph on the week's new papers. A failed call just leaves the section out.
  Tried on the Mini's 61 pending papers (built locally, nothing sent). 323 tests pass.
- Search ranking measured (`search_eval.py`, `research-admin evalsearch`): Haiku wrote 60
  questions, half from abstracts and half from passages in the body of PDFs, saved in
  `eval/search_questions.json`. Paper ranked first: 40 of 60 on abstracts only, 53 of 60 with
  the PDF text (questions from PDF passages: 12 to 25 of 30). It also showed papers with no
  PDF text sinking under near-equal passage matches, so a passage must now beat the abstract
  by 0.03 (`PASSAGE_DISCOUNT`) to replace it. 328 tests pass.
- All four commits pushed and deployed (Mini at ab92bc9); `weekly --dry-run` there shows the
  overview. The Mini's index, embeddings, PDF record and topic summaries copied to this PC
  (old ones in `.cache/before-mini-copy-20261204/`), so Desktop now sees all 776 papers.
- `research-admin pull` (new `pull.py`): copies the Mini's index, embeddings, PDF record,
  topic summaries and PDF text to this PC over scp, from `PULL_FROM` in `.env` (shape in
  `.env.example`). Files land as `<name>.pull` and are swapped in only if the index and
  embeddings both arrive and the index parses. Run for real: 776 papers. 332 tests pass.

**Broken / unsure (4 Dec)**
- The Desktop server reads this PC's `.cache`; the nightly job runs on the Mini, so the PC's
  PDF text store only grows when `research-admin fulltext` is run here.

## History

- 2026-12-03: Search inside the PDFs: `fulltext.py` reads each paper's text from Zotero's
  full-text index, drops reference lists and tables, and embeds ~3,000-character passages
  (`.cache/fulltext.npz`, `fulltext_chunks.json`). `research-admin fulltext`; `nightly` runs
  it. A nightly test once started a real build from pytest; it now stubs both steps.
- 2026-11-30: "Only papers with a PDF" filter on search: `pdfs.py` writes
  `.cache/pdf_keys.json` from one paged Zotero call, `research-admin pdfs` builds it and
  `nightly` refreshes it, so it stays current without an index rebuild.
- 2026-11-29 (evening): Server loads the inbox code at startup (it could hang on first use).
  Saturday email gained "New this week". SSRN papers get abstracts from Crossref
  (`fill_ssrn_abstracts`), with a one-off backfill of 131 stored papers on the Mini. Paper Map
  click holds a paper's links. Search & Ask ranks by meaning (`search.py`).
- 2026-11-29: Live on the Mini: container `papers` on port 8512, papers.lazyeconomist.com behind
  Cloudflare Access, three LaunchAgents (backup 04:30, daily 05:30, Saturday email 07:00), PC
  tasks disabled, `INBOX_MOVED_URL` on the PC. New "journals" source: pm-research.com titles
  from OpenAlex by DOI prefix 10.3905, no login.
- 2026-11-28 (later): App made ready for the Mini: `research-admin nightly`, `access.py`
  (verifies the Cloudflare token), Archive page, "Consider a link" form, Dockerfile, compose
  and `deploy/`. The package is installed editable in the image so the app and the nightly job
  share one cache folder. A keep in the same instant as the 05:30 ledger write can be lost.
- 2026-11-28: Inbox page in `app.py` and `research-admin weekly` (the Saturday email over
  Gmail). Built because the digest went unread when it was only reachable from Claude Desktop.
- 2026-11-20: Categorising hit Haiku's output cap at 748 papers; now streams with a 64K cap.
  Topic list stays fixed on refresh: only new papers go to Haiku, unchanged topics cost no
  model calls, and `refresh --retopic` builds a new list. Past ~2000 papers, batch it.
- 2026-10-23: Paper Map page (d3 graph from the embeddings; links are content similarity, not
  citations) and the `Research Library.bat` launcher. MCP tools `get_nearest_papers` (24 Oct)
  and `get_topic_summary` (27 Oct).
- 2026-10-16 (later still): Daily paper discovery: the `discovery` package, `research-admin
  discover`, six MCP tools, sources arXiv, SSRN and OpenAlex. Fit floors (0.50 with an
  abstract, 0.76 title only) come from one 3-day sample.
- 2026-10-16 (later): Contents page: Sonnet writes a cited overview per topic
  (`contents.py`, `research-admin contents`), cached with a fingerprint so only changed
  topics are rewritten.
- 2026-10-16: Moved all Claude calls to Haiku 5.5 / Sonnet 5.5 (`llm.py` holds the ids and
  `response_text()`); effort set explicitly; a refusal raises `RefusalError`.
- 2026-10-15 (later): PDF downloader fixed (uploads go through `zotero_client.attach_pdf`,
  downloads must start with `%PDF-`, Unpaywall email from `.env`). 25 of 192 PDFs attached;
  the other 167 are mostly paywalled or book summaries.
- 2026-10-15: Progress review; committed the regenerated index (733 papers, 19 topics) and
  started this file. **Quit Claude Desktop before any `pip install -e .`**: it locks the
  running exe and the install half-uninstalls.
- 2026-08-14 — Nine Zotero write tools (add, tag, collect, attach PDF). A live smoke test found
  three bugs mocks had missed (DOI dedup never fired, `parentid=` keyword, attachment filename path).
  Pinned the flaky fulltext test to known papers; batch fulltext now picks papers that have text.
- 2026-04-21 — Semantic search and index-aware MCP tools, unified `research-admin` CLI,
  embeddings switched to voyage-finance-2.
- 2026-04-04 — Initial Zotero MCP server, Streamlit app, full-text access, library index with
  subcategories, PDF downloader, periodic refresh script.
