# Topic briefings, stage one: a stored, checked answer from the library

*7 December 2026. Replaces the 8 November design (`2026-11-08-topic-briefings-design.md`,
kept for reference). Three things changed under that design: the library now lives on the
Mini, the text inside the PDFs is stored and searchable, and keeping papers from Claude
Desktop is switched off.*

## Intent

James gets asked about a topic (momentum crashes, retirement glidepaths, regime-switching
models) and has about five minutes to refresh before answering, with the option of digging
deeper afterwards. A briefing is a question-shaped summary written from the papers in the
library, checked claim by claim against the papers' own text, and stored so the next time the
question comes up the answer is already there.

## Decided by James (7 Dec)

- **Briefings are built on the Mini**, from the web app and the command line. The morning pull
  copies them to the PC so Claude Desktop can read them.
- **Two stages.** Stage one, this document: briefings from the library only. Stage two, a
  separate design later: searching outside the library and bringing material in.

## Goals

- **Build on demand, keep forever.** A briefing is created when asked for, stored on disk, and
  returned instantly thereafter, with a "stale" flag when the library has gained relevant
  papers since it was written.
- **Two layers.** A quick layer that reads in five minutes (250 to 400 words): a headline,
  three to five things the literature agrees on, where it is thin or contested, and the
  papers to name if pressed. A detail layer: sections with every claim tied to a paper, the
  passage each claim rests on, and links to the papers.
- **No claim without a checked source.** Every claim cites one or more paper keys. Before the
  briefing is stored, each claim is checked against the text of the cited paper. Claims that
  fail are rewritten once from what the paper does say, or moved to a visible "removed" list.
  They are never silently dropped and never kept.
- **Honest about a thin library.** When few papers match, the briefing says so at the top. It
  does not go outside the library (that is stage two).
- **Reachable three ways.** A Briefings page in the web app (read and build), a
  `research-admin` command (build and list), and read-only tools in Claude Desktop.

## Non-goals

- Outside search, and bringing outside papers or articles into Zotero (stage two).
- Building from Claude Desktop. Desktop reads the PC's copy; a briefing built there would not
  reach the Mini and the next pull would remove it.
- Bulk generation for every topic. The Contents page does the per-collection job.
- Editing a briefing by hand. Briefings are rebuilt, not edited.

## Anti-goals

- **Citing a paper for something it does not say.** This would end trust in the feature. A
  supporting passage must be found word for word in the text the paper supplied, or the
  claim does not stand.
- **Surprise spend.** Nothing calls a model unless James presses Build or runs the command.
  The nightly job never builds or refreshes a briefing.

## Constraints

- Existing patterns: `llm.SONNET` writes and `llm.HAIKU` checks, through the `anthropic`
  client; Voyage embeddings; the cached index; atomic JSON writes (`store.atomic_write_text`).
- Tests run offline. Model, embedding and network calls are injected, as in the discovery
  package. No test may start a real build.
- No new dependency.

## Approaches considered

1. **Build on the Mini, copy to the PC (chosen).** One home for briefings, the web app can
   show and build them from anywhere, and Desktop reads a copy at most a day old. Costs: the
   web page gets a button that spends money, and Desktop cannot build.
2. **Build from Claude Desktop, as first designed.** Natural place to ask, but the briefings
   would live only on this PC, the web app would never see them, and the PC's library is a
   copy that the pull overwrites.
3. **Build anywhere, sync both ways.** Most flexible, but two machines writing the same files
   needs conflict rules for little gain.

## How it is built

My calls unless marked as James's.

### Package and storage

- New package `src/research_library/briefings/`: `store.py`, `gather.py`, `write.py`,
  `verify.py`, `build.py`, `handlers.py`.
- One file per briefing at `.cache/briefings/<slug>.json`; the slug comes from the topic
  ("momentum-crashes"). `index.json` beside them lists slug, topic, aliases, built date,
  status and counts, so listing does not open every file. On the Mini this is inside the
  mounted `cache` folder, so it survives deploys.
- Lookup by topic is forgiving: exact slug, then alias, then word-fragment match on the topic,
  then embedding similarity between the question and each stored question vector (0.80 or
  more, a builder-tunable constant). Anything less is "no briefing yet", never the wrong
  briefing, and comes with up to 3 nearest briefings as `{slug, topic, built_at}`. The
  similarity step embeds the reader's question (one Voyage call); if that fails, lookup stops
  at the fragment match.

