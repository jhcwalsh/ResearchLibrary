"""The refresh keeps the cached topic list and only sorts new papers into it."""
import json
from types import SimpleNamespace

from src.research_library import analysis


def _paper(key, title="T"):
    return {"key": key, "title": title, "authors": ["A"], "year": "2024",
            "abstract": "abs", "doi": None}


def _cached():
    return {"categories": {
        "Alpha": {"summary": "alpha summary", "subcategories": {"S": ["A1", "A2"]},
                  "papers": [_paper("A1"), _paper("A2")]},
        "Beta": {"summary": "beta summary", "subcategories": {},
                 "papers": [_paper("B1"), _paper("B2")]},
        "Gamma": {"summary": "gamma summary", "subcategories": {},
                  "papers": [_paper("G1")]},
    }}


def test_carry_over_keeps_topics_and_finds_new_papers():
    papers = [_paper(k) for k in ("A1", "A2", "B1", "N1")]  # B2 and G1 left the library
    categories, new = analysis.carry_over_topics(_cached(), papers)
    assert categories == {"Alpha": ["A1", "A2"], "Beta": ["B1"], "Gamma": []}
    assert [p["key"] for p in new] == ["N1"]


def test_carry_over_without_cache_treats_every_paper_as_new():
    categories, new = analysis.carry_over_topics(None, [_paper("X")])
    assert categories == {}
    assert [p["key"] for p in new] == ["X"]


class _FakeStream:
    def __init__(self, text):
        self._msg = SimpleNamespace(stop_reason="end_turn",
                                    content=[SimpleNamespace(type="text", text=text)])

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self._msg


def _fake_client(answer: dict, calls: list):
    def stream(**kwargs):
        calls.append(kwargs)
        return _FakeStream(json.dumps(answer))
    return SimpleNamespace(messages=SimpleNamespace(stream=stream))


def test_assign_keeps_known_names_and_falls_back_on_invented_ones(monkeypatch):
    calls = []
    monkeypatch.setattr(analysis.anthropic, "Anthropic",
                        lambda: _fake_client({"N1": "Beta", "N2": "Made Up"}, calls))
    result = analysis.assign_to_categories([_paper("N1"), _paper("N2"), _paper("N3")], ["Alpha", "Beta"])
    assert result == {"N1": "Beta", "N2": "Alpha", "N3": "Alpha"}
    assert "- Alpha\n- Beta" in calls[0]["messages"][0]["content"]


def test_assign_with_no_papers_makes_no_call(monkeypatch):
    monkeypatch.setattr(analysis.anthropic, "Anthropic", lambda: (_ for _ in ()).throw(AssertionError))
    assert analysis.assign_to_categories([], ["Alpha"]) == {}


def test_build_index_keeps_topics_and_only_resummarises_changed_ones(monkeypatch, tmp_path):
    cache = tmp_path / "index.json"
    cache.write_text(json.dumps(_cached()))
    monkeypatch.setattr(analysis, "CACHE_PATH", cache)

    import src.research_library.zotero_client as zc
    monkeypatch.setattr(zc, "get_all_papers",
                        lambda: [_paper(k, f"title {k}") for k in ("A1", "A2", "B1", "B2", "N1")])
    monkeypatch.setattr(analysis, "categorize_papers",
                        lambda papers: (_ for _ in ()).throw(AssertionError("topics must stay fixed")))
    monkeypatch.setattr(analysis, "assign_to_categories", lambda papers, names: {"N1": "Beta"})
    summarised = []
    monkeypatch.setattr(analysis, "summarize_category",
                        lambda name, papers: summarised.append(name) or f"new {name}")

    index = analysis.build_index()

    cats = index["categories"]
    assert set(cats) == {"Alpha", "Beta"}  # Gamma emptied and was dropped
    assert summarised == ["Beta"]
    assert cats["Alpha"]["summary"] == "alpha summary"
    assert cats["Alpha"]["subcategories"] == {"S": ["A1", "A2"]}
    assert cats["Alpha"]["papers"][0]["title"].startswith("title")  # metadata refreshed from Zotero
    assert {p["key"] for p in cats["Beta"]["papers"]} == {"B1", "B2", "N1"}


def test_build_index_retopic_ignores_the_cache(monkeypatch, tmp_path):
    cache = tmp_path / "index.json"
    cache.write_text(json.dumps(_cached()))
    monkeypatch.setattr(analysis, "CACHE_PATH", cache)

    import src.research_library.zotero_client as zc
    monkeypatch.setattr(zc, "get_all_papers", lambda: [_paper("A1"), _paper("N1")])
    monkeypatch.setattr(analysis, "categorize_papers", lambda papers: {"Fresh": ["A1", "N1"]})
    monkeypatch.setattr(analysis, "summarize_category", lambda name, papers: "s")

    index = analysis.build_index(retopic=True)
    assert set(index["categories"]) == {"Fresh"}


def test_the_index_is_written_whole_or_not_at_all(tmp_path, monkeypatch):
    """A page load or a keep during a rebuild must never read half an index."""
    import json
    import os
    from research_library import analysis

    target = tmp_path / "library_index.json"
    target.write_text('{"old": true}', encoding="utf-8")
    replaced = []
    real = os.replace
    monkeypatch.setattr(analysis.os, "replace", lambda src, dst: (replaced.append((str(src), str(dst))), real(src, dst))[1])
    analysis.write_index_file({"new": True}, target)
    assert json.loads(target.read_text(encoding="utf-8")) == {"new": True}
    assert len(replaced) == 1 and replaced[0][1] == str(target) and replaced[0][0] != str(target)
    assert [p.name for p in tmp_path.iterdir()] == ["library_index.json"]
