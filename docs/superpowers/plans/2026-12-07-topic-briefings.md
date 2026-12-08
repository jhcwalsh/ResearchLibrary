# Topic Briefings (stage one) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Stored, claim-checked briefings built from the library on the Mini, read in the web app, the CLI and Claude Desktop.

**Architecture:** A new package `src/research_library/briefings/`. Pure functions with every model, embedding and clock call injected, so the tests run offline. `build.py` orchestrates gather → screen → draft → verify → rewrite → store.

**Tech stack:** Python, numpy, the `anthropic` client (`llm.SONNET`, `llm.HAIKU`), Streamlit, pytest.

**Spec:** `docs/superpowers/specs/2026-12-07-topic-briefings-design.md`

## Global constraints

- No test may call Anthropic, Voyage, Zotero or the network. Every caller is injected.
- No model call unless James presses Build/Rebuild or runs `research-admin briefing`.
- Writes go through `discovery.store.atomic_write_text`.
- No new dependency.
- Constants: `TOP_PAPERS = 15`, `PASSAGES_PER_PAPER = 4`, `MIN_RELEVANT = 2`, `THIN_BELOW = 4`,
  `MIN_PASSAGE_WORDS = 8`, `MATCH_FLOOR = 0.80`, `BUILD_TIMEOUT_MIN = 15`, `LONG_WORDS = 450`,
  `MIN_QUICK_CLAIMS = 2`.

## Review focus

1. A quoted passage that matches only after normalisation of curly quotes, dashes and line breaks must pass; a passage stitched from two places must fail. (Task 3)
2. A claim citing a key that was never supplied to the build must be removed, not crash. (Task 3)
3. Model output that is not valid JSON, or is wrapped in a code fence. (Task 4)
4. A build that raises midway must leave `status: failed` with the error, never a stuck `building`. (Task 5)
5. A pull where one briefing file fails to arrive must leave the PC's old folder in place. (Task 6)

---

### Task 1: store

**Files:** create `briefings/__init__.py`, `briefings/store.py`, `tests/test_briefings_store.py`

**Produces:**
- `BRIEFINGS_DIR` (`.cache/briefings`), `slugify(topic) -> str`
- `load_index(root=None) -> dict` (slug -> entry), `save_index(index, root=None)`
- `load_briefing(slug, root=None) -> dict | None`, `save_briefing(briefing, root=None)` (also updates the index entry: slug, topic, aliases, built_at, status, papers, pdf_papers)
- `mark_building(slug, topic, now, root=None) -> bool` (False if a build is running and younger than 15 minutes), `mark_step(slug, step, root=None)`, `mark_failed(slug, error, root=None)`
- `effective_status(entry, now) -> str` (a `building` entry older than 15 minutes reads `failed`)
- `find(topic, root=None, embed_query=None) -> (slug | None, nearest: list[{slug, topic, built_at}])`: slug, alias, word-fragment, then vector ≥ 0.80; embed failure stops at fragment.

Tests: slug of "Momentum crashes!" is `momentum-crashes`; round trip; index entry written; second `mark_building` refused, allowed after 16 minutes; find by each of the four routes; vector below floor returns None with nearest; embed that raises falls back.

### Task 2: gather

**Files:** `briefings/gather.py`, `tests/test_briefings_gather.py`

**Produces:**
- `rank(qvec, emb, fulltext) -> list[(key, score)]` descending; score = max(abstract sim, best passage sim − `search.PASSAGE_DISCOUNT`)
- `source_texts(keys, papers, qvec, fulltext) -> (sources: {key: text}, pdf_keys: list)`; text = "Title\nAbstract" then up to 4 best passages in document order, joined by blank lines
- `stale_keys(briefing, emb, fulltext) -> list[key]`: keys not in `provenance.library_keys` scoring above the lowest score among `relevant_keys`

Tests with hand-made unit vectors: passage lifts a paper above another; discount applied; passages chosen by similarity but emitted in document order; no store → abstracts only; stale when a new high scorer appears, not stale for a low scorer.

### Task 3: verify

**Files:** `briefings/verify.py`, `tests/test_briefings_verify.py`

