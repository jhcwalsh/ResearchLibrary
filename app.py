import json
import os
import re
from pathlib import Path

import streamlit as st
import anthropic
from dotenv import load_dotenv

load_dotenv(override=True)

from src.research_library.zotero_client import (
    search_papers, get_recent_papers, list_collections,
    get_collection_papers, get_papers_by_tag, get_tags, get_annotations,
    get_fulltext, get_fulltext_batch, extract_pdf_text, PYMUPDF_AVAILABLE,
)
from src.research_library.analysis import build_index, load_cached_index
from src.research_library.llm import HAIKU, SONNET, response_text
from src.research_library.contents import (
    load_topic_summaries, render_citations, short_cite, topic_fingerprint,
)
from src.research_library.links import _extract_year, paper_link
from src.research_library.embeddings import load_embeddings
from src.research_library.linkmap import (
    DEFAULT_MIN_SIMILARITY, DEFAULT_NEIGHBOURS, build_link_graph, nearest_papers,
)
from src.research_library.mapview import render_map_html
from src.research_library.search import highlight, library_search, query_terms
from src.research_library.pdfs import load_pdf_keys
from src.research_library.fulltext import FULLTEXT_PATH, load_fulltext
from src.research_library.access import access_problem
from src.research_library.briefings import build as briefing_build, handlers as briefing_handlers, store as briefing_store
from src.research_library.briefings.write import ESTIMATE_USD
from src.research_library.discovery import inbox, keep as discovery_keep, store as discovery_store

def load_subcategories(cached_index: dict) -> dict:
    """Extract {category: {subcategory: [keys]}} from the cached index."""
    return {
        cat_name: cat_data.get("subcategories") or {}
        for cat_name, cat_data in cached_index.get("categories", {}).items()
    }

st.set_page_config(page_title="Research Library", page_icon="📚", layout="wide")

# On the Mini (AUTH_MODE=cloudflare) nothing renders without a verified Cloudflare sign-in.
_access_problem = access_problem(st.context.headers, os.environ)
if _access_problem:
    st.error(_access_problem)
    st.stop()

st.title("📚 Research Library")

mode = st.sidebar.radio("Mode", ["Contents", "Inbox", "Archive", "Paper Map", "Briefings", "Search & Ask", "Browse Collections",
                                 "Browse Tags", "Recent Papers", "Library Index"])


def format_paper(p):
    authors = ", ".join(p["authors"]) if p["authors"] else "Unknown"
    year = f" ({p['year']})" if p["year"] else ""
    pub = f" — *{p['publication']}*" if p["publication"] else ""
    doi = f" | [DOI](https://doi.org/{p['doi']})" if p["doi"] else ""
    url = f" | [Link]({p['url']})" if p["url"] else ""
    tags = f"\n\n🏷 {', '.join(p['tags'])}" if p["tags"] else ""
    return f"**{p['title']}**{year}\n\n{authors}{pub}{doi}{url}{tags}"


def extract_keywords(query):
    client = anthropic.Anthropic()
    msg = client.messages.create(
        model=HAIKU,
        max_tokens=2000,  # thinking counts toward this; 50 could leave no room for the keywords
        output_config={"effort": "low"},
        messages=[{
            "role": "user",
            "content": f"Extract 2-4 search keywords from this query for a Zotero academic library search. Return only the keywords, space-separated, nothing else: {query}"
        }]
    )
    return response_text(msg).strip()


@st.cache_resource(max_entries=1, show_spinner="Loading the PDF text...")
def cached_fulltext(mtime: float):
    """The PDF passages, loaded once per build of the store (the argument is the file's age)."""
    return load_fulltext()


def ask_claude(question, papers, use_fulltext=False):
    client = anthropic.Anthropic()
    parts = []
    for p in papers:
        ft = p.get("fulltext", {}) if use_fulltext else {}
        if use_fulltext and ft.get("content"):
            trunc = " [truncated]" if ft.get("truncated") else ""
            parts.append(
                f"Title: {p['title']}\nAuthors: {', '.join(p['authors'])}\nYear: {p['year']}\n"
                f"Full text{trunc}:\n{ft['content']}"
            )
        elif p.get("abstract"):
            parts.append(
                f"Title: {p['title']}\nAuthors: {', '.join(p['authors'])}\nYear: {p['year']}\n"
                f"Abstract: {p['abstract']}"
            )

    if not parts:
        parts = [f"- {p['title']} ({', '.join(p['authors'])})" for p in papers]

    context = "\n\n---\n\n".join(parts)
    with client.messages.stream(
        model=SONNET,
        max_tokens=8000,  # room for thinking as well as the answer
        output_config={"effort": "medium"},
        messages=[{
            "role": "user",
            "content": f"Based on these papers from my Zotero library, answer this question: {question}\n\nPapers:\n{context}"
        }]
    ) as stream:
        return response_text(stream.get_final_message())


