import json
import mcp.types as types
from . import zotero_client as zc
from .analysis import CACHE_PATH as INDEX_CACHE_PATH
from .llm import SONNET, response_text


TOOLS: list[types.Tool] = [
    types.Tool(
        name="get_briefing",
        description=("Get the stored briefing that answers \"what do we know about <topic>?\" from the user's own "
                     "library. Every claim in a briefing was checked against the text of the paper it cites. Use this "
                     "first when the user asks what the literature or their library says about a topic. Returns the "
                     "five-minute layer by default; depth \"full\" adds the detailed sections with the passage each "
                     "claim rests on. It never builds a briefing: if none exists it says so and names the nearest ones."),
        inputSchema={
            "type": "object",
            "properties": {
                "topic": {"type": "string", "description": "The topic or question, e.g. 'momentum crashes'"},
                "depth": {"type": "string", "enum": ["quick", "full"], "default": "quick"},
            },
            "required": ["topic"],
        },
    ),
    types.Tool(
        name="list_briefings",
        description="List the stored topic briefings: topic, date written and how many papers each was built from.",
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="search_papers",
        description="Search the Zotero library by keyword. Searches titles, authors, abstracts, and full-text where indexed.",
        inputSchema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search terms"},
                "limit": {"type": "integer", "default": 20, "description": "Max results (default 20, max 100)"},
            },
            "required": ["query"],
        },
    ),
    types.Tool(
        name="get_paper",
        description="Get full metadata for a specific paper by its Zotero item key.",
        inputSchema={
            "type": "object",
            "properties": {
                "key": {"type": "string", "description": "Zotero item key (e.g. 'A1B2C3D4')"},
            },
            "required": ["key"],
        },
    ),
    types.Tool(
        name="list_collections",
        description="List all collections (folders) in the Zotero library with their names and item counts.",
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="get_collection_papers",
        description="Get papers within a named Zotero collection. Supports partial name matching.",
        inputSchema={
            "type": "object",
            "properties": {
                "collection_name": {"type": "string", "description": "Name (or partial name) of the collection"},
                "limit": {"type": "integer", "default": 50, "description": "Max results"},
            },
            "required": ["collection_name"],
        },
    ),
    types.Tool(
        name="get_recent_papers",
        description="Get the most recently added papers in the library.",
        inputSchema={
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "default": 20, "description": "Number of papers to return"},
            },
        },
    ),
    types.Tool(
        name="get_annotations",
        description="Get all notes and annotations (highlights, comments) attached to a paper.",
        inputSchema={
            "type": "object",
            "properties": {
                "key": {"type": "string", "description": "Zotero item key of the parent paper"},
            },
            "required": ["key"],
        },
    ),
    types.Tool(
        name="get_tags",
        description="List all tags used in the library. Useful for discovering how the library is organized.",
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="get_papers_by_tag",
        description="Get papers that have a specific tag.",
        inputSchema={
            "type": "object",
            "properties": {
                "tag": {"type": "string", "description": "Tag to filter by (exact match)"},
                "limit": {"type": "integer", "default": 50, "description": "Max results"},
            },
            "required": ["tag"],
        },
    ),
    types.Tool(
        name="get_fulltext",
        description="Get the full text of a paper from Zotero's indexed content. Returns the complete text if Zotero has indexed the PDF attachment.",
        inputSchema={
            "type": "object",
            "properties": {
                "key": {"type": "string", "description": "Zotero item key of the parent paper"},
                "char_limit": {"type": "integer", "default": 40000, "description": "Max characters to return"},
            },
            "required": ["key"],
        },
    ),
    types.Tool(
        name="get_fulltext_batch",
        description=(
            "Get full text for multiple papers at once. Useful for answering questions across a "
            "set of papers. Papers with no attached or indexed PDF are skipped and the next key "
            "is tried instead, so max_papers counts papers actually returned with text. Pass keys "
            "in priority order and supply more than you need. Keys never reached come back with "
            "error 'not_fetched'."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "keys": {"type": "array", "items": {"type": "string"}, "description": "List of Zotero item keys, most relevant first"},
                "max_papers": {"type": "integer", "default": 5, "description": "How many papers with text to return"},
                "char_limit": {"type": "integer", "default": 3000, "description": "Max characters per paper"},
            },
            "required": ["keys"],
        },
    ),
    types.Tool(
        name="semantic_search",
        description=(
            "Search the library by meaning (Voyage embeddings), the same ranking as the app's search page. "
            "Matches abstracts and, where the PDF text store is built, passages inside the papers; the "
            "query's words in a title or author name lift a paper, so a surname or a title works too. "
            "Prefer this over search_papers. A result may carry `passage` (the sentence inside the PDF "
            "that matched best) and `matched` (where the query's words were found). "
            "Requires the embeddings cache (built via `research-admin embed`)."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Natural-language query"},
                "limit": {"type": "integer", "default": 20, "description": "Max results"},
            },
            "required": ["query"],
        },
    ),
    types.Tool(
        name="list_categories",
        description=(
            "List all categories (and their subcategories) from the Claude-generated library index. "
            "Each category has a short summary and paper count. Useful for orienting to the shape of the library."
        ),
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="get_category_papers",
        description=(
            "Get papers within a named category from the cached library index. "
            "Optionally filter to a single subcategory. Reads the cache directly (no Zotero round-trip)."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "category": {"type": "string", "description": "Category name (exact match from list_categories)"},
                "subcategory": {"type": "string", "description": "Optional subcategory name to filter by"},
                "limit": {"type": "integer", "default": 50, "description": "Max papers to return"},
            },
            "required": ["category"],
        },
    ),
    types.Tool(
        name="ask_library",
        description=(
            "Answer a natural-language question using the categorised, semantically-indexed library. "
            "Picks the most relevant categories, ranks papers within them, and has Claude draft a "
            "cited answer. The flagship research-library tool — prefer it for broad or thematic questions."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "Question to answer using the library"},
                "top_k_cats": {"type": "integer", "default": 3, "description": "How many categories to draw from"},
                "top_k_papers": {"type": "integer", "default": 8, "description": "How many papers to include in context"},
                "use_fulltext": {"type": "boolean", "default": False, "description": "Fetch full text for the top 3 papers (slower, more thorough)"},
            },
            "required": ["question"],
        },
    ),
    # ── Write tools ──────────────────────────────────────────────────────────
    types.Tool(
        name="add_paper",
        description=(
            "Create a new paper in the Zotero library. By default, if a paper with the same DOI is "
            "already present, returns the existing item rather than creating a duplicate; pass "
            "force=true to override. The DOI check scans the whole library (Zotero has no "
            "server-side DOI lookup), so the first write call in a session takes ~20s and later "
            "ones are fast. WRITE TOOL: modifies the user's Zotero library — the agent "
            "should confirm intent with the user before calling."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "authors": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Each author as 'Last, First' or 'Full Name'.",
                },
                "item_type": {"type": "string", "default": "journalArticle"},
                "year": {"type": "string"},
                "doi": {"type": "string"},
                "journal": {"type": "string"},
                "volume": {"type": "string"},
                "issue": {"type": "string"},
                "pages": {"type": "string"},
                "url": {"type": "string"},
                "abstract": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "collection_keys": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Zotero collection keys to file the new paper under.",
                },
                "force": {"type": "boolean", "default": False, "description": "Skip DOI dedup check."},
            },
            "required": ["title", "authors"],
        },
    ),
    types.Tool(
        name="add_papers_batch",
        description=(
            "Create multiple papers in a single batched call (up to 50 at a time, auto-chunked). "
            "Each entry follows the same shape as add_paper. Deduplicates by DOI both against the "
            "library and within the batch itself. Returns {created, duplicates, failed}. "
            "WRITE TOOL: confirm intent before calling."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "papers": {"type": "array", "items": {"type": "object"}},
                "force": {"type": "boolean", "default": False},
            },
            "required": ["papers"],
        },
    ),
    types.Tool(
        name="add_to_collection",
        description="Add an existing paper to a collection. WRITE TOOL.",
        inputSchema={
            "type": "object",
            "properties": {
                "item_key": {"type": "string"},
                "collection_key": {"type": "string"},
            },
            "required": ["item_key", "collection_key"],
        },
    ),
    types.Tool(
        name="remove_from_collection",
        description="Remove a paper from a collection (paper itself is not deleted). WRITE TOOL.",
        inputSchema={
            "type": "object",
            "properties": {
                "item_key": {"type": "string"},
                "collection_key": {"type": "string"},
            },
            "required": ["item_key", "collection_key"],
        },
    ),
    types.Tool(
        name="add_tag",
        description="Add a tag to a paper. WRITE TOOL.",
        inputSchema={
            "type": "object",
            "properties": {
                "item_key": {"type": "string"},
                "tag": {"type": "string"},
            },
            "required": ["item_key", "tag"],
        },
    ),
    types.Tool(
        name="remove_tag",
        description="Remove a tag from a paper. WRITE TOOL.",
        inputSchema={
            "type": "object",
            "properties": {
                "item_key": {"type": "string"},
                "tag": {"type": "string"},
            },
            "required": ["item_key", "tag"],
        },
    ),
    types.Tool(
        name="update_paper",
        description=(
            "Update fields on an existing paper. Supported fields: title, year, doi, journal, volume, "
            "issue, pages, url, abstract. Only provided fields are updated; others are left alone. WRITE TOOL."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "item_key": {"type": "string"},
                "title": {"type": "string"},
                "year": {"type": "string"},
                "doi": {"type": "string"},
                "journal": {"type": "string"},
                "volume": {"type": "string"},
                "issue": {"type": "string"},
                "pages": {"type": "string"},
                "url": {"type": "string"},
                "abstract": {"type": "string"},
            },
            "required": ["item_key"],
        },
    ),
    types.Tool(
        name="attach_pdf",
        description=(
            "Attach a local PDF file to an existing paper as a child attachment. pdf_path must be an "
            "absolute path on the machine running the MCP server. WRITE TOOL."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "item_key": {"type": "string"},
                "pdf_path": {"type": "string"},
            },
            "required": ["item_key", "pdf_path"],
        },
    ),
    types.Tool(
        name="create_collection",
        description="Create a new collection (folder), optionally as a child of an existing one. WRITE TOOL.",
        inputSchema={
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "parent_key": {"type": "string", "description": "Parent collection key for nested folders."},
            },
            "required": ["name"],
        },
    ),
    types.Tool(
        name="get_nearest_papers",
        description=(
            "The papers most similar in content to one paper the library already holds, best first, "
            "with a 0-1 similarity score and each paper's topic area. Uses the cached embeddings, so no "
            "network call. Good for 'what else do I have like this?' and for walking the library from a "
            "paper the user names. Takes a Zotero item key (from search_papers, semantic_search or "
            "get_category_papers)."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "key": {"type": "string", "description": "Zotero item key of the starting paper"},
                "limit": {"type": "integer", "default": 10, "description": "How many neighbours to return (max 50)"},
            },
            "required": ["key"],
        },
    ),
    types.Tool(
        name="get_topic_summary",
        description=(
            "The written overview of one topic area of the library: a cited 150-250 word overview, a note per "
            "subtopic, and the papers to start with. Written by Claude from the papers and cached offline, so no "
            "model call. Prefer it for 'what do I have on X?' and 'give me the lay of the land on X' before "
            "ask_library. Citations in the text are Zotero keys in square brackets; the `citations` map gives "
            "each key's short citation, title and link so you can cite them. Topic names come from list_categories; "
            "a unique case-insensitive fragment also works."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "topic": {"type": "string", "description": "Topic area name, or a unique fragment of it"},
            },
            "required": ["topic"],
        },
    ),
    # ── Daily paper discovery ───────────────────────────────────────────────
    types.Tool(
        name="get_new_papers",
        description=(
            "The discovery inbox: new arXiv and SSRN papers the daily run found in the user's followed "
            "topics and that are still awaiting a decision. The papers the user is likeliest to keep "
            "(top picks, judged from what they have kept and dismissed before) come first, then the "
            "middle tier by topic; the less likely ones are only counted unless a tier is asked for. "
            "Each card has an id, a summary (when the source carries an abstract), a fit score, an "
            "interest line saying why it is ranked where it is, the nearest papers the user already "
            "owns, and a keep/maybe/skip recommendation. Pass a date (YYYY-MM-DD) to see one day's "
            "digest as written. Present the cards faithfully and ask which to keep or dismiss."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "A digest date, YYYY-MM-DD. Omit for the inbox."},
                "tier": {"type": "string", "enum": ["top", "middle", "low", "all"],
                         "description": "List one tier of the inbox in full, or all three. Omit for top picks "
                                        "and the middle tier, with the less likely ones counted. Ignored with a date."},
            },
        },
    ),
    types.Tool(
        name="keep_new_papers",
        description=(
            "File discovery candidates in the user's Zotero library by id: creates the item (preprint for "
            "arXiv/SSRN), tags it with its topic and 'discovered', tries to attach a PDF, and folds it into "
            "the cached index and embeddings so semantic search sees it at once. WRITE TOOL: modifies the "
            "user's Zotero library — confirm which ids the user wants before calling."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "ids": {"type": "array", "items": {"type": "string"}, "description": "Candidate ids from get_new_papers."},
                "attach_pdf": {"type": "boolean", "default": True, "description": "Try to download and attach the PDF."},
            },
            "required": ["ids"],
        },
    ),
    types.Tool(
        name="dismiss_new_papers",
        description=(
            "Mark discovery candidates as not wanted, by id or all pending at once. They will not be shown "
            "again. WRITE TOOL (to the discovery ledger only, not Zotero): confirm before dismissing everything."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "ids": {"type": "array", "items": {"type": "string"}},
                "all": {"type": "boolean", "default": False, "description": "Dismiss every pending candidate."},
            },
        },
    ),
    types.Tool(
        name="consider_paper",
        description=(
            "Score and summarise one paper the user was sent, the way the daily run would: give a DOI, an "
            "arXiv id or URL, an SSRN URL, or a paper's web page. It is added to today's inbox with an id so "
            "keep_new_papers can file it. Reports if the library already has it."
        ),
        inputSchema={
            "type": "object",
            "properties": {"reference": {"type": "string", "description": "DOI, arXiv id/URL, SSRN URL or page URL."}},
            "required": ["reference"],
        },
    ),
    types.Tool(
        name="get_followed_topics",
        description="Which of the library's topic areas the daily discovery run searches, with paper counts.",
        inputSchema={"type": "object", "properties": {}},
    ),
    types.Tool(
        name="set_followed_topics",
        description=(
            "Follow or unfollow topic areas for daily discovery. Names must match list_categories exactly. "
            "WRITE TOOL (to discovery settings only)."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "follow": {"type": "array", "items": {"type": "string"}},
                "unfollow": {"type": "array", "items": {"type": "string"}},
            },
        },
    ),
]


