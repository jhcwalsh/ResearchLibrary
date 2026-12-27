"""Tests for the daily discovery run."""
import json
from datetime import datetime

import numpy as np

from research_library.discovery import run, store


def test_compute_window():
    now = datetime(2026, 10, 16, 6, 30)
    assert run.compute_window(None, now, None) == (datetime(2026, 10, 14, 6, 30), now)
    assert run.compute_window("2026-10-15T20:00:00", now, None)[0] == datetime(2026, 10, 15, 6, 30)
    assert run.compute_window("2026-09-01T06:30:00", now, None)[0] == datetime(2026, 10, 9, 6, 30)
    assert run.compute_window(None, now, 3)[0] == datetime(2026, 10, 13, 6, 30)


def _setup(tmp_path):
    index = {"generated_at": "x", "unique_papers": 2, "categories": {
        "Big": {"summary": "s", "subcategories": {}, "papers": [
            {"key": "B1", "title": "Owned", "authors": ["Doe, J"], "year": "2020", "abstract": "a", "doi": "10.9/owned"}]},
        "Small": {"summary": "s", "subcategories": {}, "papers": [
            {"key": "S1", "title": "Small one", "authors": ["Roe, R"], "year": "2021", "abstract": "b", "doi": ""}]}}}
    ip = tmp_path / "library_index.json"
    ip.write_text(json.dumps(index), encoding="utf-8")
    v = np.eye(4, dtype=np.float32)[:2]
    library = {"keys": ["B1", "S1"], "vectors": v, "paper_cats": ["Big", "Small"], "cat_names": ["Big", "Small"], "cat_vectors": v}
    return ip, library


def _cand(title, **kw):
    c = {"source": "arxiv", "title": title, "authors": ["Doe, Jane"], "year": "2026", "published": "2026-10-15", "abstract": "abs",
         "doi": "", "url": "u", "pdf_url": "", "arxiv_id": title, "ssrn_id": "", "venue": "arXiv q-fin.PM", "extra": {}}
    c.update(kw)
    return c


def _raise(exc):
    raise exc


def test_discover_writes_digest_pending_and_last_run(tmp_path, monkeypatch):
    ip, library = _setup(tmp_path)
    root = tmp_path / "disc"
    fetchers = {"arxiv": lambda **kw: [_cand("New A"), _cand("Owned", doi="10.9/owned")],
                "ssrn": lambda **kw: [_cand("New S", source="ssrn", abstract="", ssrn_id="7", arxiv_id="")],
                "openalex": lambda **kw: _raise(RuntimeError("down"))}
    monkeypatch.setattr(run.summaries, "ensure_queries", lambda *a, **k: {"Big": ["q"], "Small": ["q"]})
    calls = []

    def fake_summary(client, cand, nearest):
        calls.append(cand["title"])
        if cand["title"] == "New S":
            raise RuntimeError("boom")
        return {"summary": "S", "why_it_fits": "W", "recommendation": "keep", "reason": "R"}

    monkeypatch.setattr(run.summaries, "summarize_candidate", fake_summary)
    embed = lambda texts: np.array([[1, 0.2, 0, 0] if "New A" in t else [0.2, 1, 0, 0] for t in texts], dtype=np.float32)  # noqa: E731
    monkeypatch.setenv("UNPAYWALL_EMAIL", "me@example.org")
    out = run.discover(progress=lambda m: None, client=object(), now=datetime(2026, 10, 16, 6, 30), root=root,
                       index_path=ip, library=library, embed=embed, fetchers=fetchers)
    assert out["fetched"] == {"arxiv": 2, "ssrn": 1, "openalex": 0} and out["new"] == 2 and out["shown"] == 2
    assert out["by_topic"] == {"Big": 1, "Small": 1} and out["digest"] == "2026-10-16"
    digest = store.load_digest("2026-10-16", root)
    titles = {c["title"]: c for c in digest["candidates"]}
    assert titles["New A"]["topic"] == "Big" and titles["New A"]["summary"] == "S" and len(titles["New A"]["vector"]) == 4
    assert titles["New S"]["summary"] is None and titles["New S"]["reason"].startswith("summary failed")
    assert all(e["status"] == "pending" for e in store.load_ledger(root).values()) and len(store.load_ledger(root)) == 2
    assert store.load_follow(root)["last_run"] == "2026-10-16T06:30:00"


