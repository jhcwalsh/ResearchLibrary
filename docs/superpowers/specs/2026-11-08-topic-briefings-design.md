# Topic briefings: a stored, checked answer to "what do we know about X?"

*8 November 2026, revised 9 November after the builder check*

## Intent

James gets asked about a topic (momentum crashes, retirement glidepaths, regime-switching
models) and has about five minutes to refresh before answering, with the option of digging
deeper afterwards. Today the nearest thing is the Contents page, whose 19 summaries follow the
Zotero collections. Briefings are question-shaped instead: one may be a slice of a collection,
another may cross three. They are written from the papers in the library, checked claim by
claim against the papers' own text, and stored so the next time the question comes up the
answer is already there.

Over time the briefings become an expert source that knows this library. It only goes outside
the library when the library is thin on the question, it says plainly when it has, and James
decides whether the outside material is brought in: papers into Zotero, articles as notes.

## Goals

- **Build on demand, keep forever.** A briefing is created the first time it is asked for, not
  generated in bulk. It is stored on disk and returned instantly thereafter, with a staleness
  flag when the library has gained relevant papers since it was written.
- **Two layers.** A quick layer that reads in five minutes: the headline, three to five things
  the literature agrees on, where it is thin or contested, and the papers to name if pressed.
  A detail layer: sections with every claim tied to a paper key, the passage each claim rests
  on, and links to the papers.
- **No claim without a checked source.** Every claim cites one or more paper keys. Before the
  briefing is stored, each claim is checked against the cited paper's text. Claims that fail are
  rewritten from what the paper does say or moved to a visible "removed" list; they are never
  silently dropped and never kept.
- **Outside the fence.** When the library is thin, the builder searches outside anyway, but the
  results sit in a separate "Outside the library" section with source, date found and a one-line
  reason. The quick layer opens with "Built from N library papers, plus M outside sources not yet
  in the library." Outside material is never blended into a library claim.
- **Bring it in.** From Claude Desktop, James keeps an outside paper (into Zotero through the
  existing keep path) or notes an outside article (a Zotero web-page item). The briefing is then
  marked stale, and a refresh rewrites it with that source on the library side.
- **Reachable from both clients.** MCP tools for Claude Desktop; a read-only Briefings page in
  the Streamlit app; a `research-admin` command for building from the terminal.

## Non-goals

- Bulk generation of briefings for every topic or collection. The Contents page already does
  the per-collection job.
- Editing briefings by hand or in Streamlit. Briefings are regenerated, not edited.
- Citation graphs or anything that needs data Zotero does not hold.
- Actions (keep, note, rebuild) in the Streamlit page. Version one does those over MCP and the
  CLI only.

## Anti-goals

- **Citing a paper for something it does not say.** This is the failure that would end trust in
  the whole feature. The verification pass exists for this, and the design below takes the hard
  line on it: a supporting passage must be found verbatim in the source text, or the claim does
  not stand.
- **Outside knowledge leaking into the library's voice.** A reader must always be able to tell
  which sentences come from James's own papers and which do not.
- **Surprise spend.** A briefing costs a few model calls (estimate below). Nothing in this
  design calls a model without James asking for a briefing, a refresh, or a bring-in.

## Constraints

- Follows the existing patterns: Sonnet for writing and Haiku for checking, via the `anthropic`
  client already used in `contents.py`, `analysis.py` and `tools.py`; Voyage embeddings from
  `.cache/embeddings.npz`; the cached index in `.cache/library_index.json`; atomic JSON writes.
- Tests run offline. Model and network calls are injected or patched, as in the discovery
  package.
- No new heavyweight dependency. The web side uses `requests` and `beautifulsoup4`, both core
  already.
- The 5-minute layer must be short enough to read in the Claude Desktop pane without scrolling
  much: a target of 250-400 words.

## How it is built

These are my calls unless marked as James's.

### Package and storage

- New package `src/research_library/briefings/` with `store.py`, `gather.py`, `outside.py`,
  `write.py`, `verify.py`, `bring.py`, `handlers.py`, mirroring the discovery package's shape.
- One file per briefing under `.cache/briefings/<slug>.json`, where the slug is derived from the
  topic ("momentum-crashes"). A small `index.json` alongside lists slug, topic, aliases, built
  date and status, so listing does not open every file.
- Lookup by topic is forgiving: exact slug, then alias, then the same fragment-matching used by
  `get_topic_summary`, then embedding similarity between the question and stored briefing
  questions (each briefing stores its question vector). A match below a similarity floor is
  reported as "no briefing yet; build one?" rather than returning the wrong briefing.