def md_safe(text: str) -> str:
    """Stop titles and summaries tripping Streamlit markdown: $ starts LaTeX, [ ] break links."""
    return (text or "").replace("$", r"\$")


def paper_line(p: dict) -> str:
    # Zotero keeps italics as HTML in some titles, e.g. "Returns: <i>58 Years</i>"
    title = re.sub(r"<[^>]+>", "", p["title"])
    title = md_safe(title).replace("[", "(").replace("]", ")")
    return f"- [{title}]({paper_link(p)}) · {short_cite(p)}"


def render_claims(title: str, claims: list[dict], papers: dict):
    """A list of checked claims with links to the papers they cite, and the passages they rest on."""
    if not claims:
        return
    st.markdown(f"**{title}**")
    st.markdown(briefing_build.claims_markdown(claims, papers))
    with st.expander("The passages these rest on"):
        st.markdown(briefing_build.claims_markdown(claims, papers, passages=True))


def show_inbox_messages():
    """Outcome of the last Keep, Dismiss or Consider, shown once after the rerun."""
    for level, text in st.session_state.pop("inbox_messages", []):
        getattr(st, level)(md_safe(text))


@st.cache_resource(max_entries=1, show_spinner=False)
def load_decided(mtime: float):
    """The papers already kept or dismissed, made ready for the interest score; read again when the
    ledger changes (the argument is the ledger file's age, and is the cache key). Kept as a resource
    so the vectors are not copied on every rerun."""
    from src.research_library.discovery import taste   # the same module object the inbox code uses
    return taste.prepare(discovery_store.decided_candidates())


def ledger_stamp() -> float:
    path = discovery_store.DISCOVERY_DIR / "seen.json"
    return path.stat().st_mtime if path.exists() else 0.0


def render_inbox_card(cand: dict, papers_by_key: dict, status: str = "pending", key_prefix: str = "inbox"):
    """One discovered paper: what the Claude Desktop card shows, plus Keep and Dismiss while it is pending."""
    with st.container(border=True):
        title = md_safe(inbox.clean_title(cand.get("title")) or "Untitled").replace("[", "(").replace("]", ")")
        url = inbox.safe_url(cand.get("url"))
        star = "★ " if status == "pending" and inbox.tier_of(cand) == "top" and cand.get("interest") else ""
        st.markdown(f"{star}**[{title}]({url})**" if url else f"{star}**{title}**")

        facts = [short_cite(cand), cand.get("venue") or cand.get("source", ""), cand.get("published", "")]
        if inbox.fit_of(cand) is not None:
            facts.append(f"fit {inbox.fit_of(cand):.2f}")
        if cand.get("recommendation"):
            facts.append(f"recommend: {cand['recommendation']}")
        left = cand["days_left"]
        if status == "pending":
            facts.append("expires at the next run" if left == 0 else f"{left} day{'s' if left != 1 else ''} left")
        st.caption(md_safe(" · ".join(f for f in facts if f)))
        why = ((cand.get("interest") or {}).get("reasons") or [])[:3]
        if why and status == "pending":
            st.caption(md_safe(" · ".join(why)))

        reason = cand.get("reason") or ""
        if cand.get("summary"):
            st.markdown(md_safe(cand["summary"]))
        elif not cand.get("abstract"):
            st.caption("No abstract on the source page, so there is no summary.")
        elif reason.startswith("summary failed"):
            st.caption(md_safe(f"Summary unavailable ({reason})."))
        if cand.get("why_it_fits"):
            st.markdown(md_safe(f"**Why it fits:** {cand['why_it_fits']}"))
        nearest = [short_cite(papers_by_key[n["key"]]) for n in cand.get("nearest", [])
                   if n.get("key") in papers_by_key]
        if nearest:
            st.caption(md_safe("Nearest owned: " + "; ".join(nearest)))
        if reason and not reason.startswith("summary failed"):
            st.caption(md_safe(f"Reason: {reason}"))

        if status != "pending":
            st.caption(f"**{inbox.status_caption({**cand, 'status': status})}**")
            return
        keep_col, dismiss_col, _ = st.columns([1, 1, 6])
        if keep_col.button("Keep", key=f"{key_prefix}_keep_{cand['id']}", type="primary"):
            with st.spinner("Filing in Zotero and looking for the PDF..."):
                results = discovery_keep.keep_candidates([cand["id"]])
            st.session_state["inbox_messages"] = [inbox.keep_message(r) for r in results]
            st.rerun()
        if dismiss_col.button("Dismiss", key=f"{key_prefix}_dismiss_{cand['id']}"):
            discovery_keep.dismiss_candidates([cand["id"]])
            st.rerun()


def by_year_desc(papers: list[dict]) -> list[dict]:
    return sorted(papers, key=lambda p: _extract_year(p.get("year") or "") or "0", reverse=True)


