"""Tests for the app's library search: meaning first, exact words as a boost, filters, and the fallback."""
import numpy as np

from research_library import search


def _paper(key, title, authors, year, abstract):
    return {"key": key, "title": title, "authors": authors, "year": year, "abstract": abstract, "doi": ""}


INDEX = {"categories": {
    "Costs": {"papers": [
        _paper("A", "Trading frictions in portfolio turnover", ["Garleanu, Nicolae", "Pedersen, Lasse"], "2013",
               "We study dynamic trading. Transaction costs slow the move to the target portfolio. Results are robust."),
        _paper("B", "Rebalancing costs for pension funds", ["Smith, Ann"], "2021",
               "Pension funds rebalance quarterly. Rebalancing costs are small relative to drift.")]},
    "Regimes": {"papers": [
        _paper("C", "Hidden Markov models of market regimes", ["Ang, Andrew"], "2002", "Regimes switch. Volatility clusters."),
        _paper("D", "No year paper", ["Doe, Jane"], "", "")]}}}
EMB = {"keys": ["A", "B", "C", "D"], "paper_cats": ["Costs", "Costs", "Regimes", "Regimes"],
       "vectors": np.array([[1, 0, 0], [0.6, 0.8, 0], [0, 0, 1], [0, 1, 0]], dtype=np.float32)}


def _toward(*vec):
    return lambda query: np.array(vec, dtype=np.float32)


def test_a_paper_that_shares_no_words_with_the_query_is_found_by_meaning():
    out = search.library_search("expense of altering positions", INDEX, EMB, embed_query=_toward(1, 0, 0))
    assert out["semantic"] is True
    assert [r["paper"]["key"] for r in out["results"]][:2] == ["A", "B"]
    top = out["results"][0]
    assert top["topic"] == "Costs" and top["semantic"] == 1.0 and top["matched"] == []


def test_an_author_name_puts_that_authors_paper_first_even_when_meaning_points_elsewhere():
    out = search.library_search("Ang", INDEX, EMB, embed_query=_toward(1, 0, 0))
    assert out["results"][0]["paper"]["key"] == "C" and out["results"][0]["matched"] == ["author"]


def test_words_in_the_title_lift_a_paper_and_are_reported():
    out = search.library_search("rebalancing costs", INDEX, EMB, embed_query=_toward(1, 0, 0))
    first = out["results"][0]
    assert first["paper"]["key"] == "B" and first["matched"] == ["title", "abstract"]
    assert first["sentence"] == "Rebalancing costs are small relative to drift."


def test_topic_and_year_filters_narrow_the_results():
    by_topic = search.library_search("anything", INDEX, EMB, embed_query=_toward(1, 0, 0), topics=["Regimes"])
    assert {r["paper"]["key"] for r in by_topic["results"]} == {"C", "D"}
    by_year = search.library_search("anything", INDEX, EMB, embed_query=_toward(1, 0, 0), years=(2010, 2022))
    assert [r["paper"]["key"] for r in by_year["results"]] == ["A", "B"], "a paper with no year is left out of a year range"


def test_limit_caps_the_list():
    assert len(search.library_search("x", INDEX, EMB, embed_query=_toward(1, 0, 0), limit=2)["results"]) == 2


def test_when_the_embedding_service_fails_search_falls_back_to_words_only():
    def down(query):
        raise OSError("voyage is down")

    out = search.library_search("pension rebalancing", INDEX, EMB, embed_query=down)
    assert out["semantic"] is False
    assert [r["paper"]["key"] for r in out["results"]] == ["B"], "only papers containing the words"
    assert out["results"][0]["semantic"] is None


def test_best_sentence_prefers_the_one_with_the_query_words_and_falls_back_to_the_first():
    abstract = "We study dynamic trading. Transaction costs slow the move to the target portfolio. Results are robust."
    assert search.best_sentence(abstract, ["transaction", "cost"]) == "Transaction costs slow the move to the target portfolio."
    assert search.best_sentence(abstract, ["regime"]) == "We study dynamic trading."
    assert search.best_sentence("", ["x"]) == ""


def test_small_words_are_not_search_terms():
    assert search.query_terms("What are the costs of rebalancing?") == ["cost", "rebalancing"]


def test_highlight_bolds_the_query_words_in_a_sentence_and_nothing_else():
    assert search.highlight("Rebalancing costs are small, as cost data show.", ["rebalancing", "cost"]) == \
        "**Rebalancing** **costs** are small, as **cost** data show."
    assert search.highlight("Nothing here.", ["regime"]) == "Nothing here."


def test_the_pdf_filter_keeps_only_papers_with_a_pdf():
    out = search.library_search("portfolio", INDEX, EMB, embed_query=_toward(1, 0, 0), with_pdf={"B", "C"})
    assert {r["paper"]["key"] for r in out["results"]} == {"B", "C"}


FULLTEXT = {"keys": ["C", "C", "D"],
            "texts": ["Intro to regimes. Nothing here.", "Later we measure the expense of altering positions in detail. More.",
                      "A paper without an abstract discusses turnover."],
            "vectors": np.array([[0, 0, 1], [1, 0, 0], [0, 1, 0]], dtype=np.float32)}


def test_a_passage_inside_the_pdf_lifts_a_paper_whose_abstract_does_not_match():
    plain = search.library_search("expense of altering positions", INDEX, EMB, embed_query=_toward(1, 0, 0))
    deep = search.library_search("expense of altering positions", INDEX, EMB, embed_query=_toward(1, 0, 0),
                                 fulltext=FULLTEXT)
    rank = lambda out: [r["paper"]["key"] for r in out["results"]].index("C")
    assert rank(deep) < rank(plain)
    hit = next(r for r in deep["results"] if r["paper"]["key"] == "C")
    assert hit["passage"] == "Later we measure the expense of altering positions in detail."
    assert "full text" in hit["matched"] and abs(hit["semantic"] - (1.0 - search.PASSAGE_DISCOUNT)) < 1e-6


def test_no_passage_is_shown_when_the_abstract_is_the_better_match():
    out = search.library_search("expense of altering positions", INDEX, EMB, embed_query=_toward(1, 0, 0),
                                fulltext=FULLTEXT)
    hit = next(r for r in out["results"] if r["paper"]["key"] == "A")
    assert hit["passage"] == ""


def test_a_passage_must_clearly_beat_the_abstract_to_replace_it():
    # Papers with no PDF text would otherwise sink below any paper with a near-equal passage.
    store = {"keys": ["B"], "texts": ["A passage about quarterly drift."],
             "vectors": np.array([[0.58, 0.8146, 0]], dtype=np.float32)}  # 0.81 against B's abstract at 0.80
    out = search.library_search("quarterly drift", INDEX, EMB, embed_query=_toward(0, 1, 0), fulltext=store)
    hit = next(r for r in out["results"] if r["paper"]["key"] == "B")
    assert hit["passage"] == "" and abs(hit["semantic"] - 0.8) < 1e-6
