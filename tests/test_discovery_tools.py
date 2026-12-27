"""Tests for the discovery cards and the six MCP tools."""
import pytest

from research_library import tools
from research_library.discovery import cards, handlers, store


def _cand(title, topic="Big", abstract="abs", **kw):
    c = {"source": "arxiv", "title": title, "authors": ["Doe, Jane", "Roe, Rick"], "year": "2026", "published": "2026-10-15",
         "abstract": abstract, "doi": "", "url": "https://arxiv.org/abs/1", "pdf_url": "", "arxiv_id": title, "ssrn_id": "",
         "venue": "arXiv q-fin.PM", "extra": {"pages": 52, "downloads": 11},
         "topic": topic, "fit": 0.7123, "nearest": [{"key": "B1", "score": 0.8, "category": "Big"}], "vector": [1, 0],
         "summary": "S", "why_it_fits": "W", "recommendation": "keep", "reason": "R"}
    c.update(kw)
    c["id"] = store.candidate_id(c)
    return c


PAPERS = {"B1": {"key": "B1", "title": "Owned", "authors": ["Smith, A"], "year": "2020"}}


def test_format_candidate_and_inbox():
    c = _cand("New A")
    s = _cand("SSRN one", topic="Small", abstract="", source="ssrn", summary=None)
    card = cards.format_candidate(c, PAPERS)
    assert card.startswith(f"[{c['id']}] New A") and "Doe & Roe 2026 · arXiv q-fin.PM · 2026-10-15 · fit 0.71 · recommend: keep" in card
    assert "Summary: S" in card and "Nearest owned: Smith 2020" in card and "https://arxiv.org/abs/1" in card
    assert "No abstract on the SSRN feed (52 pages, 11 downloads)" in cards.format_candidate(s, PAPERS)
    text = cards.format_inbox([c, s], {"date": "2026-10-16", "stats": {"scored": 212}}, PAPERS)
    assert text.startswith("Inbox: 2 pending papers (2 top picks, 0 worth a look, 0 less likely)") and "212 candidates scored" in text
    assert text.index("## Top picks") < text.index("New A") and "Interest: top · Haiku: keep · arXiv q-fin.PM" in text
    assert "Interest:" not in card, "a card on its own, as in a day's digest, is unchanged"
    assert "No pending papers" in cards.format_inbox([], {"date": "2026-10-16", "stats": {}}, PAPERS)
    assert "No digest has been written yet" in cards.format_inbox([], None, PAPERS)


@pytest.fixture
def disc(tmp_path, monkeypatch):
    root = tmp_path / "disc"
    monkeypatch.setattr(store, "DISCOVERY_DIR", root)
    index = {"generated_at": "x", "unique_papers": 1, "categories": {
        "Big": {"summary": "s", "subcategories": {}, "papers": [PAPERS["B1"]]},
        "Small": {"summary": "s", "subcategories": {}, "papers": []}}}
    monkeypatch.setattr(handlers, "_load_index", lambda: index)
    return root


async def test_get_new_papers_before_any_digest(disc):
    out = await tools.handle_tool("get_new_papers", {})
    assert "No digest has been written yet" in out[0].text


async def test_inbox_keep_and_dismiss_through_handle_tool(disc, monkeypatch):
    c = _cand("New A")
    d = {"date": "2026-10-16", "generated_at": "x", "window": {}, "stats": {"scored": 5}, "candidates": [c], "sent": []}
    store.save_digest(d, disc)
    store.record_pending(d, disc)
    out = (await tools.handle_tool("get_new_papers", {}))[0].text
    assert "Inbox: 1 pending papers" in out and c["id"] in out
    kept = []
    monkeypatch.setattr(handlers.keep, "keep_candidates",
                        lambda ids, attach_pdf=True, **kw: kept.append((ids, attach_pdf)) or [
                            {"id": ids[0], "title": "New A", "status": "kept", "zotero_key": "K", "pdf": "attached", "index": "updated", "message": ""}])
    out = (await tools.handle_tool("keep_new_papers", {"ids": [c["id"]], "attach_pdf": False}))[0].text
    assert kept == [([c["id"]], False)] and "kept" in out and "K" in out
    out = (await tools.handle_tool("dismiss_new_papers", {"ids": ["zzz"]}))[0].text
    assert "unknown" in out


def _three_tiers():
    top = _cand("Top One")                                                   # keep + arXiv q-fin.PM = 3
    mid = _cand("Middle One", topic="Small", venue="SSRN")                    # keep = 2
    low = _cand("Low One", topic="Small", venue="SSRN", recommendation="maybe")   # 0
    return top, mid, low