def render_topic(name: str, cat: dict, summary: dict | None, papers_by_key: dict):
    """One topic on the Contents page: cited overview, papers to start with, subtopics."""
    papers = cat["papers"]
    subs = cat.get("subcategories") or {}
    st.subheader(name)
    st.caption(f"{len(papers)} papers · {len(subs)} subtopics")

    if summary:
        if summary.get("fingerprint") != topic_fingerprint(cat):
            st.caption("This summary predates the topic's latest papers. "
                       "Run `research-admin contents` to refresh it.")
        st.markdown(render_citations(md_safe(summary["overview"]), papers_by_key))
        key_papers = [papers_by_key[k] for k in summary.get("key_papers", []) if k in papers_by_key]
        if key_papers:
            st.markdown("**Start with**")
            st.markdown("\n".join(paper_line(p) for p in key_papers))
    else:
        st.markdown(f"*{md_safe(cat['summary'])}*")

    st.markdown("#### Subtopics")
    by_key = {p["key"]: p for p in papers}
    grouped = set()
    notes = (summary or {}).get("subtopics", {})
    for sub in sorted(subs, key=lambda s: -len(subs[s])):
        sub_papers = [by_key[k] for k in subs[sub] if k in by_key]
        grouped.update(subs[sub])
        with st.expander(f"{sub} ({len(sub_papers)})"):
            if notes.get(sub):
                st.markdown(render_citations(md_safe(notes[sub]), papers_by_key))
            st.markdown("\n".join(paper_line(p) for p in by_year_desc(sub_papers)))
    rest = [p for p in papers if p["key"] not in grouped]
    if rest:
        with st.expander(f"Other papers ({len(rest)})"):
            st.markdown("\n".join(paper_line(p) for p in by_year_desc(rest)))


def paper_expander(p):
    """Render a single paper expander with metadata, full-text, and annotations."""
    with st.expander(f"{re.sub(r'<[^>]+>', '', p['title'])} ({p['year'] or '?'})"):  # Zotero titles carry <i> tags
        st.markdown(format_paper(p))
        if p["abstract"]:
            st.markdown(f"**Abstract:** {p['abstract']}")

        col1, col2 = st.columns(2)

        with col1:
            if st.button("Read full text", key=f"ft_{p['key']}"):
                with st.spinner("Fetching full text..."):
                    ft = get_fulltext(p["key"])
                st.session_state[f"ft_result_{p['key']}"] = ft

        with col2:
            if st.button("Get annotations", key=f"ann_{p['key']}"):
                with st.spinner("Fetching annotations..."):
                    annotations = get_annotations(p["key"])
                st.session_state[f"ann_result_{p['key']}"] = annotations

        # Show full text result
        ft = st.session_state.get(f"ft_result_{p['key']}")
        if ft is not None:
            if ft["content"]:
                if ft["truncated"]:
                    st.caption(f"Showing first {len(ft['content']):,} of {ft['total_chars']:,} chars "
                               f"({ft.get('indexed_pages', '?')}/{ft.get('total_pages', '?')} pages indexed)")
                st.text_area("Full text", ft["content"], height=300, key=f"ft_text_{p['key']}")
                paper_q = st.text_input("Ask about this paper", key=f"ft_q_{p['key']}")
                if paper_q:
                    with st.spinner("Thinking..."):
                        answer = ask_claude(paper_q, [{**p, "fulltext": ft}], use_fulltext=True)
                    st.info(answer)
            elif ft["error"] == "not_indexed":
                st.warning("Not indexed in Zotero.")
                if PYMUPDF_AVAILABLE and st.button("Extract from PDF", key=f"pdf_{p['key']}"):
                    with st.spinner("Downloading and extracting PDF..."):
                        ft2 = extract_pdf_text(p["key"])
                    if ft2["content"]:
                        st.text_area("Extracted text", ft2["content"], height=300, key=f"pdf_text_{p['key']}")
                    else:
                        st.error(f"Extraction failed: {ft2['error']}")
            elif ft["error"] == "no_attachment":
                st.warning("No PDF attachment found.")
            else:
                st.error(f"Could not retrieve full text: {ft['error']}")

        # Show annotations result
        annotations = st.session_state.get(f"ann_result_{p['key']}")
        if annotations is not None:
            if annotations:
                for a in annotations:
                    text = a.get("text") or a.get("note") or a.get("comment", "")
                    if text:
                        st.markdown(f"> {text}")
            else:
                st.write("No annotations.")


def _render_paper_list(papers):
    """Render a compact list of papers (title, authors, year, DOI)."""
    for p in papers:
        authors = ", ".join(p["authors"][:3])
        if len(p["authors"]) > 3:
            authors += " et al."
        year = f" ({p['year']})" if p["year"] else ""
        doi_link = f" · [DOI](https://doi.org/{p['doi']})" if p.get("doi") else ""
        st.markdown(f"**{p['title']}**{year}  \n{authors}{doi_link}")
        if p.get("abstract"):
            st.caption(p["abstract"][:200] + ("..." if len(p["abstract"]) > 200 else ""))