def _text(content: str) -> list[types.TextContent]:
    return [types.TextContent(type="text", text=content)]


def _load_cached_index() -> dict | None:
    if not INDEX_CACHE_PATH.exists():
        return None
    return json.loads(INDEX_CACHE_PATH.read_text(encoding="utf-8"))


def _index_note(changed: bool) -> dict:
    """Flag that a write is not yet visible to the index-backed tools.

    semantic_search, list_categories and ask_library all read the cached index
    and embeddings, which are rebuilt offline by `research-admin all`. Only
    writes that add papers or edit their metadata matter here: categories are
    derived from that metadata, not from Zotero collections or tags.
    """
    if not changed:
        return {}
    index = _load_cached_index()
    if index is None:
        built = "which has not been built yet"
    else:
        built = f"last built {(index.get('generated_at') or '')[:10] or 'at an unknown time'}"
    return {
        "semantic_index_stale": True,
        "index_note": (
            f"Not yet visible to semantic_search, list_categories or ask_library: "
            f"they read a cached index {built}. Run `research-admin all` to include this change."
        ),
    }


def _hydrate_paper(key: str, index: dict | None) -> dict | None:
    """Look up a paper key in the cached index first (fast), fall back to Zotero."""
    if index is not None:
        for cat_data in index.get("categories", {}).values():
            for p in cat_data.get("papers", []):
                if p.get("key") == key:
                    return p
    return zc.get_paper(key)