### Briefing shape

```
{
  "slug", "topic", "aliases": [], "question_vector": [...],
  "built_at", "model", "status": "fresh" | "building" | "failed",
  "quick": {
    "banner": "Built from 11 library papers (8 read inside the PDF).",
    "headline": "one paragraph",
    "what_we_know": [ {"text", "keys": [...], "support": [{"key", "passage"}]} ],   # 3-5
    "thin_or_contested": [ same claim shape ],                                        # 1-3
    "papers_to_name": [ {"key", "why"} ]                                              # 3-5
  },
  "detail": {
    "sections": [ {"title", "claims": [ claim shape ]} ],
    "papers": { key: {"cite", "title", "year", "link", "read_as": "pdf" | "abstract"} }
  },
  "removed": [ {"text", "keys", "verdict", "reason"} ],
  "sources": { key: "the exact text this paper supplied to the build" },
  "provenance": {"library_keys": [...], "relevant_keys": [...], "pdf_keys": [...],
                 "scores": {key: score}, "quick_words": 312},
  "usage": {"input_tokens", "output_tokens", "cost_usd"}
}
```

`sources` freezes each paper's text as it was at build time. Every passage check runs against
it, and the page shows passages from it, so a later rebuild of the PDF store cannot break a
stored briefing. `cite` is `contents.short_cite(paper)`; `link` is `links.paper_link(paper)`.
`question_vector` is `embeddings._embed_query(topic)`, made once at build time.

"Stale" is not stored: it is worked out when a briefing is read (below). The banner and counts
are computed from the stored data, not written by the model.

### Building (`build.build_briefing(topic, refresh=False, progress=None, ...)`)

1. **Gather.** One function, `gather.rank(question_vector, emb, fulltext)`, scores every
   paper by plain similarity: the higher of its abstract's similarity and its best PDF
   passage's similarity less `search.PASSAGE_DISCOUNT`. No keyword boosts, so the same
   function serves the staleness check. Take the top 15. Each paper's **source text** is its
   abstract plus, when the PDF store has it, its 4 passages most similar to the question
   (about 12,000 characters), picked from `fulltext["vectors"]` and kept in document order.
   This replaces the old plan of reading the first 12,000 characters of 8 papers: the store
   already holds cleaned passages for 540 papers, so the model sees the relevant pages and
   Zotero is not called. Record which papers were read as `pdf` and which as `abstract`.
2. **Screen (Haiku).** A similarity floor cannot tell a thin topic from an absent one.
   Measured on 7 Dec: "momentum crashes" tops out at 0.28 and "protein folding prediction" at
   0.34, while "regime switching models" reaches 0.63. So one Haiku call reads the question
   and the 15 titles and abstracts and returns the keys of the papers that bear on it
   (`relevant_keys`). Fewer than 2: nothing is built, and the answer is "the library has
   nothing close to this" (cost: about a cent). Fewer than 4: the build runs and the banner
   opens "The library is thin on this: only N papers bear on it." Only relevant papers go to
   the draft.
3. **Draft.** One Sonnet call writes the briefing as JSON from the source texts. The prompt
   forbids a claim without a key, asks for a word-for-word supporting quote per claim, and
   sets the quick layer's length (250 to 400 words). The build counts the quick layer's words
   and stores the count; the page shows "long" beside a quick layer over 450 words. It is
   not rewritten for length.
4. **Verify**, for every claim in both layers:
   - **Passage check (no model).** Each quoted passage must appear word for word in the cited
     paper's source text after normalising whitespace and quote marks, and be at least 8
     words long. A passage that fails is discarded.
   - **Support check (Haiku).** Given the claim and the cited paper's source text, Haiku
     answers `supported`, `partial` or `unsupported`, with the passage that supports it; that
     passage goes through the same passage check.
   - A claim stands only if at least one cited paper gives a checked passage and Haiku says
     `supported`. `partial` claims get one rewrite. `unsupported` claims go to `removed` with
     Haiku's reason.
5. **Rewrite once.** Partial claims go back to Sonnet with the verdicts and source text, then
   through step 4 again. Whatever still fails goes to `removed`. No third round.