# ── Search & Ask ──────────────────────────────────────────────────────────────
if mode == "Contents":
    cached = load_cached_index()
    if not cached:
        st.info("No library index yet. Build one under Library Index, or run `research-admin refresh`.")
    else:
        categories = cached["categories"]
        summaries = load_topic_summaries()
        all_papers = {p["key"]: p for c in categories.values() for p in c["papers"]}
        topics = sorted(categories, key=lambda c: -len(categories[c]["papers"]))

        written = [s["generated_at"] for s in summaries.values() if s.get("generated_at")]
        st.caption(f"{cached['unique_papers']} papers · {len(topics)} topic areas"
                   + (f" · summaries written {max(written)[:10]}" if written else ""))
        if not summaries:
            st.info("Topic summaries haven't been written yet. Run `research-admin contents`. "
                    "Showing the short index summaries for now.")

        toc_col, body_col = st.columns([1, 3], gap="large")
        with toc_col:
            topic_filter = st.text_input("Filter topics", placeholder="e.g. private equity")
            shown = [t for t in topics if topic_filter.lower() in t.lower()]
            topic = st.radio("Topic areas", shown, key="contents_topic",
                             format_func=lambda t: f"{t} ({len(categories[t]['papers'])})") if shown else None
            if not shown:
                st.caption("No topic matches that filter.")
        with body_col:
            if topic:
                render_topic(topic, categories[topic], summaries.get(topic), all_papers)


# ── Inbox ─────────────────────────────────────────────────────────────────────
elif mode == "Inbox":
    from datetime import date as _date

    show_inbox_messages()

    moved = discovery_store.moved_message()
    if not moved:
        with st.form("consider", clear_on_submit=True):
            link_col, button_col = st.columns([5, 1], vertical_alignment="bottom")
            reference = link_col.text_input("Consider a link", placeholder="DOI, arXiv or SSRN link")
            if button_col.form_submit_button("Consider"):
                with st.spinner("Looking it up and scoring it against the library..."):
                    st.session_state["inbox_messages"] = [inbox.consider(reference)]
                st.rerun()

    pending = [] if moved else discovery_store.pending_candidates()
    if moved:
        st.info(moved)
    elif not pending:
        dates = discovery_store.digest_dates()
        st.info(f"Nothing pending. The latest digest is from {dates[0]}." if dates
                else "No digest has been written yet. Run `research-admin discover` to make one.")
    else:
        decided = load_decided(ledger_stamp())
        follow = discovery_store.load_follow()
        rec_col, topic_col, tier_col = st.columns(3)
        recs = rec_col.multiselect("Recommendation", inbox.RECS, default=inbox.RECS)
        totals = inbox.inbox_view(pending, _date.today(), decided=decided, follow=follow)
        topic = topic_col.selectbox("Topic", ["All"] + totals["topics"])
        tier_names = ["top", "middle", "low"]
        tiers = tier_col.multiselect("Tier", tier_names, default=tier_names)
        view = inbox.inbox_view(pending, _date.today(), recs=set(recs), topic=None if topic == "All" else topic,
                                tiers=set(tiers), decided=decided, follow=follow)

        header = f"{view['total']} pending"
        if view["expiring"]:
            header += f" · {view['expiring']} expire at the next run"
        if view["shown"] != view["total"]:
            header += f" · showing {view['shown']}"
        st.caption(header)

        cached = load_cached_index() or {"categories": {}}
        papers_by_key = {p["key"]: p for c in cached["categories"].values() for p in c.get("papers", [])}
        # Likely keeps first, the rest by topic, the unlikely ones folded away but counted.
        if view["top"]:
            st.subheader(f"Top picks ({len(view['top'])})")
            for cand in view["top"]:
                render_inbox_card(cand, papers_by_key)
        for name, cards in view["middle_groups"]:
            st.subheader(f"{name} ({len(cards)})")
            for cand in cards:
                render_inbox_card(cand, papers_by_key)
        low_count = sum(len(cards) for _, cards in view["low_groups"])
        if low_count:
            with st.expander(f"{low_count} less likely paper{'s' if low_count != 1 else ''}"):
                for name, cards in view["low_groups"]:
                    st.subheader(f"{name} ({len(cards)})")
                    for cand in cards:
                        render_inbox_card(cand, papers_by_key)

        if view["shown"]:
            st.divider()
            shown_ids = [c["id"] for _, cards in view["groups"] for c in cards]
            # The tick belongs to this exact list: change a filter and it has to be given again.
            folded = f" ({low_count} of them from the less likely list)" if low_count else ""
            sure = st.checkbox(f"Yes, dismiss all {len(shown_ids)} shown{folded}",
                               key=f"inbox_dismiss_sure_{inbox.selection_key(shown_ids)}")
            if st.button("Dismiss everything shown", disabled=not sure):
                done = discovery_keep.dismiss_candidates(shown_ids, bulk=True)
                count = sum(1 for r in done if r["status"] == "dismissed")
                st.session_state["inbox_messages"] = [("info", f"Dismissed {count} papers.")]
                st.rerun()
        else:
            st.caption("No pending paper matches those filters.")


