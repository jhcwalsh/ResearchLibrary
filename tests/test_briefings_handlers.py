"""Tests for the two read-only briefing tools Claude Desktop sees. They never build."""
import numpy as np

from research_library.briefings import handlers, store

BRIEFING = {"slug": "momentum-crashes", "topic": "Momentum crashes", "aliases": [], "question_vector": [1.0, 0.0],
            "built_at": "2026-12-07T09:00:00", "status": "fresh",
            "quick": {"banner": "Built from 4 library papers (2 read inside the PDF).", "headline": "Momentum pays and crashes.",
                      "what_we_know": [{"text": "Crashes are rare but severe.", "keys": ["A"], "support": [{"key": "A", "passage": "the exact words"}]}],
                      "thin_or_contested": [], "papers_to_name": [{"key": "A", "why": "the evidence"}]},
            "detail": {"sections": [{"title": "Evidence", "claims": [{"text": "Crashes are rare but severe.", "keys": ["A"],
                                                                     "support": [{"key": "A", "passage": "the exact words"}]}]}],
                       "papers": {"A": {"cite": "Daniel & Moskowitz 2016", "title": "Momentum Crashes", "year": "2016", "link": "u", "read_as": "pdf"}}},
            "removed": [], "sources": {"A": "the exact words"},
            "provenance": {"library_keys": ["A"], "relevant_keys": ["A"], "pdf_keys": ["A"], "scores": {"A": 0.5}}}
EMB = {"keys": ["A", "NEW"], "vectors": np.array([[0.5, 0.866], [0.9, 0.436]], dtype=np.float32)}
PAPERS = {"NEW": {"key": "NEW", "title": "A Newer Paper", "authors": ["Barroso, Pedro"], "year": "2025"}}


def _setup(monkeypatch, tmp_path, emb=None):
    monkeypatch.setattr(store, "BRIEFINGS_DIR", tmp_path)
    monkeypatch.setattr(handlers, "_library", lambda: (emb, None, PAPERS))
    monkeypatch.setattr(handlers, "_embed_query", lambda q: np.array([0.0, 1.0]))


def test_names_that_are_not_ours_are_left_alone():
    assert handlers.handle("search_papers", {}) is None


def test_get_briefing_returns_the_quick_layer_by_default(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path)
    store.save_briefing(BRIEFING)
    text = handlers.handle("get_briefing", {"topic": "momentum crashes"})
    assert "Momentum pays and crashes." in text and "[Daniel & Moskowitz 2016]" in text
    assert "## Evidence" not in text and "question_vector" not in text and "0.0" not in text


def test_get_briefing_full_adds_sections_and_passages(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path)
    store.save_briefing(BRIEFING)
    text = handlers.handle("get_briefing", {"topic": "momentum crashes", "depth": "full"})
    assert "## Evidence" in text and '"the exact words"' in text


def test_get_briefing_says_when_newer_papers_have_arrived(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, emb=EMB)
    store.save_briefing(BRIEFING)
    text = handlers.handle("get_briefing", {"topic": "momentum crashes"})
    assert "1 paper has arrived" in text and "A Newer Paper" in text and "Rebuild" in text


def test_a_miss_names_the_nearest_and_never_builds(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path)
    store.save_briefing(BRIEFING)
    text = handlers.handle("get_briefing", {"topic": "retirement glidepaths"})
    assert "No briefing" in text and "Momentum crashes" in text and "web app" in text


def test_a_miss_with_no_briefings_at_all(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path)
    assert "No briefing" in handlers.handle("get_briefing", {"topic": "anything"})


def test_list_briefings(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path)
    assert "No briefings yet" in handlers.handle("list_briefings", {})
    store.save_briefing(BRIEFING)
    text = handlers.handle("list_briefings", {})
    assert "Momentum crashes" in text and "2026-12-07" in text and "1 papers" in text and "momentum-crashes" in text


def test_the_tools_are_declared_for_claude_desktop():
    from research_library import tools
    names = {t.name for t in tools.TOOLS}
    assert handlers.TOOL_NAMES <= names


def test_a_corrupt_briefing_file_is_reported_not_raised(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path)
    store.save_briefing(BRIEFING)
    (tmp_path / "momentum-crashes.json").write_text("{not json", encoding="utf-8")
    text = handlers.handle("get_briefing", {"topic": "momentum crashes"})
    assert "could not be read" in text