async def handle_tool(name: str, arguments: dict) -> list[types.TextContent]:
    from .discovery import handlers as discovery_handlers
    discovery_text = discovery_handlers.handle(name, arguments)
    if discovery_text is not None:
        return _text(discovery_text)
    from .briefings import handlers as briefing_handlers
    briefing_text = briefing_handlers.handle(name, arguments)
    if briefing_text is not None:
        return _text(briefing_text)

    if name == "search_papers":
        results = zc.search_papers(arguments["query"], arguments.get("limit", 20))
        if not results:
            return _text("No papers found.")
        return _text(json.dumps(results, indent=2))

    if name == "get_paper":
        paper = zc.get_paper(arguments["key"])
        if not paper:
            return _text(f"No paper found with key '{arguments['key']}'.")
        return _text(json.dumps(paper, indent=2))

    if name == "list_collections":
        cols = zc.list_collections()
        if not cols:
            return _text("No collections found.")
        return _text(json.dumps(cols, indent=2))

    if name == "get_collection_papers":
        papers = zc.get_collection_papers(arguments["collection_name"], arguments.get("limit", 50))
        if not papers:
            return _text(f"No papers found in collection matching '{arguments['collection_name']}'.")
        return _text(json.dumps(papers, indent=2))

    if name == "get_recent_papers":
        papers = zc.get_recent_papers(arguments.get("limit", 20))
        return _text(json.dumps(papers, indent=2))

    if name == "get_annotations":
        annotations = zc.get_annotations(arguments["key"])
        if not annotations:
            return _text("No notes or annotations found for this item.")
        return _text(json.dumps(annotations, indent=2))

    if name == "get_tags":
        tags = zc.get_tags()
        return _text(json.dumps(tags, indent=2))

    if name == "get_papers_by_tag":
        papers = zc.get_papers_by_tag(arguments["tag"], arguments.get("limit", 50))
        if not papers:
            return _text(f"No papers found with tag '{arguments['tag']}'.")
        return _text(json.dumps(papers, indent=2))

    if name == "get_fulltext":
        ft = zc.get_fulltext(arguments["key"], arguments.get("char_limit", 40000))
        if not ft["content"]:
            return _text(f"Full text not available: {ft['error']}")
        note = f" [truncated from {ft['total_chars']:,} chars]" if ft["truncated"] else ""
        return _text(f"{ft['content']}{note}")

    if name == "get_fulltext_batch":
        fake_papers = [{"key": k} for k in arguments["keys"]]
        papers = zc.get_fulltext_batch(fake_papers, arguments.get("max_papers", 5), arguments.get("char_limit", 3000))
        out = []
        for p in papers:
            if "fulltext" not in p:
                # Enough papers already had text, or the scan budget ran out
                out.append({"key": p["key"], "error": "not_fetched"})
                continue
            ft = p["fulltext"]
            if ft.get("content"):
                out.append({"key": p["key"], "content": ft["content"], "truncated": ft["truncated"]})
            else:
                out.append({"key": p["key"], "error": ft.get("error", "unknown")})
        return _text(json.dumps(out, indent=2))

    if name == "semantic_search":
        return await _handle_semantic_search(arguments)

    if name == "list_categories":
        return _handle_list_categories()

    if name == "get_category_papers":
        return _handle_get_category_papers(arguments)

    if name == "ask_library":
        return await _handle_ask_library(arguments)

    if name == "get_nearest_papers":
        return _handle_get_nearest_papers(arguments)

    if name == "get_topic_summary":
        return _handle_get_topic_summary(arguments)

    # ── Write tool dispatch ──────────────────────────────────────────────
    if name == "add_paper":
        result = zc.create_paper(**arguments)
        changed = not result.get("duplicate") and "error" not in result
        return _text(json.dumps({**result, **_index_note(changed)}, indent=2))

    if name == "add_papers_batch":
        result = zc.create_papers_batch(
            arguments["papers"],
            force=arguments.get("force", False),
        )
        return _text(json.dumps({**result, **_index_note(bool(result["created"]))}, indent=2))

    if name == "add_to_collection":
        result = zc.add_to_collection(arguments["item_key"], arguments["collection_key"])
        return _text(json.dumps(result, indent=2))

    if name == "remove_from_collection":
        result = zc.remove_from_collection(arguments["item_key"], arguments["collection_key"])
        return _text(json.dumps(result, indent=2))

    if name == "add_tag":
        result = zc.add_tag(arguments["item_key"], arguments["tag"])
        return _text(json.dumps(result, indent=2))

    if name == "remove_tag":
        result = zc.remove_tag(arguments["item_key"], arguments["tag"])
        return _text(json.dumps(result, indent=2))

    if name == "update_paper":
        item_key = arguments.pop("item_key")
        result = zc.update_paper(item_key, **arguments)
        # Categories and embeddings are derived from title/abstract/authors/year.
        indexed_fields = {"title", "abstract", "year", "doi"}
        changed = bool(indexed_fields & set(arguments)) and "error" not in result
        return _text(json.dumps({**result, **_index_note(changed)}, indent=2))

    if name == "attach_pdf":
        result = zc.attach_pdf(arguments["item_key"], arguments["pdf_path"])
        return _text(json.dumps(result, indent=2))

    if name == "create_collection":
        result = zc.create_collection(arguments["name"], arguments.get("parent_key"))
        return _text(json.dumps(result, indent=2))

    return _text(f"Unknown tool: {name}")