# ── Archive ───────────────────────────────────────────────────────────────────
elif mode == "Archive":
    from datetime import date as _date

    show_inbox_messages()
    moved = discovery_store.moved_message()
    dates = [] if moved else discovery_store.digest_dates()
    if moved:
        st.info(moved)
    elif not dates:
        st.info("No digests yet. The daily run writes one each morning.")
    else:
        default = inbox.first_nonempty(dates, discovery_store.load_digest)
        day = st.selectbox("Day", dates, index=dates.index(default))
        digest = discovery_store.load_digest(day) or {"date": day}
        view = inbox.archive_view({**digest, "date": day}, discovery_store.load_ledger(), _date.today())

        stats = view["stats"]
        names = {"arxiv": "arXiv", "ssrn": "SSRN", "openalex": "OpenAlex", "journals": "Journals"}
        fetched = " · ".join(f"{names.get(src, src)} {n}" for src, n in (stats.get("fetched") or {}).items())
        bits = ([f"{fetched} fetched"] if fetched else []) + [f"{stats[k]} {k}" for k in ("new", "shown") if k in stats]
        if bits:
            st.caption(" · ".join(bits))

        if not view["cards"]:
            st.info("Nothing cleared the bar that day.")
        else:
            cached = load_cached_index() or {"categories": {}}
            papers_by_key = {p["key"]: p for c in cached["categories"].values() for p in c.get("papers", [])}
            topic = None
            for card in view["cards"]:
                if (card.get("topic") or "Unsorted") != topic:
                    topic = card.get("topic") or "Unsorted"
                    st.subheader(topic)
                render_inbox_card(card, papers_by_key, status=card["status"], key_prefix="archive")


# ── Paper Map ─────────────────────────────────────────────────────────────────
elif mode == "Paper Map":
    cached = load_cached_index()
    emb = load_embeddings()
    if not cached or not emb:
        st.info("The map needs the library index and embeddings. "
                "Run `research-admin refresh` then `research-admin embed`.")
    else:
        categories = cached["categories"]
        topics = sorted(categories, key=lambda c: -len(categories[c]["papers"]))
        all_papers = {p["key"]: p for c in categories.values() for p in c["papers"]}

        c1, c2, c3, c4 = st.columns([2, 1, 1, 2])
        scope = c1.selectbox("Scope", ["Whole library"] + topics,
                             format_func=lambda t: t if t == "Whole library"
                             else f"{t} ({len(categories[t]['papers'])})")
        neighbours = c2.slider("Links per paper", 1, 8, DEFAULT_NEIGHBOURS)
        floor = c3.slider("Similarity floor", 0.30, 0.90, DEFAULT_MIN_SIMILARITY, 0.01)
        highlight = c4.text_input("Highlight papers matching", placeholder="title or author")

        graph = build_link_graph(cached, emb, topic=None if scope == "Whole library" else scope,
                                 neighbours=neighbours, min_similarity=floor)
        s = graph["stats"]
        st.caption(f"{s['papers']} papers · {s['links']} links · {s['unlinked']} with no link at this floor. "
                   "A line joins two papers whose title and abstract say similar things "
                   f"(embedding similarity ≥ {floor:.2f}); these are not citations. "
                   "Hover a dot for its links, click to hold them (click again or use Release to let go), "
                   "double-click to open the paper, drag to rearrange, scroll to zoom.")
        if graph["nodes"]:
            st.components.v1.html(render_map_html(graph, highlight, height=720), height=740)

        st.markdown("#### Nearest papers")
        keys = sorted(all_papers, key=lambda k: all_papers[k]["title"].lower())
        picked = st.selectbox("Pick a paper", keys, index=None, placeholder="Type to search the library",
                              format_func=lambda k: f"{re.sub(r'<[^>]+>', '', all_papers[k]['title'])}"
                                                    f" · {short_cite(all_papers[k])}")
        if picked:
            lines = []
            for near in nearest_papers(picked, cached, emb, n=12):
                lines.append(f"{paper_line(near['paper'])} · {near['score']:.2f} · *{near['topic']}*")
            st.markdown(f"Closest to [{re.sub(r'<[^>]+>', '', all_papers[picked]['title'])}]"
                        f"({paper_link(all_papers[picked])}), best first:")
            st.markdown("\n".join(lines))


