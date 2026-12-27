"""Tests for `research-admin discover`."""
import logging

from research_library import cli


def _raise(exc):
    raise exc


def test_discover_subcommand_parses_and_calls_run(monkeypatch):
    seen = {}

    def fake(**kw):
        seen.update(kw)
        return {"fetched": {"arxiv": 1, "ssrn": 2, "openalex": 0}, "new": 3, "scored": 3, "shown": 2,
                "by_topic": {"PE": 2}, "digest": "2026-10-16", "expired": 0, "selected": []}

    monkeypatch.setattr("research_library.discovery.run.discover", fake)
    args = cli.build_parser().parse_args(["discover", "--days", "3", "--force-queries", "--dry-run"])
    assert args.func(args, logging.getLogger("t")) == 0
    assert seen["days"] == 3 and seen["force_queries"] is True and seen["dry_run"] is True and callable(seen["progress"])


def test_discover_reports_missing_index(monkeypatch):
    monkeypatch.setattr("research_library.discovery.run.discover", lambda **kw: _raise(FileNotFoundError("No library index")))
    args = cli.build_parser().parse_args(["discover"])
    assert args.func(args, logging.getLogger("t")) == 1


# ── research-admin taste ─────────────────────────────────────────────────────

def _seed_history(root, n):
    from research_library.discovery import store
    cands, ledger = [], {}
    for i in range(n):
        kept = i % 2 == 0
        c = {"id": f"c{i:03d}", "title": f"Paper {i}", "vector": [1, 0] if kept else [0, 1]}
        if kept:
            c.update(recommendation="keep", venue="The Journal of Portfolio Management")
        cands.append(c)
        ledger[c["id"]] = {"status": "kept" if kept else "dismissed", "date": f"2026-12-01T10:{i // 60:02d}:{i % 60:02d}+00:00",
                           "digest": "2026-11-30", "title": c["title"], "zotero_key": None}
    pending = {"id": "p1", "title": "Waiting", "vector": [1, 0], "recommendation": "keep", "venue": "arXiv q-fin.PM"}
    ledger["p1"] = {"status": "pending", "date": "2026-12-02T10:00:00+00:00", "digest": "2026-11-30", "title": "Waiting", "zotero_key": None}
    store.save_digest({"date": "2026-11-30", "candidates": cands + [pending], "sent": []}, root)
    store.save_ledger(ledger, root)


def _run_taste(monkeypatch, caplog, tmp_path, n):
    from research_library.discovery import store
    monkeypatch.delenv("INBOX_MOVED_URL", raising=False)
    monkeypatch.setattr(store, "DISCOVERY_DIR", tmp_path)
    _seed_history(tmp_path, n)
    args = cli.build_parser().parse_args(["taste"])
    with caplog.at_level(logging.INFO):
        code = args.func(args, logging.getLogger("t"))
    return code, "\n".join(r.getMessage() for r in caplog.records)


def test_taste_reports_how_the_tiers_matched_past_decisions(monkeypatch, caplog, tmp_path):
    code, said = _run_taste(monkeypatch, caplog, tmp_path, 100)
    assert code == 0
    assert "40 decisions scored" in said
    assert "top       20 papers   20 kept  100%" in said and "low       20 papers    0 kept    0%" in said
    assert "middle     0 papers    0 kept     -" in said and "all       40 papers   20 kept   50%" in said
    assert "Pending now: 1 top, 0 middle, 0 low" in said


def test_taste_says_when_there_is_too_little_history(monkeypatch, caplog, tmp_path):
    code, said = _run_taste(monkeypatch, caplog, tmp_path, 10)
    assert code == 0 and "Too little history to check the tiers yet (10 decisions; needs 80)." in said
    assert "Pending now: 1 top, 0 middle, 0 low" in said   # the like rule is silent this early; the fixed rules still give 3


def test_taste_does_nothing_where_the_inbox_has_moved(monkeypatch, caplog, tmp_path):
    monkeypatch.setenv("INBOX_MOVED_URL", "https://papers.example.org")
    args = cli.build_parser().parse_args(["taste"])
    with caplog.at_level(logging.INFO):
        assert args.func(args, logging.getLogger("t")) == 1
    assert "The inbox now lives on the Mini" in caplog.text
