"""Folding duplicate Zotero records into one paper."""
from src.research_library.analysis import deduplicate


def paper(key, title, abstract="", doi=""):
    return {"key": key, "title": title, "abstract": abstract, "doi": doi}


def keys(papers):
    return [p["key"] for p in papers]


def test_a_hyphen_in_one_copy_of_the_title_is_still_the_same_paper():
    papers = [
        paper("A", "The Self-Driving Portfolio: Agentic Architecture for Institutional Asset Management"),
        paper("B", "The Self Driving Portfolio: Agentic Architecture for Institutional Asset Management"),
    ]
    assert keys(deduplicate(papers)) == ["A"]


def test_words_run_together_in_one_copy_are_still_the_same_paper():
    papers = [paper("A", "Long-Term Investing"), paper("B", "Longterm Investing")]
    assert keys(deduplicate(papers)) == ["A"]


def test_the_copy_with_an_abstract_is_the_one_kept():
    papers = [paper("A", "Risk-Parity Portfolios"), paper("B", "Risk Parity Portfolios", abstract="We study.")]
    assert keys(deduplicate(papers)) == ["B"]


def test_different_titles_stay_separate():
    papers = [paper("A", "Risk Parity Portfolios"), paper("B", "Risk Parity and Leverage")]
    assert keys(deduplicate(papers)) == ["A", "B"]


def test_long_titles_that_differ_only_at_the_end_stay_separate():
    papers = [
        paper("A", "Demystifying Illiquid Assets: Expected Returns for Private Equity"),
        paper("B", "Demystifying Illiquid Assets: Expected Returns for Private Real Estate"),
    ]
    assert keys(deduplicate(papers)) == ["A", "B"]


def test_a_title_cut_short_after_sixty_characters_is_still_the_same_paper():
    full = "A Very Long Working Paper Title About Strategic Asset Allocation For Pension Funds"
    papers = [paper("A", full), paper("B", full + ": Evidence From Fifty Years")]
    assert keys(deduplicate(papers)) == ["A"]
