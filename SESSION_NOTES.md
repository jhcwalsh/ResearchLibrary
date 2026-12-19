# Session notes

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

## 2026-12-03: Search inside the PDFs

**Done**
- PDF filter (42d9bf9) pushed and deployed; `research-admin pdfs` run on the Mini (602 PDFs).
- New `fulltext.py`: reads each paper's text from Zotero's full-text index, cuts off the
  reference list, drops tables and garbled passages, cuts the rest into ~3,000-character
  passages and embeds them. Store: `.cache/fulltext.npz` (vectors) and
  `.cache/fulltext_chunks.json` (passages). A build only reads papers not yet stored.
- `research-admin fulltext [--limit N]`; `nightly` runs it after `pdfs` (not on `--dry-run`).
- `library_search(..., fulltext=)`: a paper is scored on its best passage when that beats its
  abstract, and the result carries the passage's best sentence. Search & Ask has a "Search
  inside the PDFs" checkbox (on by default once the store exists) and shows the passage.
- Local build: 540 papers, 9,991 passages, about $1 of Voyage calls, 30 minutes. Seen in
  Chrome on a local copy. 317 tests pass.

**Why**: reference lists made every paper citing a famous title match it, and tables matched
at random, so both are left out. Zotero's index saves downloading and parsing PDFs.

**Broken / unsure**
- While adding the nightly step, a nightly test that did not stub it started a real build
  from pytest (about 50 papers embedded before I stopped it). The test now stubs both steps.
- Ranking with passages was checked by eye on five queries, not measured.
- 7 PDFs have no text in Zotero's index; an appendix after the references is not searched.

**Next**
- Deploy, then copy the two store files to the Mini (or pay about $1 to rebuild there).

## 2026-11-30: "Only papers with a PDF" filter on search

**Done**
- Search commit 7830197 pushed and deployed to the Mini; real searches run in the live
  container ranked by meaning.
- New `pdfs.py`: one paged Zotero call lists attachments and writes `.cache/pdf_keys.json`,
  the keys of papers with a PDF. `research-admin pdfs` builds it; `nightly` runs it before
  discover (skipped on `--dry-run`; a failure is logged and discover still runs).
- `library_search` takes `with_pdf`; Search & Ask shows an "Only papers with a PDF" checkbox
  once the record exists. README updated. Tests: `tests/test_pdfs.py` (3), one in
  `test_search.py`, nightly tests updated for the new step. 302 pass.
- Local: 602 PDF keys, 547 of the 749 indexed papers have one. Checkbox seen in Chrome on a
  local copy (page text read; screenshots timed out).

**Why**: the index is rebuilt only when the paper count changes, so PDFs get their own small
file that can be refreshed nightly without a rebuild.

**Broken / unsure**
- A paper kept from the inbox with a PDF is not in the record until the next nightly run.
- One library record has the authors' names as its title (Chambers, Dimson, Ilmanen).

**Next**
- On the Mini, run `research-admin pdfs` once after deploying, or wait for the nightly job.
- Full-text (PDF) search remains the next search step.

## 2026-11-29 (evening): Server startup fix, week's papers in the email

**Done**
- Claude Desktop restarted and checked: a fresh copy of the server answers "What's new?" with
  the moved message.
- `server.py` now loads the inbox code (and so numpy) when the server starts.
  New test `tests/test_server_startup.py`.
- Saturday email has a "New this week" section (`discovery/weekly.py`): every pending paper
  that arrived this week and is not already in "Recommended to keep", grouped by topic, with
  a link and the first sentence of its summary. "Everything else" no longer counts them.
  No model calls. One existing test's expected email changed to match. 281 tests pass.
- SSRN papers now get abstracts. Cause: SSRN's feed carries none and its pages refuse scripts,
  so all 32 SSRN papers in the last 14 digests had no abstract and no summary, and were
  scored on the title alone. `sources.fill_ssrn_abstracts` asks Crossref (DOI
  10.2139/ssrn.<id>, 40 per request) after de-duplication and before scoring; `run.py` calls
  it and logs "abstracts: N of M". Live: 134 of 139 papers from the last five days filled.
  286 tests pass. Pushed and deployed to the Mini.
