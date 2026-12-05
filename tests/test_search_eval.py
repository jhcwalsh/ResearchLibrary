"""Tests for the search ranking check: where the expected paper lands, and the summary numbers."""
import numpy as np

from research_library import search_eval


def _paper(key, title, abstract):
    return {"key": key, "title": title, "authors": ["Doe, Jane"], "year": "2020", "abstract": abstract, "doi": ""}


INDEX = {"categories": {
    "Costs": {"papers": [_paper("A", "Trading frictions in portfolio turnover", "Transaction costs slow the move."),
                         _paper("B", "Rebalancing costs for pension funds", "Pension funds rebalance quarterly.")]},
    "Regimes": {"papers": [_paper("C", "Hidden Markov models of market regimes", "Regimes switch.")]}}}
EMB = {"keys": ["A", "B", "C"], "paper_cats": ["Costs", "Costs", "Regimes"],
       "vectors": np.array([[1, 0, 0], [0.6, 0.8, 0], [0, 0, 1]], dtype=np.float32)}
FULLTEXT = {"keys": ["C", "C"], "texts": ["Intro to regimes.", "Later we measure the expense of altering positions."],
            "vectors": np.array([[0, 0, 1], [1, 0, 0]], dtype=np.float32)}


def test_summary_counts_hits_at_each_depth_and_the_mean_reciprocal_rank():
    out = search_eval.summarise([1, 3, 7, None])
    assert out == {"questions": 4, "top1": 1, "top5": 2, "top10": 3, "mrr": round((1 + 1 / 3 + 1 / 7) / 4, 3)}


def test_each_question_is_ranked_with_and_without_the_pdf_text_using_one_embedding():
    calls = []

    def embed(query):
        calls.append(query)
        return np.array([1, 0, 0], dtype=np.float32)

    questions = [{"question": "expense of altering positions", "key": "C", "source": "pdf"},
                 {"question": "expense of altering positions", "key": "A", "source": "abstract"}]
    rows = search_eval.evaluate(questions, INDEX, EMB, FULLTEXT, embed_query=embed)
    assert len(calls) == 2
    c, a = rows
    assert c["rank_pdf"] < c["rank_abstract"], "the passage lifts C"
    assert a["rank_abstract"] == 1 and a["rank_pdf"] in (1, 2)


def test_a_paper_outside_the_results_has_no_rank():
    rows = search_eval.evaluate([{"question": "anything", "key": "ZZ", "source": "pdf"}], INDEX, EMB, FULLTEXT,
                                embed_query=lambda q: np.array([1, 0, 0], dtype=np.float32))
    assert rows[0]["rank_pdf"] is None and rows[0]["rank_abstract"] is None


def test_questions_are_drawn_half_from_abstracts_and_half_from_pdf_passages():
    asked = []

    def ask(text):
        asked.append(text)
        return f"question {len(asked)}?"

    index = {"categories": {"T": {"papers": [
        {"key": k, "title": f"Title {k}", "authors": [], "year": "2020", "abstract": f"Abstract of {k}. " * 30}
        for k in "ABCD"]}}}
    store = {"keys": [k for k in "ABCD" for _ in range(8)],
             "texts": [f"Passage {i} of {k}." for k in "ABCD" for i in range(8)], "vectors": None}
    qs = search_eval.make_questions(index, store, ask, n=4, seed=1)
    assert [q["source"] for q in qs].count("abstract") == 2 and [q["source"] for q in qs].count("pdf") == 2
    assert len({q["key"] for q in qs}) == 4, "one question per paper"
    pdf_texts = [t for t in asked if t.startswith("Passage")]
    assert all(t.split()[1] not in ("0", "7") for t in pdf_texts), "passages come from the body, not the first or last page"
