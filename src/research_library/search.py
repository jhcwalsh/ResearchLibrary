"""The app's library search: ranked by meaning (abstracts, and passages inside the PDFs when that
store is built), with exact words in the title, authors and abstract as a boost, so a vague question and a surname both find the right papers.

Works from the cached index and embeddings; the only network call is embedding the query.
If that fails the search falls back to the words alone.
"""
import re

import numpy as np

TITLE_WEIGHT = 0.30     # all the query's words in the title
AUTHOR_WEIGHT = 0.35    # all of them among the author names
ABSTRACT_WEIGHT = 0.05
PHRASE_BONUS = 0.15     # the query, word for word, inside the title
# Taken off a passage's similarity before it may replace the abstract's. A paper has dozens of
# passages and so dozens of chances at a high match; without this, papers with no PDF text sink.
# 0.03 scored best on eval/search_questions.json (research-admin evalsearch).
PASSAGE_DISCOUNT = 0.03
PASSAGE_CHARS = 500      # the most of a PDF passage to show under a result
NAMES_ONLY_BONUS = 1.0  # every word is an author's name: the user is asking for that author

_STOP = set("a an and are as at be by can do does for from how in into is it its of on or that the their this to "
            "what when which who why with about paper papers research study studies".split())


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _words(text) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-z0-9]+", str(text or "").lower())]


def query_terms(query: str) -> list[str]:
    """The query's meaningful words, lower-cased, plural 's' dropped, in order, no repeats."""
    out = []
    for raw in re.findall(r"[a-z0-9]+", str(query or "").lower()):
        word = _stem(raw)
        if raw not in _STOP and word not in out:
            out.append(word)
    return out


def best_sentence(abstract, terms: list[str]) -> str:
    """The abstract sentence that uses most of the query's words; the first one when none does."""
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", " ".join(str(abstract or "").split())) if s]
    if not sentences:
        return ""
    wanted = set(terms)
    return max(sentences, key=lambda s: len(wanted & set(_words(s))))  # max keeps the earliest on a tie


def _cover(terms: list[str], text) -> float:
    have = set(_words(text))
    return sum(1 for t in terms if t in have) / len(terms) if terms else 0.0


def library_search(query: str, index: dict, emb: dict, embed_query=None, limit: int = 20,
                   topics: list[str] | None = None, years: tuple[int, int] | None = None,
                   with_pdf: set[str] | None = None, fulltext: dict | None = None) -> dict:
    """Rank the library against `query`.

    Returns {"semantic": bool, "results": [{paper, topic, score, semantic, matched, sentence, passage}]}.
    `semantic` on a result is its similarity to the query (None when the fallback ran);
    `matched` lists where the query's own words were found: title, author, abstract.
    `with_pdf`, when given, is the set of paper keys to keep (the papers that have a PDF).
    `fulltext`, when given, is the store of PDF passages (fulltext.load_fulltext): a paper is
    then scored on its best passage if that beats its abstract, and `passage` is the sentence
    from that passage to show ("" when the abstract was the better match).
    """
    if embed_query is None:
        from .embeddings import _embed_query as embed_query
    papers = {}
    for cat in (index.get("categories") or {}).values():
        for p in cat.get("papers") or []:
            papers.setdefault(p["key"], p)
    terms = query_terms(query)
    try:
        qvec = np.asarray(embed_query(query), dtype=np.float32)
        sims = np.asarray(emb["vectors"]) @ qvec
    except Exception:  # no key, no network, service down: words only
        sims = None

    best_chunk: dict[str, tuple[float, int]] = {}  # paper key -> (similarity, passage number)
    if sims is not None and fulltext and len(fulltext["keys"]):
        chunk_sims = np.asarray(fulltext["vectors"]) @ qvec
        for j in np.argsort(-chunk_sims):
            best_chunk.setdefault(fulltext["keys"][j], (float(chunk_sims[j]), int(j)))

    wanted_topics = set(topics or [])
    phrase = " ".join(terms)
    results = []
    for i, key in enumerate(emb["keys"]):
        p, topic = papers.get(key), emb["paper_cats"][i]
        if p is None or (wanted_topics and topic not in wanted_topics) or (with_pdf is not None and key not in with_pdf):
            continue
        if years:
            year = int(p["year"]) if str(p.get("year") or "").isdigit() else None
            if year is None or not years[0] <= year <= years[1]:
                continue
        title, author, abstract = (_cover(terms, p.get("title")), _cover(terms, " ".join(p.get("authors") or [])),
                                   _cover(terms, p.get("abstract")))
        boost = TITLE_WEIGHT * title + AUTHOR_WEIGHT * author + ABSTRACT_WEIGHT * abstract
        if len(terms) > 1 and phrase in " ".join(_words(p.get("title"))):
            boost += PHRASE_BONUS
        if terms and author == 1.0:
            boost += NAMES_ONLY_BONUS
        if sims is None and boost == 0:
            continue
        semantic = float(sims[i]) if sims is not None else None
        matched = [name for name, hit in (("title", title), ("author", author), ("abstract", abstract)) if hit]
        passage = ""
        if key in best_chunk and best_chunk[key][0] - PASSAGE_DISCOUNT > semantic:
            semantic, j = best_chunk[key][0] - PASSAGE_DISCOUNT, best_chunk[key][1]
            passage = best_sentence(fulltext["texts"][j], terms)[:PASSAGE_CHARS]
            matched.append("full text")
        results.append({"paper": p, "topic": topic, "score": (semantic or 0.0) + boost, "semantic": semantic,
                        "matched": matched, "sentence": best_sentence(p.get("abstract"), terms), "passage": passage})
    results.sort(key=lambda r: -r["score"])
    return {"semantic": sims is not None, "results": results[:max(1, int(limit))]}


def highlight(sentence: str, terms: list[str]) -> str:
    """The sentence as Markdown with the query's words in bold."""
    wanted = set(terms)
    return re.sub(r"[A-Za-z0-9]+", lambda m: f"**{m.group(0)}**" if _stem(m.group(0).lower()) in wanted else m.group(0),
                  str(sentence or ""))