# ── Briefings ─────────────────────────────────────────────────────────────────
elif mode == "Briefings":
    from datetime import datetime
    st.caption("A briefing answers \"what do we know about X?\" from the papers in the library. Every claim was "
               "checked against the text of the paper it cites; claims that failed are listed, not hidden.")
    can_build = not (os.environ.get("PULL_FROM") or "").strip()
    index = briefing_store.load_index()
    now = datetime.now()

    if can_build:
        with st.form("briefing_build", clear_on_submit=True):
            c1, c2 = st.columns([4, 1])
            topic = c1.text_input("What do we know about...?", placeholder="momentum crashes",
                                  label_visibility="collapsed")
            go = c2.form_submit_button("Build")
            st.caption(f"Building calls Claude: about ${ESTIMATE_USD:.2f} and a few minutes. Nothing else on this page costs anything.")
        if go and topic.strip():
            slug = briefing_store.slugify(topic)
            if (index.get(slug) or {}).get("built_at"):
                st.session_state["briefing_pick"] = slug
                st.info("That briefing already exists; it is shown below. Use Rebuild to write it again.")
            elif briefing_build.start_build(topic.strip()):
                st.session_state["briefing_note"] = f"Started building \"{topic.strip()}\". Press Refresh in a minute or two."
            else:
                st.info("A build of that topic is already running.")
    else:
        st.info("Briefings are built on the Mini's copy of this app. This machine shows the briefings copied by the last pull.")

    if st.session_state.get("briefing_note"):
        st.success(st.session_state.pop("briefing_note"))
    index = briefing_store.load_index()
    running = [e for e in index.values() if briefing_store.effective_status(e, now) == "building"]
    for e in running:
        st.warning(f"Building \"{e.get('topic', e['slug'])}\": {e.get('step', 'starting')}.")
    if running:
        st.button("Refresh")
    for e in index.values():
        if briefing_store.effective_status(e, now) == "failed":
            reason = e.get("error") or "the build stopped without finishing"
            with st.expander(md_safe(f"The last build of \"{e.get('topic', e['slug'])}\" failed: {reason}")):
                for r in e.get("removed") or []:
                    st.markdown(f"- {md_safe(r['text'])} *({md_safe(r['reason'])})*")
                if can_build and st.button("Try again", key=f"retry_{e['slug']}"):
                    if briefing_build.start_build(e.get("topic", e["slug"]), refresh=True):
                        st.session_state["briefing_note"] = "Started again. Press Refresh in a minute or two."
                    st.rerun()

    built = sorted((e for e in index.values() if e.get("built_at")), key=lambda e: e["built_at"], reverse=True)
    if not built:
        st.info("No briefings yet." + (" Type a topic above and press Build." if can_build else ""))
    else:
        emb = load_embeddings()
        ft = cached_fulltext(FULLTEXT_PATH.stat().st_mtime) if FULLTEXT_PATH.exists() else None
        cached = load_cached_index() or {"categories": {}}
        lib_papers = {p["key"]: p for c in cached["categories"].values() for p in c["papers"]}
        slugs = [e["slug"] for e in built]
        pick = st.session_state.get("briefing_pick")
        slug = st.selectbox("Briefing", slugs, index=slugs.index(pick) if pick in slugs else 0,
                            format_func=lambda s: f"{index[s]['topic']} ({index[s]['built_at'][:10]})")
        b = briefing_store.load_briefing(slug)
        if b is None:
            st.error("This briefing is listed but its file is missing.")
        else:
            quick, papers = b["quick"], b["detail"].get("papers", {})
            st.subheader(md_safe(b["topic"]))
            words = (b.get("provenance") or {}).get("quick_words", 0)
            st.caption(f"{quick['banner']} Written {b['built_at'][:10]}."
                       + (f" Long: {words} words." if words > briefing_build.LONG_WORDS else ""))
            note = briefing_handlers.stale_note(b, emb, ft, lib_papers)
            if note:
                st.warning(note)
            if can_build and st.button(f"Rebuild (about ${ESTIMATE_USD:.2f})", key=f"rebuild_{slug}"):
                if briefing_build.start_build(b["topic"], refresh=True):
                    st.session_state["briefing_note"] = "Rebuild started. Press Refresh in a minute or two."
                st.rerun()
            st.markdown(md_safe(quick.get("headline", "")))
            render_claims("What we know", quick["what_we_know"], papers)
            render_claims("Thin or contested", quick["thin_or_contested"], papers)
            if quick.get("papers_to_name"):
                st.markdown("**Papers to name**")
                st.markdown("\n".join(
                    f"- [{md_safe(papers.get(p['key'], {}).get('cite', p['key']))}]({papers.get(p['key'], {}).get('link', '')}): "
                    f"{md_safe(papers.get(p['key'], {}).get('title', ''))}. {md_safe(p.get('why', ''))}"
                    for p in quick["papers_to_name"]))
            if b["detail"].get("sections"):
                st.markdown("#### Detail")
                for i, section in enumerate(b["detail"]["sections"]):
                    with st.expander(md_safe(section["title"])):
                        st.markdown(briefing_build.claims_markdown(section["claims"], papers, passages=True))
            if b.get("removed"):
                with st.expander(f"Removed after checking ({len(b['removed'])})"):
                    st.caption("Drafted claims that the cited paper did not support. They are not part of the briefing.")
                    for r in b["removed"]:
                        st.markdown(f"- {md_safe(r['text'])} *({md_safe(r['reason'])})*")
            cost = (b.get("usage") or {}).get("cost_usd")
            read_pdf = sum(1 for v in papers.values() if v.get("read_as") == "pdf")
            st.caption(f"{len(papers)} papers used, {read_pdf} read inside the PDF."
                       + (f" This briefing cost ${cost:.2f} to build." if cost is not None else ""))