**Produces:**
- `normalise(text) -> str` (lowercase not applied; collapses whitespace, straightens quotes and dashes, joins hyphenated line breaks)
- `passage_ok(passage, source) -> bool` (≥ 8 words and a substring after `normalise`)
- `check_claim(claim, sources, judge) -> dict` → `{"verdict": "ok"|"partial"|"unsupported", "support": [{key, passage}], "reason": str}`; `judge(claim_text, source_text) -> {"verdict", "passage", "reason"}`
- `check_all(briefing_draft, sources, judge) -> (ok_draft, partial: list, removed: list)`; walks quick.what_we_know, quick.thin_or_contested and detail.sections[].claims

Tests: the two Review Focus cases; unknown key → unsupported "cites a paper that was not read"; judge `supported` with a passage that is not in the source → not ok; drafted quote fails but judge's passage passes → ok with the judge's passage.

### Task 4: write

**Files:** `briefings/write.py`, `tests/test_briefings_write.py`

**Produces:**
- `parse_json(text) -> dict` (strips code fences; raises `ValueError` with the first 200 characters)
- `screen(topic, papers, ask) -> list[key]`, `draft(topic, sources, papers, ask) -> dict`, `rewrite(partials, sources, ask) -> list[claim]`, `judge_with(ask) -> judge`
- `Asker(client)`: `ask(model, prompt, max_tokens) -> str`, accumulating `input_tokens`, `output_tokens` and `cost_usd` from each response's `usage`; `PRICES` per million tokens from the claude-api reference; `ESTIMATE_USD`.

Tests with a fake `ask`: fenced JSON parses; garbage raises; screen drops keys that were not offered; draft prompt contains every source and the 250-400 word instruction; Asker adds usage across two fake responses.

### Task 5: build

**Files:** `briefings/build.py`, `tests/test_briefings_build.py`

**Produces:** `build_briefing(topic, refresh=False, progress=None, ask=None, embed_query=None, index=None, emb=None, fulltext=None, root=None, now=None) -> dict` returning the stored briefing or `{"status": "nothing", ...}` / `{"status": "exists", ...}` / `{"status": "busy"}`; `banner(briefing) -> str`; `quick_text(briefing, papers) -> str` (plain text for CLI and MCP).

Tests: happy path stores a fresh briefing with banner counts, `sources`, `usage`, `quick_words`; fewer than 2 relevant → nothing stored, one model call; 3 relevant → banner opens "The library is thin"; partial claim rewritten then kept; still-partial goes to removed; fewer than 2 quick claims → `failed` with the removed list; an exception midway → `failed` with the error; existing fresh briefing not rebuilt without `refresh`.

### Task 6: CLI and pull

**Files:** `cli.py`, `pull.py`, `tests/test_briefings_cli.py`, `tests/test_pull.py`

- `research-admin briefing "<topic>" [--refresh]`, `research-admin briefings`; `briefing` refuses when `PULL_FROM` is set.
- `pull_cache` also returns `"briefings": int | None` and `"briefings_error"`: fetch `briefings/index.json`, then each fresh slug file, into `briefings.pull/`; swap only when all arrived.

Tests: refusal on a copy machine; list output; pull copies two briefings; one missing file keeps the old folder; no index on the Mini is not an error.

### Task 7: Claude Desktop tools

**Files:** `briefings/handlers.py`, `tools.py`, `tests/test_briefings_handlers.py`

`get_briefing(topic, depth)` and `list_briefings()`; `handle(name, arguments) -> str | None` hooked beside the discovery handler. Never builds; a miss names up to 3 nearest and says to build on the web app.

### Task 8: web page

**Files:** `app.py`, `README.md`

"Briefings" mode after "Paper Map": question box and Build with the cost estimate, selector newest first with a stale marker, banner, stale note with Rebuild, quick layer with cite links and passage expanders, detail expanders, removed expander, actual cost. Background thread for builds; "Refresh" button while building. Verified in a browser with a fixture briefing (no real build).

### Task 9: review

One fresh-context review of the whole change (sonnet), fixes with a failing test first, full suite, notes.
