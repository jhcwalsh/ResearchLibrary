"""Choosing the papers a briefing is written from, and the text each one supplies.

`rank` is plain similarity with no keyword boosts, so the same function decides which papers
a build reads and, later, whether the briefing has gone stale.
"""
import numpy as np

from ..search import PASSAGE_DISCOUNT

TOP_PAPERS = 15
PASSAGES_PER_PAPER = 4


def _passage_sims(qvec, fulltext) -> np.ndarray | None:
    if not fulltext or not len(fulltext["keys"]):
        return None
    return np.asarray(fulltext["vectors"], dtype=np.float32) @ np.asarray(qvec, dtype=np.float32)


def rank(qvec, emb: dict, fulltext: dict | None) -> list[tuple[str, float]]:
    """Every paper with its score, best first: the higher of its abstract's similarity to the
    question and its best PDF passage's similarity less the passage discount."""
    qvec = np.asarray(qvec, dtype=np.float32)
    scores = dict(zip(emb["keys"], (np.asarray(emb["vectors"], dtype=np.float32) @ qvec).tolist()))
    sims = _passage_sims(qvec, fulltext)
    if sims is not None:
        for key, sim in zip(fulltext["keys"], sims.tolist()):
            if key in scores and sim - PASSAGE_DISCOUNT > scores[key]:
                scores[key] = sim - PASSAGE_DISCOUNT
    return sorted(scores.items(), key=lambda kv: -kv[1])


def source_texts(keys: list[str], papers: dict, qvec, fulltext: dict | None,
                 per_paper: int = PASSAGES_PER_PAPER) -> tuple[dict[str, str], list[str]]:
    """Each paper's text for the build, and which papers were read inside the PDF.

    The text is the title and abstract, then the paper's `per_paper` passages closest to the
    question, in the order they appear in the paper.
    """
    sims = _passage_sims(qvec, fulltext)
    by_paper: dict[str, list[int]] = {}
    if sims is not None:
        for i, key in enumerate(fulltext["keys"]):
            by_paper.setdefault(key, []).append(i)
    sources, pdf_keys = {}, []
    for key in keys:
        p = papers[key]
        parts = [(p.get("title") or "").strip(), (p.get("abstract") or "").strip()]
        rows = by_paper.get(key) or []
        if rows:
            best = sorted(sorted(rows, key=lambda i: -sims[i])[:per_paper])
            parts += [fulltext["texts"][i] for i in best]
            pdf_keys.append(key)
        sources[key] = "\n\n".join(part for part in parts if part)
    return sources, pdf_keys


def stale_keys(briefing: dict, emb: dict, fulltext: dict | None) -> list[str]:
    """Papers the briefing never saw that now score above the weakest paper it used."""
    prov = briefing.get("provenance") or {}
    used = [prov.get("scores", {}).get(k) for k in prov.get("relevant_keys") or []]
    used = [s for s in used if s is not None]
    if not used or not briefing.get("question_vector"):
        return []
    if len(briefing["question_vector"]) != np.asarray(emb["vectors"]).shape[1]:
        return []  # written with a different embedding model: cannot be compared
    floor, seen = min(used), set(prov.get("library_keys") or [])
    ranked = rank(briefing["question_vector"], emb, fulltext)
    return [k for k, s in ranked[:TOP_PAPERS] if k not in seen and s > floor]