6. **Store** atomically and update `index.json`.

A briefing whose quick layer ends with fewer than 2 standing claims is stored as `failed`
with the reason "too few claims survived checking", and its removed list is kept so James can
see why.

### Builds run in the background on the web page

A build is two to five minutes. The page's Build button writes `status: "building"` (with the
start time and the step reached) to `index.json`, starts the build in a daemon thread, and
returns. The page shows the step ("read 11 papers, drafting", "checking 18 claims") and
refreshes on a button, not on a timer. A second build of the same slug is refused while one
runs. The `building` entry on disk is the only lock, so it also stops the command line and
the page building the same slug at once; the brief gap between check and write is accepted
(one user). A failure records `status: "failed"` with the error and offers a retry. A `building`
entry older than 15 minutes counts as failed (the container may have been redeployed
mid-build). The command line builds in the foreground and prints progress.

### Staleness

Reading a briefing re-runs the similarity search with the stored question vector against the
current embeddings and PDF store, using the same `gather.rank` (numpy only, no model call).
A briefing is stale when a paper that was not in `provenance.library_keys` now scores above
the lowest-scoring paper in `provenance.relevant_keys`. It is shown as "N papers have arrived
that may bear on this", with the papers named and a "Rebuild" offer.

### Web page

A "Briefings" mode after "Paper Map".

```
Briefings
[ What do we know about...?            ] [Build]   Costs about $X and takes a few minutes.
Briefing: [ Momentum crashes (4 Dec) - stale v ]

Built from 11 library papers (8 read inside the PDF).
2 papers have arrived since this was written.  [Rebuild]

<headline paragraph>
What we know
 - claim text  [Daniel & Moskowitz 2016] [Barroso 2015]
     > "the passage the claim rests on..."        (expander)
Thin or contested ...   Papers to name ...
> Detail (sections in expanders)      > Removed claims (3)
```

Build and Rebuild are the only controls that call models, and each shows the cost estimate
beside it.

### Command line

- `research-admin briefing "<topic>" [--refresh]` builds and prints the quick layer.
- `research-admin briefings` lists them.
- On a machine that is a copy (`PULL_FROM` is set, as on the PC) `briefing` refuses to build
  and says to build on the Mini, because the next pull would remove the result.
- On the Mini: `docker exec papers research-admin briefing "..."`.

### Claude Desktop (read-only)

| Tool | Arguments | Returns |
|---|---|---|
| `get_briefing` | `topic`, `depth` = `quick` (default) or `full` | The briefing, with a stale note and the new papers if any; or the nearest existing briefings and "build it on the web app". The question vector is not returned. |
| `list_briefings` | none | Slug, topic, built date, paper counts. |

`tools.py` gets the two `types.Tool` entries and a `briefings.handlers.handle(name, arguments)`
hook beside the discovery one.

### Copying to the PC

`research-admin pull` also copies the Mini's briefings: first `briefings/index.json`, then each
`<slug>.json` it lists with status `fresh`, into `briefings.pull/`. Only when the index reads
as JSON and every listed file arrived is the PC's `briefings` folder removed and the new one
renamed into place; otherwise the old folder stays and the pull reports it. A Mini with no
briefings yet is not an error.

### Cost

Per briefing, roughly: one Sonnet draft over about 50,000 input tokens, 15 to 25 Haiku checks
of a few thousand tokens each, one optional Sonnet rewrite. The estimate beside the Build
button is a fixed figure the builder works out from the claude-api reference's prices and
records in the session notes. Each build also adds up the token counts the API returns and
stores the actual cost in `usage`, shown under the briefing. Expected: well under a dollar.

## Left to the builder

- Prompt wording and the JSON schema given to Sonnet.
- The exact normalisation in the passage check.
- Whether to run the Haiku checks in parallel.
- Recording the phrasing a reader used as an alias when a briefing was matched by similarity.
- How the page lays out passages (expander suggested).
- Test fixtures: a small made-up library whose texts contain known sentences, and a fake
  model that returns both good and bad passages.

## Stage two, not designed here

Outside search when the library is thin, shown in a separate "Outside the library" section,
and bringing papers or articles into Zotero. Open question for that design: keeping now
happens on the Mini, so bring-in would be a web-app action, not a Desktop one.