- Backfill on the Mini (one-off script in the container, digests copied first to
  `~/apps/papers/logs/discovery-before-backfill-20261129`): of 136 stored papers with no
  summary, 131 now have an abstract and a Haiku summary; 5 have no abstract anywhere. None of
  the 136 was pending; they were kept, dismissed or expired. Topic and fit were left as scored.
- Paper Map (`mapview.py`): a click now holds a paper's links so the pointer can visit the
  papers it joins; a bar names the held paper (link) with a Release button; click again or
  on empty space lets go; double-click opens a paper (a single click used to). Seen working
  in Chrome on a local copy. Pushed and deployed.
- Search & Ask now ranks by meaning (new `search.py`, `library_search`): the query is embedded
  and scored against the library's embeddings, with boosts for the query's words in the
  title, authors and abstract (a surname-only query puts that author first). Each result
  shows relevance, topic, where the words matched and the best-matching abstract sentence.
  Topic and year filters added. Falls back to a word match if Voyage is unreachable, and to
  Zotero's keyword search when there is no index. Seen in Chrome. 297 tests pass. Not pushed.
  No "has PDF" filter: the index does not record which papers have a PDF.
- SSRN's feed has nothing approved since 26 Nov (Thanksgiving), which explains the zeros.

**Why**
- Loading numpy inside the first inbox call hung for as long as the server's input pipe sat
  idle (seen in a stack dump, with a plain-pipe test client on Windows). Not seen in Claude
  Desktop itself, but the fix is cheap and removes the risk.

**Next**
- Monday: read `~/apps/papers/logs/daily.log` on the Mini for the first nightly run.

## 2026-11-29: Live on the Mini

**Done**
- Pushed master; cloned to `~/apps/papers` on the Mini; image built first time; container
  `papers` up on 127.0.0.1:8512 (cache path, Pacific clock and sign-in refusal all checked).
