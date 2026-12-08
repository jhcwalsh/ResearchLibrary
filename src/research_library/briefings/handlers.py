"""The two briefing tools Claude Desktop sees. Both only read: briefings are built on the
Mini (the web app's Briefings page, or `research-admin briefing` there) and reach this
machine with `research-admin pull`.
"""
from . import build, gather, store

TOOL_NAMES = {"get_briefing", "list_briefings"}
WHERE_TO_BUILD = "Briefings are built on the web app's Briefings page (or `research-admin briefing` on the Mini), not from here."


def _embed_query(question: str):
    from ..embeddings import _embed_query as embed
    return embed(question)


def _library() -> tuple[dict | None, dict | None, dict]:
    """(embeddings, PDF passage store, papers by key), each None or empty when not on disk."""
    from .. import analysis, embeddings, fulltext
    index = analysis.load_cached_index() or {"categories": {}}
    papers = {p["key"]: p for c in index["categories"].values() for p in c.get("papers", [])}
    return embeddings.load_embeddings(), fulltext.cached_fulltext(), papers


def stale_note(briefing: dict, emb: dict | None, fulltext: dict | None, papers: dict) -> str:
    """One paragraph naming papers that have arrived and may bear on the briefing, or ""."""
    if emb is None:
        return ""
    keys = gather.stale_keys(briefing, emb, fulltext)
    if not keys:
        return ""
    from ..contents import short_cite
    names = "; ".join(f"{short_cite(papers[k])}, {papers[k].get('title', '')}" if k in papers else k for k in keys)
    count = "1 paper has" if len(keys) == 1 else f"{len(keys)} papers have"
    return f"{count} arrived that may bear on this since it was written: {names}. Rebuild it to take them in."


def _get(topic: str, depth: str) -> str:
    slug, nearest = store.find(topic, embed_query=_embed_query)
    if slug is None:
        lines = [f"No briefing on \"{topic}\" yet. {WHERE_TO_BUILD}"]
        if nearest:
            lines += ["Nearest existing briefings:"] + [f"- {n['topic']} (written {n['built_at'][:10]})" for n in nearest]
        return "\n".join(lines)
    briefing = store.load_briefing(slug)
    if briefing is None:
        return f"The briefing \"{slug}\" is listed but its file is missing. Run `research-admin pull`."
    text = build.full_text(briefing) if depth == "full" else build.quick_text(briefing)
    emb, fulltext, papers = _library()
    note = stale_note(briefing, emb, fulltext, papers)
    return text + (f"\n{note} {WHERE_TO_BUILD}\n" if note else "")


def _list() -> str:
    built = [e for e in store.load_index().values() if e.get("built_at")]
    if not built:
        return f"No briefings yet. {WHERE_TO_BUILD}"
    built.sort(key=lambda e: e["built_at"], reverse=True)
    return "\n".join(f"- {e['topic']} [{e['slug']}]: written {e['built_at'][:10]}, {e.get('papers', 0)} papers "
                     f"({e.get('pdf_papers', 0)} read inside the PDF)" for e in built)


def handle(name: str, arguments: dict) -> str | None:
    """Text for one of the briefing tools, or None if the name is not ours."""
    if name not in TOOL_NAMES:
        return None
    arguments = arguments or {}
    try:
        if name == "list_briefings":
            return _list()
        topic = str(arguments.get("topic") or "").strip()
        if not topic:
            return "Give a topic, for example: momentum crashes."
        return _get(topic, str(arguments.get("depth") or "quick"))
    except Exception as exc:  # a damaged file must not take the tool down
        return f"The briefings could not be read ({type(exc).__name__}: {exc}). Run `research-admin pull` to copy them again."
