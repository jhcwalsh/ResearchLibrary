"""Tests for the record of which papers have a PDF in Zotero (the search page's "has a PDF" filter)."""
from research_library import pdfs


def _att(parent, content_type="application/pdf"):
    data = {"itemType": "attachment", "contentType": content_type}
    if parent:
        data["parentItem"] = parent
    return {"data": data}


def test_only_pdf_attachments_that_belong_to_a_paper_count():
    items = [_att("A"), _att("A"), _att("B", "text/html"), _att(None), _att("C")]
    assert pdfs.pdf_parent_keys(items) == ["A", "C"]


def test_refresh_writes_the_keys_and_load_reads_them_back(tmp_path):
    path = tmp_path / "pdf_keys.json"
    assert pdfs.refresh_pdf_keys(fetch=lambda: [_att("B"), _att("A")], path=path) == 2
    assert pdfs.load_pdf_keys(path) == {"A", "B"}


def test_load_says_none_when_the_record_was_never_built(tmp_path):
    assert pdfs.load_pdf_keys(tmp_path / "missing.json") is None