- Cloudflare (driven in James's browser at his request): Access application `papers` with an
  email Allow policy `papers-me`; tunnel route papers.lazyeconomist.com to localhost:8512.
  Without a login every path, including `/_stcore/*`, redirects to the Cloudflare sign-in.
- Mini `.env` copied from the PC by James, plus team domain, public URL and the AUD tag.
  `.jobs.env` uses the same ntfy topic as the other Mini jobs.
- PC tasks "ResearchLibrary Discover" and "Weekly" disabled. `.cache` copied over with the
  container stopped: 49 files, ledger identical (44 pending, 25 kept, 7 dismissed, 123 expired).
- Rehearsals in the container passed (refresh --check, discover --dry-run, weekly --dry-run).
  Three LaunchAgents loaded; the backup ran and wrote 49 files to Dropbox.
- Runbook (`MacMiniHosting`) has port 8512 and the three jobs.
- Phone check passed (James); `INBOX_MOVED_URL` is in the PC's `.env`; CLI and local app say the
  inbox moved. Claude Desktop still needs a full quit and reopen to pick it up.
- New discovery source "journals": every pm-research.com journal (JPM, JFDS, JFI, JAI and the
  rest), fetched whole from OpenAlex by DOI prefix 10.3905 (`sources.fetch_journals`,
  `journal_doi_prefixes` in the follow settings). No login: James asked for his pm-research
  credentials to be added and that was declined; titles and abstracts are public, the PDF stays
  behind his subscription. Looks back 3 extra days because OpenAlex lists articles a day or
  two late; "Practical Applications" digests are left out. 278 tests pass; a live call
  returned 9 papers for the past week, 8 with abstracts.

**Broken / unsure**
- Earlier today, now done: James's phone check, and `INBOX_MOVED_URL` in the PC's `.env`. Until that line
  is in, the PC's Inbox page still works on a stale copy.
- `refresh --check` says Zotero has 10 more items than the index, so tonight's 05:30 run will
  rebuild (Haiku sorts the new papers, Sonnet redoes the changed topics). First real run of the
  job on the Mini; cost not measured yet.
- The PC's last three runs fetched almost nothing from arXiv and SSRN (holiday weekend?); the
  Mini's rehearsal also got 0 from both. Check Monday.
- The Mini runs Streamlit 1.67, the PC 1.41; pages not yet looked at on the Mini with a login.

**Next**
- James: add the PC line, restart Claude Desktop, do the phone check.
- Monday: read `~/apps/papers/logs/daily.log` for the first nightly run and its cost.

## 2026-11-28 (later): The app is ready for the Mini, not yet deployed

**Done**
- Decided with James: the Mini becomes home for the daily run, the inbox and the Saturday email;
  the whole app is served at papers.lazyeconomist.com behind Cloudflare Access; the PC's inbox
  retires. Spec and plan in `docs/superpowers/` (`2026-11-28-mini-hosting*`); steps, settings and
  rollback in `deploy/README.md`.
- `research-admin nightly` (refresh, then embed and contents only after a rebuild, then discover).
  A keep now raises `total_fetched`, so it no longer sets off a full rebuild the next night.
- `access.py`: with `AUTH_MODE=cloudflare` the app verifies the Access token itself and shows
  nothing without one. New `app` extra (streamlit>=1.37, pyjwt[crypto]).
- `INBOX_MOVED_URL` (for the PC after the switch): inbox tools, Inbox and Archive pages and
  `discover / weekly / nightly` only say where the inbox went.
- Inbox page: "Consider a link" form. New Archive page: a day's digest with what became of each
  paper. `PUBLIC_URL` puts the public link in the Saturday email.
- `Dockerfile`, `docker-compose.yml` (container `papers`, 127.0.0.1:8512, `./cache` mount),
  `deploy/job.sh`, `backup.sh`, `lib.sh` and three LaunchAgent plists (backup 04:30, daily 05:30,
  Saturday email 07:00), with lock, log and ntfy on failure.
- 272 offline tests pass. Sign-in check, Archive and the Consider form seen in Chrome.

**Why**
- Keep writes to Zotero's web API, so a keep on the Mini reaches desktop Zotero by its own sync;
  only the run, the digests and the ledger had to move.
- The package is installed editable in the image: the cache path comes from the package's own
  location, and a normal install would give the app and the nightly job different cache folders.
- An independent review found nothing critical. Fixed from it: `AUTH_MODE` is set in the compose
  file so the check cannot be forgotten; atomic writes use a temp file each; the index is written
  atomically; the backup refuses to mirror a cache with no ledger.

**Broken / unsure**
- The image has never been built (no Docker on the PC) and the plists have never been loaded.
- A keep in the same instant as the 05:30 ledger write, or during a rare index rebuild, can be
  lost; it shows as pending again. `paper_index.md` is not kept on the Mini.
- The Consider form was not submitted in the browser (it calls a model and writes to the inbox).

**Next**
- Cut over when James says deploy: `deploy/README.md`, and task 7 of the plan.
- Monday: check discovery fetched papers again after the holiday.

## 2026-11-28: Inbox page and Saturday email

**Done**
- "Inbox" page in `app.py`: pending discovery papers grouped by topic, filters, days left, Keep
  and Dismiss per paper, "dismiss everything shown" behind a tick. Helpers in
  `discovery/inbox.py` (`inbox_view`, `keep_message`, `clean_title`, `safe_url`, `fit_of`).
- `research-admin weekly [--dry-run]` (`discovery/weekly.py`): counts, the "keep" papers with
  links and summaries, what expires before the next email, last week's activity. Gmail over SSL
  with an app password from `.env` (`GMAIL_USER`, `GMAIL_APP_PASSWORD`, `DIGEST_TO`).
- Windows task "ResearchLibrary Weekly", Saturdays 07:00. James sent a real one at 22:38.
- Specs and plan in `docs/superpowers/` (`2026-11-28-inbox-page*`, `2026-11-28-weekly-email*`).

**Why**
- The digest was only reachable by asking Claude Desktop, so it went unread: 62 pending and 115
  expired on the day. The page calls the same keep and dismiss functions as the Desktop tools.
- Two independent reviews, nothing critical. Fixed: a paper listed twice crashed the page; the
  dismiss-all tick outlived a filter change; SMTP had no timeout; non-web links were linked; a
  fit score stored as text broke the page and the email.

**Broken / unsure**
- Papers found before the 20 Nov topic rename keep their old topic names; keeping one files it
  in Zotero and it joins the index at the next refresh.
- The email's "keep" list is not capped. The recipient address is written to
  `.cache/refresh_log.txt` (not in git).
- Discovery fetched nothing on 28 Nov and 5 papers on 27 Nov. Probably Thanksgiving.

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