# ── Index-aware / semantic handlers ───────────────────────────────────────────

async def _handle_semantic_search(arguments: dict) -> list[types.TextContent]:
    """The same ranking as the app's search page: meaning first (abstracts, and passages inside
    the PDFs when that store is built), with the query's words in the title or authors as a boost."""
    from . import embeddings, fulltext
    from .search import library_search
    index, emb = _load_cached_index(), embeddings.load_embeddings()
    if not index:
        return _text("No library index cached. Run `research-admin refresh` first.")
    if emb is None:
        return _text(f"No embeddings cache at {embeddings.EMBEDDINGS_PATH}. Run `research-admin embed`.")
    found = library_search(arguments["query"], index, emb, limit=arguments.get("limit", 20),
                           fulltext=fulltext.cached_fulltext())
    papers = []
    for r in found["results"]:
        paper = {**r["paper"], "score": round(r["score"], 4), "category": r["topic"]}
        if r["matched"]:
            paper["matched"] = r["matched"]
        if r["passage"]:
            paper["passage"] = r["passage"]
        papers.append(paper)
    if not papers:
        return _text("No papers found.")
    if not found["semantic"]:
        return _text("The embedding service could not be reached, so these are plain word matches:\n"
                     + json.dumps(papers, indent=2))
    return _text(json.dumps(papers, indent=2))