elif mode == "Search & Ask":
    cached, emb = load_cached_index(), load_embeddings()
    col1, col2 = st.columns([3, 1])
    with col1:
        query = st.text_input("Search your library", placeholder="a question, a topic, a title or an author")
    with col2:
        limit = st.number_input("Results", min_value=5, max_value=100, value=20)

    topics_pick, years_pick, pdf_pick, fulltext_pick = [], None, None, None
    if cached and emb:
        all_years = sorted({int(p["year"]) for c in cached["categories"].values() for p in c["papers"]
                            if str(p.get("year") or "").isdigit()})
        f1, f2 = st.columns([3, 2])
        topics_pick = f1.multiselect("Topics", sorted(cached["categories"]), placeholder="All topics")
        if len(all_years) > 1:
            lo, hi = f2.slider("Years", all_years[0], all_years[-1], (all_years[0], all_years[-1]))
            if (lo, hi) != (all_years[0], all_years[-1]):
                years_pick = (lo, hi)
        pdf_keys = load_pdf_keys()
        c1, c2 = st.columns(2)
        if pdf_keys is not None and c1.checkbox("Only papers with a PDF"):
            pdf_pick = pdf_keys
        if FULLTEXT_PATH.exists() and c2.checkbox("Search inside the PDFs", value=True,
                                                  help="Also matches passages in the papers' full text"):
            fulltext_pick = cached_fulltext(FULLTEXT_PATH.stat().st_mtime)

    if query:
        hits = None
        with st.spinner("Searching..."):
            if cached and emb:
                found = library_search(query, cached, emb, limit=int(limit), topics=topics_pick, years=years_pick,
                                       with_pdf=pdf_pick, fulltext=fulltext_pick)
                hits = found["results"]
                papers = [{"publication": "", "url": "", "tags": [], **h["paper"]} for h in hits]
                if found["semantic"]:
                    st.caption("Ranked by meaning; papers with your words in the title or authors come first.")
                else:
                    st.caption("The meaning-based search could not be reached, so this is a plain word match.")
            else:  # no index yet: Zotero's own keyword search
                keywords = extract_keywords(query) if len(query.split()) > 3 else query
                if keywords != query:
                    st.caption(f"Searching for: *{keywords}*")
                papers = search_papers(keywords, limit=int(limit))

        if not papers:
            st.warning("No papers found.")
        else:
            st.success(f"{len(papers)} papers found")

            st.divider()
            col_q, col_ft = st.columns([3, 1])
            with col_q:
                question = st.text_input("Ask a question about these results",
                                         placeholder="e.g. What methodologies are used?")
            with col_ft:
                use_fulltext = st.checkbox("Use full text", value=False,
                                           help="Fetches full paper text instead of abstracts (slower)")

            if question:
                if use_fulltext:
                    max_ft = st.slider("Max papers to read in full", 1, 10, 5)
                    with st.spinner(f"Fetching full text for up to {max_ft} papers..."):
                        papers_with_text = get_fulltext_batch(papers, max_papers=max_ft, char_limit=3000)
                    available = sum(1 for p in papers_with_text if p.get("fulltext", {}).get("content"))
                    tried = sum(1 for p in papers_with_text if "fulltext" in p)
                    st.caption(f"Full text found for {available} of the {max_ft} requested "
                               f"({tried} papers checked)")
                else:
                    papers_with_text = papers

                with st.spinner("Thinking..."):
                    answer = ask_claude(question, papers_with_text, use_fulltext=use_fulltext)
                st.info(answer)

            st.divider()
            terms = query_terms(query)
            for n, p in enumerate(papers):
                if hits:
                    h = hits[n]
                    bits = [h["topic"]]
                    if h["semantic"] is not None:
                        bits.insert(0, f"relevance {h['semantic']:.2f}")
                    where = [m for m in h["matched"] if m != "full text"]
                    if where:
                        bits.append("your words in the " + ", ".join(where))
                    if h.get("passage"):
                        bits.append("best match is inside the PDF")
                    st.caption(" · ".join(bits))
                    if h.get("passage"):
                        st.markdown("> " + highlight(h["passage"], terms))
                    elif h["sentence"]:
                        st.markdown("> " + highlight(h["sentence"], terms))
                paper_expander(p)