def test_dry_run_writes_nothing_and_skips_summaries(tmp_path, monkeypatch):
    ip, library = _setup(tmp_path)
    root = tmp_path / "disc"
    monkeypatch.setattr(run.summaries, "ensure_queries", lambda *a, **k: {"Big": ["q"], "Small": ["q"]})
    monkeypatch.setattr(run.summaries, "summarize_candidate", lambda *a, **k: _raise(AssertionError("should not summarise")))
    fetchers = {"arxiv": lambda **kw: [_cand("New A")], "ssrn": lambda **kw: [], "openalex": lambda **kw: []}
    out = run.discover(dry_run=True, progress=lambda m: None, client=object(), now=datetime(2026, 10, 16, 6, 30), root=root,
                       index_path=ip, library=library,
                       embed=lambda texts: np.array([[1, 0, 0, 0]] * len(texts), dtype=np.float32), fetchers=fetchers)
    assert out["shown"] == 1 and out["digest"] is None and out["selected"][0]["title"] == "New A"
    assert not root.exists() or not list(root.glob("*.json"))


def test_discover_does_not_overwrite_follow_changes_made_during_the_run(tmp_path, monkeypatch):
    ip, library = _setup(tmp_path)
    root = tmp_path / "disc"
    monkeypatch.setattr(run.summaries, "ensure_queries", lambda *a, **k: {"Big": ["q"], "Small": ["q"]})

    def arxiv_that_unfollows(**kw):  # Desktop changes the follow file while the run is fetching
        store.save_follow({**store.load_follow(root), "unfollowed": ["Small"]}, root)
        return []

    fetchers = {"arxiv": arxiv_that_unfollows, "ssrn": lambda **kw: [], "openalex": lambda **kw: []}
    run.discover(progress=lambda m: None, client=object(), now=datetime(2026, 10, 16, 6, 30), root=root,
                 index_path=ip, library=library, embed=lambda texts: np.zeros((len(texts), 4), dtype=np.float32), fetchers=fetchers)
    f = store.load_follow(root)
    assert f["unfollowed"] == ["Small"] and f["last_run"] == "2026-10-16T06:30:00"


def test_discover_says_how_many_papers_each_check_caught(tmp_path, monkeypatch):
    ip, library = _setup(tmp_path)
    monkeypatch.setenv("UNPAYWALL_EMAIL", "me@example.org")
    fetchers = {"arxiv": lambda **kw: [_cand("New A"), _cand("Owned", doi="10.9/owned"), _cand("Small-One")],
                "ssrn": lambda **kw: [_cand("New A!", source="ssrn", ssrn_id="7", arxiv_id="")],
                "openalex": lambda **kw: []}
    monkeypatch.setattr(run.summaries, "ensure_queries", lambda *a, **k: {"Big": ["q"], "Small": ["q"]})
    said = []
    run.discover(dry_run=True, progress=said.append, client=object(), now=datetime(2026, 10, 16, 6, 30),
                 root=tmp_path / "disc", index_path=ip, library=library, fetchers=fetchers,
                 embed=lambda texts: np.array([[1, 0.2, 0, 0] for _ in texts], dtype=np.float32))
    assert ("4 fetched, 1 new (1 folded across sources, 2 already held, 0 already seen; "
            "the looser title match caught 1)") in said


def _tier_run(tmp_path, monkeypatch, said, dry_run=False):
    ip, library = _setup(tmp_path)
    monkeypatch.setenv("UNPAYWALL_EMAIL", "me@example.org")
    monkeypatch.setattr(run.summaries, "ensure_queries", lambda *a, **k: {"Big": ["q"], "Small": ["q"]})
    monkeypatch.setattr(run.summaries, "summarize_candidate",
                        lambda *a, **k: {"summary": "S", "why_it_fits": "W", "recommendation": "keep", "reason": "R"})
    fetchers = {"arxiv": lambda **kw: [_cand("New A")], "ssrn": lambda **kw: [], "openalex": lambda **kw: []}
    return run.discover(dry_run=dry_run, progress=said.append, client=object(), now=datetime(2026, 10, 16, 6, 30),
                        root=tmp_path / "disc", index_path=ip, library=library, fetchers=fetchers,
                        embed=lambda texts: np.array([[1, 0.2, 0, 0] for _ in texts], dtype=np.float32))


def test_discover_logs_how_the_shown_papers_fall_into_tiers(tmp_path, monkeypatch):
    said = []
    _tier_run(tmp_path, monkeypatch, said)
    assert "tiers: 1 top, 0 middle, 0 low" in said      # Haiku: keep (2) + arXiv q-fin.PM (1)
    dry = []
    (tmp_path / "dry").mkdir()
    _tier_run(tmp_path / "dry", monkeypatch, dry, dry_run=True)
    assert not [m for m in dry if m.startswith("tiers:")], "a dry run has no verdicts to score"