def _handle_list_categories() -> list[types.TextContent]:
    index = _load_cached_index()
    if not index:
        return _text("No library index cached. Run `research-admin refresh` first.")
    from .contents import load_topic_summaries
    written = load_topic_summaries()
    out = []
    for name, data in sorted(index["categories"].items(),
                             key=lambda x: -len(x[1].get("papers", []))):
        subs = data.get("subcategories") or {}
        out.append({
            "name": name,
            "summary": data.get("summary", ""),
            "paper_count": len(data.get("papers", [])),
            "has_topic_summary": name in written,
            "subcategories": [
                {"name": sn, "paper_count": len(keys)}
                for sn, keys in sorted(subs.items(), key=lambda kv: -len(kv[1]))
            ],
        })
    return _text(json.dumps(out, indent=2))


def _handle_get_category_papers(arguments: dict) -> list[types.TextContent]:
    index = _load_cached_index()
    if not index:
        return _text("No library index cached. Run `research-admin refresh` first.")
    cat_name = arguments["category"]
    cat_data = index["categories"].get(cat_name)
    if cat_data is None:
        available = ", ".join(sorted(index["categories"].keys())[:10])
        return _text(f"Category '{cat_name}' not found. Known categories include: {available}...")

    papers = cat_data.get("papers", [])
    subcategory = arguments.get("subcategory")
    if subcategory:
        sub_keys = (cat_data.get("subcategories") or {}).get(subcategory)
        if sub_keys is None:
            subs = list((cat_data.get("subcategories") or {}).keys())
            return _text(f"Subcategory '{subcategory}' not found in '{cat_name}'. "
                         f"Known subcategories: {', '.join(subs) or '(none)'}")
        sub_key_set = set(sub_keys)
        papers = [p for p in papers if p["key"] in sub_key_set]

    papers = papers[: arguments.get("limit", 50)]
    return _text(json.dumps(papers, indent=2))


