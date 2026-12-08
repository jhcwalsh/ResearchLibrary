"""Building one briefing: gather, screen, draft, check every claim, rewrite once, store.

Every outside call is a parameter (`ask` for the model, `embed_query` for Voyage), so the
tests run the whole build with fakes. Nothing here is called by the nightly job.
"""
from datetime import datetime
from pathlib import Path

import numpy as np

from ..contents import short_cite
from ..links import paper_link
from . import gather, store, verify, write

MIN_RELEVANT = 2      # fewer papers than this bearing on the question: nothing is built
THIN_BELOW = 4        # fewer than this: built, and the banner says the library is thin
MIN_QUICK_CLAIMS = 2  # a quick layer with fewer standing claims is a failed build
LONG_WORDS = 450      # the page marks a quick layer longer than this


def banner(relevant: int, pdf: int) -> str:
    built = f"Built from {relevant} library papers ({pdf} read inside the PDF)."
    return f"The library is thin on this: only {relevant} papers bear on it. {built}" if relevant < THIN_BELOW else built


def _quick_words(quick: dict) -> int:
    parts = [quick.get("headline", "")] + [c["text"] for c in quick["what_we_know"] + quick["thin_or_contested"]]
    parts += [p.get("why", "") for p in quick.get("papers_to_name") or []]
    return sum(len(str(part).split()) for part in parts)


def _place(kept: dict, where: str, claim: dict) -> None:
    dict(verify.claim_lists(kept))[where].append(claim)


def build_briefing(topic: str, refresh: bool = False, progress=None, ask=None, embed_query=None,
                   index: dict | None = None, emb: dict | None = None, fulltext: dict | None = None,
                   root: Path | None = None, now: datetime | None = None) -> dict:
    """Build and store the briefing for `topic`. Returns the stored briefing, or one of
    {"status": "exists", "briefing"}, {"status": "busy"}, {"status": "nothing", "relevant": n},
    {"status": "failed", "error"}. Never raises once the build has started.
    """
    step = progress or (lambda msg: None)
    now = now or datetime.now()
    slug = store.slugify(topic)
    existing = store.load_briefing(slug, root)
    if existing and not refresh:
        return {"status": "exists", "slug": slug, "briefing": existing}
    if not store.mark_building(slug, topic, now, root):
        return {"status": "busy", "slug": slug}

    def say(msg: str) -> None:
        store.mark_step(slug, msg, root)
        step(msg)

    removed: list[dict] = []
    try:
        if index is None:
            from ..analysis import load_cached_index
            index = load_cached_index()
            if index is None:
                raise FileNotFoundError("no library index; run `research-admin refresh` first")
        if emb is None:
            from .. import embeddings
            emb = embeddings.load_embeddings()
            if emb is None:
                raise FileNotFoundError("no embeddings; run `research-admin embed` first")
            from .. import fulltext as fulltext_store
            fulltext = fulltext_store.load_fulltext() if fulltext is None else fulltext
        if embed_query is None:
            from ..embeddings import _embed_query as embed_query
        ask = ask or write.Asker()
        papers = {p["key"]: p for c in index["categories"].values() for p in c.get("papers", [])}

        say("finding the closest papers")
        qvec = np.asarray(embed_query(topic), dtype=np.float32)
        ranked = [(k, s) for k, s in gather.rank(qvec, emb, fulltext) if k in papers][:gather.TOP_PAPERS]
        top_keys = [k for k, _ in ranked]
        relevant = write.screen(topic, top_keys, papers, ask)
        if len(relevant) < MIN_RELEVANT:
            store.clear_building(slug, root)
            return {"status": "nothing", "slug": slug, "relevant": len(relevant)}

        sources, pdf_keys = gather.source_texts(relevant, papers, qvec, fulltext)
        say(f"read {len(relevant)} papers, drafting")
        drafted = write.draft(topic, sources, papers, ask)
        total = sum(len(claims) for _, claims in verify.claim_lists(drafted))
        say(f"checking {total} claims")
        judge = write.judge_with(ask)
        kept, partial, removed = verify.check_all(drafted, sources, judge)
        if partial:
            say(f"rewriting {len(partial)} claims")
            rewritten = write.rewrite(partial, sources, ask)
            for i, item in enumerate(partial):
                claim = rewritten.get(i) or item["claim"]
                result = verify.check_claim(claim, sources, judge) if i in rewritten else {"verdict": "partial", "reason": item["reason"]}
                if result["verdict"] == "ok":
                    _place(kept, item["where"], {"text": claim["text"], "keys": [s["key"] for s in result["support"]],
                                                 "support": result["support"]})
                else:  # no third round
                    removed.append({"text": claim.get("text", ""), "keys": claim.get("keys") or [],
                                    "verdict": result["verdict"], "reason": result["reason"]})

        quick = kept["quick"]
        if len(quick["what_we_know"]) + len(quick["thin_or_contested"]) < MIN_QUICK_CLAIMS:
            error = "too few claims survived checking"
            store.mark_failed(slug, error, root, removed=removed)
            return {"status": "failed", "slug": slug, "error": error, "removed": removed}

        quick["banner"] = banner(len(relevant), len(pdf_keys))
        quick["papers_to_name"] = [p for p in quick.get("papers_to_name") or [] if p.get("key") in sources]
        kept["detail"]["sections"] = [s for s in kept["detail"]["sections"] if s["claims"]]
        kept["detail"]["papers"] = {
            k: {"cite": short_cite(papers[k]), "title": papers[k].get("title", ""), "year": str(papers[k].get("year") or ""),
                "link": paper_link(papers[k]), "read_as": "pdf" if k in pdf_keys else "abstract"} for k in relevant}
        briefing = {
            "slug": slug, "topic": (existing or {}).get("topic") or topic.strip(), "aliases": (existing or {}).get("aliases") or [],
            "question_vector": [round(float(x), 6) for x in qvec],
            "built_at": now.isoformat(timespec="seconds"), "model": f"{write.SONNET} / {write.HAIKU}", "status": "fresh",
            "quick": quick, "detail": kept["detail"], "removed": removed, "sources": sources,
            "provenance": {"library_keys": top_keys, "relevant_keys": relevant, "pdf_keys": pdf_keys,
                           "scores": {k: round(float(s), 4) for k, s in ranked}, "quick_words": _quick_words(quick)},
            "usage": dict(getattr(ask, "usage", None) or {}),
        }
        store.save_briefing(briefing, root)
        say("done")
        return briefing
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        store.mark_failed(slug, error, root, removed=removed)
        return {"status": "failed", "slug": slug, "error": error}