# ── Browse Collections ────────────────────────────────────────────────────────
elif mode == "Browse Collections":
    with st.spinner("Loading collections..."):
        collections = list_collections()

    if not collections:
        st.warning("No collections found.")
    else:
        names = [f"{c['name']} ({c['num_items']})" for c in collections]
        choice = st.selectbox("Collection", names)
        selected = collections[names.index(choice)]

        with st.spinner("Loading papers..."):
            papers = get_collection_papers(selected["name"], limit=100)

        st.success(f"{len(papers)} papers in '{selected['name']}'")
        for p in papers:
            paper_expander(p)

# ── Browse Tags ───────────────────────────────────────────────────────────────
elif mode == "Browse Tags":
    with st.spinner("Loading tags..."):
        tags = get_tags()

    if not tags:
        st.warning("No tags found.")
    else:
        tag = st.selectbox("Tag", tags)
        if tag:
            with st.spinner("Loading papers..."):
                papers = get_papers_by_tag(tag, limit=100)
            st.success(f"{len(papers)} papers tagged '{tag}'")
            for p in papers:
                paper_expander(p)

# ── Recent Papers ─────────────────────────────────────────────────────────────
elif mode == "Recent Papers":
    limit = st.slider("How many?", 5, 50, 20)
    with st.spinner("Loading..."):
        papers = get_recent_papers(limit=limit)

    st.success(f"Showing {len(papers)} most recently added papers")
    for p in papers:
        paper_expander(p)

# ── Library Index ─────────────────────────────────────────────────────────────
elif mode == "Library Index":
    cached = load_cached_index()

    col1, col2 = st.columns([3, 1])
    with col1:
        if cached:
            generated = cached["generated_at"][:19].replace("T", " ")
            st.caption(f"Index generated: {generated} · "
                       f"{cached['unique_papers']} unique papers · "
                       f"{cached['duplicates_removed']} duplicates removed · "
                       f"{len(cached['categories'])} categories")
    with col2:
        regenerate = st.button("Generate / Regenerate Index", type="primary")

    if regenerate or not cached:
        if not cached:
            st.info("No index yet. Generating now — this takes 1–2 minutes...")

        log = st.empty()
        messages = []

        def on_progress(msg):
            messages.append(msg)
            log.text("\n".join(messages[-6:]))

        with st.spinner("Building index..."):
            cached = build_index(progress_callback=on_progress)
        log.empty()
        st.success("Index built and cached.")
        st.rerun()

    if cached:
        subcategories = load_subcategories(cached)
        categories = cached["categories"]

        # ── Level 1: Category dropdown ─────────────────────────────────────
        sorted_cat_names = sorted(categories.keys(),
                                  key=lambda c: len(categories[c]["papers"]), reverse=True)
        cat_options = [f"{c}  ({len(categories[c]['papers'])} papers)" for c in sorted_cat_names]

        selected_cat_label = st.selectbox("Category", cat_options, index=0)
        selected_cat = sorted_cat_names[cat_options.index(selected_cat_label)]

        cat_data = categories[selected_cat]
        cat_papers = cat_data["papers"]
        paper_by_key = {p["key"]: p for p in cat_papers}

        st.markdown(f"*{cat_data['summary']}*")

        # ── Level 2: Subcategory dropdown (if available) ───────────────────
        cat_subs = subcategories.get(selected_cat)
        if cat_subs:
            sub_names_sorted = sorted(cat_subs.keys(), key=lambda s: -len(cat_subs[s]))
            sub_options = ["All subcategories"] + [
                f"{s}  ({len(cat_subs[s])})" for s in sub_names_sorted
            ]
            selected_sub_label = st.selectbox("Subcategory", sub_options, index=0)

            if selected_sub_label == "All subcategories":
                active_papers = cat_papers
                active_subs = cat_subs
            else:
                selected_sub = sub_names_sorted[sub_options.index(selected_sub_label) - 1]
                active_papers = [paper_by_key[k] for k in cat_subs[selected_sub] if k in paper_by_key]
                active_subs = None
        else:
            active_papers = cat_papers
            active_subs = None

        # ── Search within selection ────────────────────────────────────────
        filter_text = st.text_input("Filter papers", placeholder="title, author, keyword...")
        if filter_text:
            q = filter_text.lower()
            active_papers = [p for p in active_papers
                             if q in p["title"].lower()
                             or any(q in a.lower() for a in p.get("authors", []))
                             or q in (p.get("abstract") or "").lower()]

        st.caption(f"{len(active_papers)} papers")
        st.divider()

        # ── Render papers, grouped by subcategory if showing all ───────────
        if active_subs and filter_text == "":
            visible_keys = {p["key"] for p in active_papers}
            for sub_name in sorted(active_subs.keys(), key=lambda s: -len(active_subs[s])):
                sub_papers = [paper_by_key[k] for k in active_subs[sub_name] if k in visible_keys]
                if not sub_papers:
                    continue
                st.markdown(f"#### {sub_name} &nbsp; <small>({len(sub_papers)})</small>",
                            unsafe_allow_html=True)
                _render_paper_list(sub_papers)
                st.divider()
        else:
            _render_paper_list(active_papers)