def _handle_get_nearest_papers(arguments: dict) -> list[types.TextContent]:
    from . import embeddings
    from .linkmap import nearest_papers
    from .links import paper_link

    index = _load_cached_index()
    if not index:
        return _text("No library index cached. Run `research-admin refresh` first.")
    emb = embeddings.load_embeddings()
    if emb is None:
        return _text(f"No embeddings cache at {embeddings.EMBEDDINGS_PATH}. Run `research-admin embed`.")

    key = arguments["key"]
    limit = max(1, min(int(arguments.get("limit", 10)), 50))
    start = _hydrate_paper(key, index) if any(
        p.get("key") == key for c in index["categories"].values() for p in c.get("papers", [])) else None
    if start is None:
        return _text(f"Paper '{key}' is not in the cached index. It may be new: run `research-admin all`, "
                     "or find it with search_papers to check the key.")

    near = nearest_papers(key, index, emb, n=limit)
    out = {
        "paper": {"key": key, "title": start.get("title"), "link": paper_link(start)},
        "note": "Similarity is cosine distance between title+abstract embeddings, not citation.",
        "nearest": [
            {"key": n["key"], "score": n["score"], "topic": n["topic"],
             "title": n["paper"].get("title"), "authors": n["paper"].get("authors", []),
             "year": n["paper"].get("year", ""), "doi": n["paper"].get("doi", ""),
             "link": paper_link(n["paper"])}
            for n in near
        ],
    }
    return _text(json.dumps(out, indent=2))


