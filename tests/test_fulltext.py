"""Tests for full-text search: cutting PDF text into passages, building the store a few papers
at a time, and reading it back."""
import numpy as np

from research_library import fulltext


def _embed(texts):
    return np.array([[len(t), 1.0, 0.0] for t in texts], dtype=np.float32)


def _prose(tag, sentences=5):
    """Varied sentences that name `tag`, so the text counts as prose."""
    words = "costs slow every move toward target weights while funds drift between quarterly reviews".split()
    return " ".join(f"Paper {tag} finds {words[i % len(words)]} matters for {words[(i + 5) % len(words)]}."
                    for i in range(sentences))


def _paths(tmp_path):
    return {"path": tmp_path / "fulltext.npz", "text_path": tmp_path / "fulltext_chunks.json"}


def test_text_is_cut_into_passages_on_sentence_ends_and_nothing_is_lost():
    text = "First sentence here.  Second one\nfollows. Third is the last."
    chunks = fulltext.chunk_text(text, size=40)
    assert chunks == ["First sentence here. Second one follows.", "Third is the last."]


def test_a_sentence_longer_than_a_passage_is_split_rather_than_dropped():
    chunks = fulltext.chunk_text("x" * 95, size=40)
    assert [len(c) for c in chunks] == [40, 40, 15]


def test_the_first_pdf_of_each_paper_is_the_one_read():
    def att(key, parent, ctype="application/pdf"):
        return {"data": {"key": key, "parentItem": parent, "contentType": ctype}}
    items = [att("a1", "A"), att("a2", "A"), att("b1", "B", "text/html"), {"data": {"key": "x", "contentType": "application/pdf"}}]
    assert fulltext.pdf_attachments(items) == {"A": "a1"}


def test_build_stores_passages_and_load_reads_them_back(tmp_path):
    texts = {"a1": _prose("alpha", 10), "b1": ""}
    out = fulltext.build_fulltext(["A", "B", "C"], {"A": "a1", "B": "b1"}, fetch_text=texts.get, embed=_embed,
                                  chunk_chars=60, **_paths(tmp_path))
    assert out["added"] == 1 and out["no_text"] == 1 and out["papers"] == 1
    store = fulltext.load_fulltext(**_paths(tmp_path))
    assert set(store["keys"]) == {"A"} and len(store["keys"]) == len(store["texts"]) == store["vectors"].shape[0] == out["chunks"]
    assert store["vectors"].dtype == np.float32
    assert np.allclose(np.linalg.norm(store["vectors"], axis=1), 1.0, atol=1e-2)


def test_a_second_build_only_reads_papers_it_has_not_seen_and_drops_ones_that_left(tmp_path):
    fetched = []

    def fetch(att):
        fetched.append(att)
        return _prose(att)

    fulltext.build_fulltext(["A", "B"], {"A": "a1", "B": "b1"}, fetch_text=fetch, embed=_embed, **_paths(tmp_path))
    fetched.clear()
    out = fulltext.build_fulltext(["B", "C"], {"B": "b1", "C": "c1"}, fetch_text=fetch, embed=_embed, **_paths(tmp_path))
    assert fetched == ["c1"] and out["added"] == 1 and out["removed"] == 1
    assert set(fulltext.load_fulltext(**_paths(tmp_path))["keys"]) == {"B", "C"}


def test_a_replaced_pdf_is_read_again(tmp_path):
    fetch = lambda att: _prose(att, 1)
    fulltext.build_fulltext(["A"], {"A": "a1"}, fetch_text=fetch, embed=_embed, **_paths(tmp_path))
    fulltext.build_fulltext(["A"], {"A": "a2"}, fetch_text=fetch, embed=_embed, **_paths(tmp_path))
    assert fulltext.load_fulltext(**_paths(tmp_path))["texts"] == [_prose("a2", 1)]


def test_limit_stops_early_and_a_failed_paper_does_not_stop_the_rest(tmp_path):
    def fetch(att):
        if att == "a1":
            raise RuntimeError("zotero down")
        return _prose("b")
    out = fulltext.build_fulltext(["A", "B", "C"], {"A": "a1", "B": "b1", "C": "c1"}, fetch_text=fetch, embed=_embed,
                                  limit=2, **_paths(tmp_path))
    assert out["failed"] == 1 and out["added"] == 1


def test_load_says_none_when_nothing_was_built(tmp_path):
    assert fulltext.load_fulltext(**_paths(tmp_path)) is None


def test_the_reference_list_is_cut_off_so_cited_titles_do_not_match_searches():
    body = "We study rebalancing. " * 20
    text = body + "References Ledoit, O. (2004). Honey I shrunk the sample covariance matrix."
    assert fulltext.strip_references(text) == body.strip()


def test_the_word_references_early_in_a_paper_is_not_taken_for_the_list():
    text = "References to prior work are few. " + "We study rebalancing. " * 20
    assert fulltext.strip_references(text) == text.strip()



def test_tables_and_garbled_text_are_not_prose():
    assert fulltext.is_prose("Transaction costs slow the move to the target portfolio, as shown below.")
    assert not fulltext.is_prose("(.026) (.034) (.003) T Yt+1 .046 .046 .879 -.036 .082 82.41 [.097] [.165]")
    assert not fulltext.is_prose("q" * 300)
    assert not fulltext.is_prose("alpha beta " * 40)


def test_build_leaves_out_tables_and_the_reference_list(tmp_path):
    prose = "Transaction costs slow the move to the target portfolio over many periods. "
    table = "0.47 0.47 0.43 0.55 20 (3.76) (0.98) 0.002 0.003 0.001 0.003 [.097] [.165] 1.02 82.41. "
    texts = {"a1": prose * 12 + "References Smith, A. (2001). A cited title about pension funds. " * 3, "b1": table * 12}
    out = fulltext.build_fulltext(["A", "B"], {"A": "a1", "B": "b1"}, fetch_text=texts.get, embed=_embed,
                                  chunk_chars=240, **_paths(tmp_path))
    store = fulltext.load_fulltext(**_paths(tmp_path))
    assert set(store["keys"]) == {"A"} and out["no_text"] == 1
    assert "cited title" not in " ".join(store["texts"])