### Briefing shape

```
{
  "slug", "topic", "aliases": [], "question_vector": [...],
  "built_at", "model", "status": "fresh" | "stale",
  "quick": {
    "banner": "Built from 11 library papers (6 read in full), plus 2 outside sources not yet in the library.",
    "headline": "one paragraph",
    "what_we_know": [ {"text", "keys": [...], "support": [{"key", "passage"}]} ],   # 3-5 claims
    "thin_or_contested": [ same claim shape ],                                        # 1-3
    "papers_to_name": [ {"key", "why"} ]                                              # 3-5
  },
  "detail": {
    "sections": [ {"title", "claims": [ claim shape ]} ],
    "papers": { key: {"cite", "title", "year", "link", "read_as": "fulltext" | "abstract"} }
  },
  "outside": {
    "searched": bool, "reason": "library had 2 papers above the floor; fewer than 4",
    "items": [ {"id", "kind": "paper" | "article", "title", "source", "url", "found_at",
                "why", "text_excerpt", "claims": [ claim shape with passages from text_excerpt ],
                "status": "outside" | "kept" | "noted"} ]
  },
  "removed": [ {"text", "keys", "verdict", "reason"} ],
  "provenance": {"library_keys": [...], "fulltext_keys": [...], "search_scores": {...}}
}
```

A claim's `support` passages are verbatim substrings of the source text the claim was checked
against. That is the guarantee the detail layer rests on.

### Building a briefing (`build_briefing`)

1. **Gather.** Embed the topic; take the top 15 papers by `embeddings.search` over the whole
   library (not per category). Fetch full text for up to 8 of them that have PDFs via
   `zc.get_fulltext_batch` with a 12,000-character limit each; the rest contribute their
   abstracts. Record which were read how.
2. **Decide about outside.** The library is "thin" when fewer than 4 papers score above 0.45
   similarity to the topic. Parameter `outside` is `"auto"` (default: search only if thin),
   `"always"`, or `"never"`. The reason for the decision is stored verbatim in `outside.reason`.
3. **Search outside** (when called for). A Sonnet call with the Anthropic API's server-side web
   search tool, asked for up to 6 sources: peer-reviewed or working papers first, then
   practitioner articles. Paper-shaped results (DOI, arXiv, SSRN) are resolved through the
   discovery package's `lookup_reference` so they arrive with authors, year and abstract.
   Article-shaped results are fetched with `requests`, reduced to visible text with
   BeautifulSoup, and kept as a `text_excerpt` of at most 6,000 characters. Anything already in
   the library (by DOI, arXiv id or normalised title, using `drop_owned` with an empty ledger,
   so that papers once dismissed from the inbox still show up here) is dropped from the
   outside list and folded into the library set instead.
4. **Draft.** One Sonnet call writes the whole briefing as JSON against a fixed schema, from the
   library texts and (separately labelled) the outside excerpts. The prompt forbids any claim
   without a key, forbids using outside sources for library claims, and asks for a verbatim
   supporting quote for every claim.
5. **Verify.** For every claim, in every layer and in the outside section:
   - **Passage check (hard, no model).** Each quoted passage must appear verbatim in the cited
     source's text after whitespace and quote-mark normalisation. A passage that does not is
     discarded.
   - **Support check (Haiku).** Given the claim and the cited source's text, Haiku returns
     `supported`, `partial` or `unsupported` with the passage that supports it. The returned
     passage goes through the same hard check.
   - A claim is `ok` only if at least one cited source yields a hard-checked passage and Haiku
     says `supported`. `partial` claims are sent back for one rewrite round (step 6).
     `unsupported` claims go to `removed` with Haiku's reason.
6. **Rewrite once.** Partial claims, with their verdicts and the relevant source text, go to
   Sonnet for a single rewrite, then back through step 5. Whatever still fails goes to
   `removed`. There is no third round.
7. **Store** atomically, update `index.json`.

The quick layer's banner and counts are computed from the stored data, not written by the model.

### The build runs in the background (my call)

A build is two to five minutes of model calls, longer than any tool call this server has made
from Claude Desktop, and nobody knows Claude Desktop's tool timeout for certain. So the MCP
`build_briefing` tool does not wait. It writes a `status: "building"` entry (with a started-at
stamp and the step reached) into `index.json`, starts the build in a daemon thread, and
answers "building; ask for it again in a minute or two". While a build is running,
`get_briefing` for that topic reports the step reached ("read 11 papers, drafting",
"checking 18 claims") and `build_briefing` for the same slug refuses to start a second one. A
build that fails records `status: "failed"` with the error, so the next `get_briefing` says so
and offers a retry; a `building` entry older than 15 minutes is treated as failed. The CLI
command builds synchronously and prints progress, and is the guaranteed path when Desktop
misbehaves.