def _match_topic(wanted: str, names) -> tuple[str | None, list[str]]:
    """Exact, then case-insensitive, then unique substring match. Returns (name, candidates)."""
    if wanted in names:
        return wanted, []
    low = wanted.strip().lower()
    exact = [n for n in names if n.lower() == low]
    if len(exact) == 1:
        return exact[0], []
    partial = [n for n in names if low and low in n.lower()]
    if len(partial) == 1:
        return partial[0], []
    return None, partial


def _handle_get_topic_summary(arguments: dict) -> list[types.TextContent]:
    import re
    from .contents import load_topic_summaries, short_cite, topic_fingerprint
    from .links import paper_link

    index = _load_cached_index()
    if not index:
        return _text("No library index cached. Run `research-admin refresh` first.")
    categories = index["categories"]
    name, candidates = _match_topic(arguments["topic"], list(categories))
    if name is None:
        if candidates:
            return _text(f"'{arguments['topic']}' matches several topics: {'; '.join(candidates)}. Pick one.")
        return _text(f"No topic called '{arguments['topic']}'. Topics: {'; '.join(sorted(categories))}.")

    cat = categories[name]
    summary = load_topic_summaries().get(name)
    if not summary:
        return _text(f"No written summary for '{name}' yet. Run `research-admin contents`. "
                     f"Short index summary: {cat.get('summary', '')}")

    by_key = {p["key"]: p for c in categories.values() for p in c.get("papers", [])}
    subs = cat.get("subcategories") or {}
    texts = [summary.get("overview", "")] + list((summary.get("subtopics") or {}).values())
    cited = []
    for t in texts:
        for group in re.findall(r"\[([^\]]+)\]", t or ""):
            cited.extend(k.strip() for k in re.split(r"[,;]", group))
    cited.extend(summary.get("key_papers", []))
    citations = {k: {"cite": short_cite(by_key[k]), "title": by_key[k].get("title"), "link": paper_link(by_key[k])}
                 for k in dict.fromkeys(cited) if k in by_key}

    out = {
        "topic": name,
        "paper_count": len(cat.get("papers", [])),
        "generated_at": summary.get("generated_at"),
        "stale": summary.get("fingerprint") != topic_fingerprint(cat),
        "overview": summary.get("overview", ""),
        "subtopics": [
            {"name": sub, "paper_count": len(subs.get(sub, [])), "note": note}
            for sub, note in (summary.get("subtopics") or {}).items()
        ],
        "start_with": [{"key": k, **citations[k]} for k in summary.get("key_papers", []) if k in citations],
        "citations": citations,
    }
    if out["stale"]:
        out["note"] = "This summary predates the topic's latest papers. Run `research-admin contents` to refresh it."
    return _text(json.dumps(out, indent=2))