def test_inbox_leads_with_top_picks_and_counts_the_less_likely():
    top, mid, low = _three_tiers()
    text = cards.format_inbox([low, mid, top], {"date": "2026-10-16", "stats": {"scored": 9}}, PAPERS)
    assert text.startswith("Inbox: 3 pending papers (1 top picks, 1 worth a look, 1 less likely)")
    assert text.index("## Top picks") < text.index("Top One") < text.index("## Small") < text.index("Middle One")
    assert "Low One" not in text and 'Less likely: 1 papers (Small: 1). Ask for tier="low" to list them.' in text
    assert "Interest: middle · Haiku: keep" in text


def test_inbox_can_list_one_tier_or_all_of_them():
    top, mid, low = _three_tiers()
    latest = {"date": "2026-10-16", "stats": {}}
    only_low = cards.format_inbox([low, mid, top], latest, PAPERS, tier="low")
    assert "Low One" in only_low and "Top One" not in only_low and "Middle One" not in only_low and "Ask for tier" not in only_low
    only_top = cards.format_inbox([low, mid, top], latest, PAPERS, tier="top")
    assert "Top One" in only_top and "Middle One" not in only_top and "Less likely" not in only_top
    everything = cards.format_inbox([low, mid, top], latest, PAPERS, tier="all")
    assert everything.index("Top One") < everything.index("Middle One") < everything.index("Low One")
    assert "Nothing pending in that tier." in cards.format_inbox([mid], latest, PAPERS, tier="top")


def test_inbox_uses_the_history_of_decisions():
    decided = ([{"vector": [1, 0], "kept": True, "bulk": False, "decided": "x"}] * 12
               + [{"vector": [0, 1], "kept": False, "bulk": False, "decided": "x"}] * 12)
    mid = _cand("Middle One", venue="SSRN")           # vector [1, 0]: among the kept ones, so 2 + 2
    text = cards.format_inbox([mid], {"date": "2026-10-16", "stats": {}}, PAPERS, decided=decided)
    assert "(1 top picks, 0 worth a look, 0 less likely)" in text and "like 10 of 10 similar papers you kept" in text


async def test_get_new_papers_takes_a_tier_and_ignores_a_bad_one(disc):
    top, mid, low = _three_tiers()
    d = {"date": "2026-10-16", "generated_at": "x", "window": {}, "stats": {"scored": 5}, "candidates": [top, mid, low], "sent": []}
    store.save_digest(d, disc)
    store.record_pending(d, disc)
    default = (await tools.handle_tool("get_new_papers", {}))[0].text
    assert "Low One" not in default and "Less likely: 1 papers" in default
    assert (await tools.handle_tool("get_new_papers", {"tier": "bogus"}))[0].text == default
    assert "Low One" in (await tools.handle_tool("get_new_papers", {"tier": "low"}))[0].text
    assert "Low One" in (await tools.handle_tool("get_new_papers", {"date": "2026-10-16", "tier": "top"}))[0].text   # a digest is shown whole
    schema = next(t for t in tools.TOOLS if t.name == "get_new_papers").inputSchema
    assert schema["properties"]["tier"]["enum"] == ["top", "middle", "low", "all"]


async def test_dismissing_all_from_desktop_is_marked_as_bulk(disc):
    top, mid, low = _three_tiers()
    d = {"date": "2026-10-16", "generated_at": "x", "window": {}, "stats": {}, "candidates": [top, mid, low], "sent": []}
    store.save_digest(d, disc)
    store.record_pending(d, disc)
    await tools.handle_tool("dismiss_new_papers", {"ids": [top["id"]]})
    await tools.handle_tool("dismiss_new_papers", {"all": True})
    ledger = store.load_ledger(disc)
    assert "bulk" not in ledger[top["id"]] and ledger[mid["id"]]["bulk"] is True and ledger[low["id"]]["bulk"] is True


async def test_followed_topics_tools(disc):
    out = (await tools.handle_tool("set_followed_topics", {"unfollow": ["Small", "Nope"]}))[0].text
    assert "Unknown topics: Nope" in out
    out = (await tools.handle_tool("get_followed_topics", {}))[0].text
    assert "Big" in out and "Small" in out and store.load_follow(disc)["unfollowed"] == ["Small"]
    out = (await tools.handle_tool("set_followed_topics", {"follow": ["Small"]}))[0].text
    assert store.load_follow(disc)["unfollowed"] == []


def test_tools_are_registered():
    names = {t.name for t in tools.TOOLS}
    assert {"get_new_papers", "keep_new_papers", "dismiss_new_papers", "consider_paper", "get_followed_topics", "set_followed_topics"} <= names
    assert "WRITE TOOL" in next(t for t in tools.TOOLS if t.name == "keep_new_papers").description


def _raise(exc):
    raise exc


async def test_consider_paper_reports_fetch_failures_in_a_sentence(disc, monkeypatch):
    monkeypatch.setattr(handlers.keep, "consider_reference", lambda ref, **kw: _raise(RuntimeError("HTTP 403 Forbidden")))
    out = (await tools.handle_tool("consider_paper", {"reference": "https://example.org/x"}))[0].text
    assert out.startswith("Could not") and "403" in out and "Traceback" not in out