### Staleness

`get_briefing` re-runs the embedding search against the current `embeddings.npz` using the
stored question vector (a numpy-only `search_vector` beside `embeddings.search`; no model
call). If any paper now in the top 15 above the
floor was not in `provenance.library_keys`, the briefing is returned with `status: "stale"` and
the new keys listed, so Claude Desktop can say "two papers have arrived since this was written;
refresh?" Bringing an outside item in also sets `stale` directly.

### Bringing material in (`bring_in`)

- A paper item goes through the discovery keep path: `consider_reference` on its DOI or URL,
  then `keep_candidates`, so it lands in Zotero with its PDF where available, is appended to the
  cached index and embeddings, and becomes searchable at once.
- An article item becomes a Zotero `webpage` item: title, URL, access date, the `text_excerpt`
  as `abstractNote`, tags `briefing-note` and the briefing's topic. It is filed in no
  collection, the same as papers kept from the discovery inbox, so nothing new appears in
  James's own collection tree (James's call). It is appended to the index and embeddings the
  same way as a kept paper, so the expert knows it next time. (James's call: articles are notes,
  not papers. The web-page item type is my choice of how to store a note so that it is indexed
  and searchable. `_build_item_payload` needs a `webpage` branch: the current one sends DOI and
  journal fields Zotero rejects for that type.)
- The outside item's `status` becomes `kept` or `noted`, the briefing becomes `stale`, and the
  response says what was filed where.

### MCP tools

| Tool | Arguments | Returns |
|---|---|---|
| `get_briefing` | `topic`, `depth` = `quick` (default) or `full` | The briefing (quick or full), with status and any new keys; progress if a build is running; the error if the last build failed; or a no-match answer with the nearest existing briefings and an offer to build. Never builds on its own. The stored question vector is not returned. |
| `build_briefing` | `topic`, `outside` = `auto`/`always`/`never`, `refresh` = false | Starts a background build or rebuild and returns at once with the slug and "building". Refuses to rebuild a fresh briefing unless `refresh` is true, and refuses while a build of the same slug is running. |
| `list_briefings` | none | Slug, topic, built date, status, counts of library and outside sources. |
| `bring_in` | `topic`, `item_ids` | Per-item outcome: kept (Zotero key), noted (Zotero key), or failed with reason. |

### Streamlit page

A "Briefings" mode after "Paper Map". A selector lists briefings newest first with a stale
marker. The quick layer renders first, each claim followed by its keys as links; the detail
sections sit in expanders; the outside section is a visibly different box with an "Outside the
library, not yet yours" caption; the removed list is a final expander. No buttons that call
models.

### CLI

`research-admin briefing "<topic>" [--outside auto|always|never] [--refresh]` builds and prints
the quick layer. `research-admin briefings` lists them.

### Cost estimate

Per briefing, roughly: one Sonnet draft over ~60-80k input tokens, 15-25 Haiku checks of a few
thousand tokens each, one optional Sonnet rewrite, one Sonnet web-search call when outside is
searched. Expect well under a dollar per briefing at current pricing; the builder confirms
against the claude-api reference and records the figure in the session notes.

## Left to the builder

- Exact prompt wording and the JSON schema handed to Sonnet.
- The whitespace and quote normalisation used in the passage check, and how long a passage must
  be to count (my suggestion: at least 8 words, so a two-word match is not "support").
- Whether to parallelise Haiku checks.
- Recording the phrasing a caller used as an alias when a briefing is matched by embedding
  rather than by name, so the next lookup matches by name.
- Outside papers' claims are checked against their abstract, which is their `text_excerpt`.
- How the Streamlit page lays out claim passages (tooltip, expander or inline).
- Test fixtures: a small synthetic library with two or three papers whose texts contain known
  sentences, so verification can be tested with a fake model that returns both good and bad
  passages.
- Verifying that the Anthropic server-side web search tool is available on James's key and
  what it costs; if it is not, fall back to OpenAlex keyword search for papers and skip articles,
  and say so in `outside.reason`.

## Later, not now

- A UMAP layout for the Paper Map, planned separately after this.
- Briefings as nodes or overlays on the map.
- A weekly nudge listing briefings that have gone stale.