async def _handle_ask_library(arguments: dict) -> list[types.TextContent]:
    from . import embeddings
    import anthropic

    question = arguments["question"]
    top_k_cats = arguments.get("top_k_cats", 3)
    top_k_papers = arguments.get("top_k_papers", 8)
    use_fulltext = arguments.get("use_fulltext", False)

    try:
        ranking = embeddings.search_by_category(
            question, top_k_cats=top_k_cats, top_k_papers=top_k_papers
        )
    except FileNotFoundError as e:
        return _text(str(e))

    index = _load_cached_index()
    hydrated = []
    for hit in ranking["papers"]:
        paper = _hydrate_paper(hit["key"], index)
        if paper:
            hydrated.append({**paper, "score": hit["score"], "category": hit["category"]})

    if not hydrated:
        return _text("No relevant papers found for this question.")

    # Fetch full text for 3 papers that have it, rather than the top 3 outright:
    # highly ranked papers often have no PDF, which left this on abstracts only.
    fulltext_map: dict[str, str] = {}
    if use_fulltext:
        batch = zc.get_fulltext_batch(hydrated, max_papers=3, char_limit=4000, max_attempts=8)
        for p in batch:
            ft = p.get("fulltext", {})
            if ft.get("content"):
                fulltext_map[p["key"]] = ft["content"]

    # Build context for Claude
    parts = []
    for p in hydrated:
        header = (
            f"[{p['key']}] {p['title']} ({p.get('year') or 'n.d.'}) — "
            f"category: {p['category']}"
        )
        body = fulltext_map.get(p["key"]) or p.get("abstract") or "(no abstract)"
        parts.append(f"{header}\n{body}")
    context = "\n\n---\n\n".join(parts)

    cat_list = ", ".join(f"{c['name']} ({c['score']:.2f})" for c in ranking["categories"])
    prompt = (
        f"Question: {question}\n\n"
        f"The following papers were drawn from these library categories (by semantic relevance): "
        f"{cat_list}.\n\n"
        f"Answer the question using only these papers. Cite specific papers by their key in square "
        f"brackets, e.g. [ABC123]. If the papers do not address the question, say so.\n\n"
        f"Papers:\n{context}"
    )

    client = anthropic.Anthropic()
    response = client.messages.create(
        model=SONNET,
        max_tokens=8000,  # room for thinking as well as the answer
        output_config={"effort": "medium"},
        messages=[{"role": "user", "content": prompt}],
    )
    answer = response_text(response)

    payload = {
        "answer": answer,
        "categories_consulted": ranking["categories"],
        "papers_consulted": [
            {"key": p["key"], "title": p["title"], "year": p.get("year"),
             "category": p["category"], "score": round(p["score"], 4)}
            for p in hydrated
        ],
        "used_fulltext_for": list(fulltext_map.keys()),
    }
    return _text(json.dumps(payload, indent=2))