def test_discover_carries_on_when_the_tiers_cannot_be_worked_out(tmp_path, monkeypatch):
    monkeypatch.setattr(run.store, "decided_candidates", lambda root=None: _raise(OSError("ledger unreadable")))
    said = []
    out = _tier_run(tmp_path, monkeypatch, said)
    assert out["digest"] == "2026-10-16" and "tiers: could not be worked out (ledger unreadable)" in said


def test_discover_asks_the_followed_journals_and_counts_them(tmp_path, monkeypatch):
    ip, library = _setup(tmp_path)
    asked = {}

    def journals(**kw):
        asked.update(kw)
        return [_cand("From JPM", source="openalex", arxiv_id="", doi="10.3905/jpm.1")]

    fetchers = {"arxiv": lambda **kw: [], "ssrn": lambda **kw: [], "openalex": lambda **kw: [], "journals": journals}
    monkeypatch.setattr(run.summaries, "ensure_queries", lambda *a, **k: {"Big": ["q"], "Small": ["q"]})
    monkeypatch.setenv("UNPAYWALL_EMAIL", "me@example.org")
    out = run.discover(now=datetime(2026, 11, 29, 5, 30), client=object(), root=tmp_path / "disc", index_path=ip,
                       library=library, embed=lambda texts: np.array([[1, 0.2, 0, 0] for _ in texts], dtype=np.float32), fetchers=fetchers, dry_run=True)
    assert asked["doi_prefixes"] == ["10.3905"] and asked["mailto"] == "me@example.org"
    assert out["fetched"]["journals"] == 1


def test_journals_are_skipped_without_a_contact_email(tmp_path, monkeypatch):
    ip, library = _setup(tmp_path)
    fetchers = {"arxiv": lambda **kw: [], "ssrn": lambda **kw: [], "openalex": lambda **kw: [],
                "journals": lambda **kw: _raise(AssertionError("must not be called"))}
    monkeypatch.setattr(run.summaries, "ensure_queries", lambda *a, **k: {"Big": ["q"], "Small": ["q"]})
    monkeypatch.delenv("UNPAYWALL_EMAIL", raising=False)
    out = run.discover(now=datetime(2026, 11, 29, 5, 30), client=object(), root=tmp_path / "disc", index_path=ip,
                       library=library, embed=lambda texts: np.array([[1, 0.2, 0, 0] for _ in texts], dtype=np.float32), fetchers=fetchers, dry_run=True)
    assert out["fetched"]["journals"] == 0


def test_ssrn_abstracts_are_filled_before_scoring_so_the_paper_is_scored_on_its_abstract(tmp_path, monkeypatch):
    ip, library = _setup(tmp_path)
    embedded = []

    def fill(cands, mailto):
        for c in cands:
            c["abstract"] = "Filled from Crossref."
        return len(cands)

    def embed(texts):
        embedded.extend(texts)
        return np.array([[1, 0.2, 0, 0] for _ in texts], dtype=np.float32)

    ssrn = lambda **kw: [_cand("From SSRN", source="ssrn", arxiv_id="", ssrn_id="77", abstract="")]
    fetchers = {"arxiv": lambda **kw: [], "ssrn": ssrn, "openalex": lambda **kw: [], "ssrn_abstracts": fill}
    monkeypatch.setattr(run.summaries, "ensure_queries", lambda *a, **k: {"Big": ["q"], "Small": ["q"]})
    out = run.discover(now=datetime(2026, 11, 29, 5, 30), client=object(), root=tmp_path / "disc", index_path=ip,
                       library=library, embed=embed, fetchers=fetchers, dry_run=True)
    assert any("Filled from Crossref." in t for t in embedded)
    assert out["abstracts_filled"] == 1


def test_a_failing_abstract_lookup_does_not_stop_the_run(tmp_path, monkeypatch):
    ip, library = _setup(tmp_path)
    fetchers = {"arxiv": lambda **kw: [_cand("New A")], "ssrn": lambda **kw: [], "openalex": lambda **kw: [],
                "ssrn_abstracts": lambda cands, mailto: _raise(OSError("down"))}
    monkeypatch.setattr(run.summaries, "ensure_queries", lambda *a, **k: {"Big": ["q"], "Small": ["q"]})
    out = run.discover(now=datetime(2026, 11, 29, 5, 30), client=object(), root=tmp_path / "disc", index_path=ip,
                       library=library, embed=lambda texts: np.array([[1, 0.2, 0, 0] for _ in texts], dtype=np.float32),
                       fetchers=fetchers, dry_run=True)
    assert out["new"] == 1 and out["abstracts_filled"] == 0