def start_build(topic: str, refresh: bool = False, **kwargs):
    """Run build_briefing in a background thread (the web page's Build button) and return the thread.

    The outcome is read from the index: "building" with the step reached, then "fresh" or "failed".
    """
    import threading
    thread = threading.Thread(target=build_briefing, args=(topic,), kwargs={"refresh": refresh, **kwargs},
                              name=f"briefing-{store.slugify(topic)}", daemon=True)
    thread.start()
    return thread


def _cites(claim: dict, papers: dict) -> str:
    return " ".join(f"[{papers.get(k, {}).get('cite', k)}]" for k in claim.get("keys") or [])


def quick_text(briefing: dict) -> str:
    """The five-minute layer as plain text, for the command line and Claude Desktop."""
    quick, papers = briefing["quick"], briefing["detail"].get("papers", {})
    lines = [briefing["topic"], quick["banner"], f"Written {briefing['built_at'][:10]}.", "", quick.get("headline", ""), ""]
    for title, claims in (("What we know", quick["what_we_know"]), ("Thin or contested", quick["thin_or_contested"])):
        if claims:
            lines += [title] + [f"- {c['text']} {_cites(c, papers)}" for c in claims] + [""]
    if quick.get("papers_to_name"):
        lines += ["Papers to name"] + [f"- {papers.get(p['key'], {}).get('cite', p['key'])}: "
                                       f"{papers.get(p['key'], {}).get('title', '')}. {p.get('why', '')}"
                                       for p in quick["papers_to_name"]] + [""]
    if briefing.get("removed"):
        lines.append(f"{len(briefing['removed'])} drafted claims failed checking and were removed.")
    return "\n".join(lines).rstrip() + "\n"


def full_text(briefing: dict) -> str:
    """The quick layer followed by the detail sections, each claim with the passage it rests on."""
    papers = briefing["detail"].get("papers", {})
    lines = [quick_text(briefing)]
    for section in briefing["detail"].get("sections", []):
        lines += [f"## {section['title']}"]
        for c in section["claims"]:
            lines.append(f"- {c['text']} {_cites(c, papers)}")
            lines += [f"    {papers.get(s['key'], {}).get('cite', s['key'])}: \"{s['passage']}\"" for s in c.get("support") or []]
        lines.append("")
    if briefing.get("removed"):
        lines += ["## Removed after checking"] + [f"- {r['text']} ({r['verdict']}: {r['reason']})" for r in briefing["removed"]]
    return "\n".join(lines).rstrip() + "\n"
