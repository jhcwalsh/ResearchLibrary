"""Tests for gathering: ranking papers, choosing each paper's text, and spotting a stale briefing."""
import numpy as np

from research_library.briefings import gather
from research_library.search import PASSAGE_DISCOUNT


def _unit(*v):
    v = np.array(v, dtype=np.float32)
    return v / np.linalg.norm(v)


Q = _unit(1, 0, 0)
EMB = {"keys": ["A", "B", "C"], "vectors": np.vstack([_unit(0.9, 0.1, 0), _unit(0.5, 0.5, 0), _unit(0.1, 0.9, 0)])}
PAPERS = {k: {"key": k, "title": f"Title {k}", "abstract": f"Abstract of {k}."} for k in "ABC"}


def _store(rows):
    """rows: (paper key, text, vector)"""
    return {"keys": [r[0] for r in rows], "texts": [r[1] for r in rows], "vectors": np.vstack([r[2] for r in rows])}


def test_rank_orders_by_abstract_similarity_without_a_store():
    ranked = gather.rank(Q, EMB, None)
    assert [k for k, _ in ranked] == ["A", "B", "C"]
    assert abs(ranked[0][1] - float(EMB["vectors"][0] @ Q)) < 1e-6


def test_a_strong_passage_lifts_a_paper_less_the_discount():
    ft = _store([("C", "the passage", _unit(1, 0, 0))])
    ranked = dict(gather.rank(Q, EMB, ft))
    assert abs(ranked["C"] - (1.0 - PASSAGE_DISCOUNT)) < 1e-6
    assert [k for k, _ in gather.rank(Q, EMB, ft)] == ["A", "C", "B"]  # C overtakes B, not A (0.994)


def test_a_weak_passage_does_not_lower_a_paper():
    ft = _store([("A", "weak", _unit(0, 0, 1))])
    assert abs(dict(gather.rank(Q, EMB, ft))["A"] - float(EMB["vectors"][0] @ Q)) < 1e-6


def test_passages_of_papers_no_longer_in_the_library_are_ignored():
    ft = _store([("GONE", "old", _unit(1, 0, 0))])
    assert [k for k, _ in gather.rank(Q, EMB, ft)] == ["A", "B", "C"]


def test_source_text_is_the_abstract_plus_the_best_passages_in_document_order():
    rows = [("A", f"passage {i}", _unit(s, 1 - s, 0.01)) for i, s in enumerate([0.1, 0.9, 0.2, 0.8, 0.7, 0.95])]
    rows.append(("B", "b only", _unit(1, 0, 0)))
    sources, pdf_keys = gather.source_texts(["A", "C"], PAPERS, Q, _store(rows))
    assert sources["A"] == "Title A\n\nAbstract of A.\n\npassage 1\n\npassage 3\n\npassage 4\n\npassage 5"
    assert sources["C"] == "Title C\n\nAbstract of C." and pdf_keys == ["A"]


def test_source_text_without_a_store_is_abstracts_only():
    sources, pdf_keys = gather.source_texts(["B"], PAPERS, Q, None)
    assert sources == {"B": "Title B\n\nAbstract of B."} and pdf_keys == []


def _briefing(scores):
    return {"provenance": {"library_keys": ["A", "B"], "relevant_keys": ["A", "B"], "scores": scores}}


def test_stale_when_a_new_paper_outranks_the_weakest_one_used():
    emb = {"keys": ["A", "B", "C", "D"],
           "vectors": np.vstack([EMB["vectors"], _unit(0.8, 0.2, 0)])}
    b = _briefing({"A": 0.99, "B": 0.70})
    assert gather.stale_keys({**b, "question_vector": Q.tolist()}, emb, None) == ["D"]


def test_not_stale_when_new_papers_score_below_everything_used():
    b = _briefing({"A": 0.99, "B": 0.70})
    assert gather.stale_keys({**b, "question_vector": Q.tolist()}, EMB, None) == []


def test_a_briefing_written_with_other_embeddings_is_not_called_stale_and_does_not_crash():
    b = _briefing({"A": 0.99, "B": 0.70})
    assert gather.stale_keys({**b, "question_vector": [1.0, 0.0]}, EMB, None) == []
