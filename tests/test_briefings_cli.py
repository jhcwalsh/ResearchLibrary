"""Tests for `research-admin briefing` and `briefings`. The build itself is stubbed: no model is called."""
import logging

from research_library import cli
from research_library.briefings import build, store

LOG = logging.getLogger("t")
BRIEFING = {"slug": "momentum-crashes", "topic": "Momentum crashes", "built_at": "2026-12-07T09:00:00", "status": "fresh",
            "quick": {"banner": "Built from 4 library papers (2 read inside the PDF).", "headline": "H",
                      "what_we_know": [], "thin_or_contested": [], "papers_to_name": []},
            "detail": {"sections": [], "papers": {}}, "removed": [], "usage": {"cost_usd": 0.21}}


def _run(argv):
    args = cli.build_parser().parse_args(argv)
    return args.func(args, LOG)


def test_briefing_refuses_on_a_machine_that_is_a_copy(monkeypatch, caplog):
    monkeypatch.setenv("PULL_FROM", "me@mini:cache")
    monkeypatch.setattr(build, "build_briefing", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not build")))
    with caplog.at_level(logging.ERROR):
        assert _run(["briefing", "momentum crashes"]) == 1
    assert "Build it on the Mini" in caplog.text


def test_briefing_builds_and_prints_the_quick_layer(monkeypatch, capsys, caplog):
    monkeypatch.delenv("PULL_FROM", raising=False)
    seen = {}
    monkeypatch.setattr(build, "build_briefing", lambda topic, refresh=False, progress=None: seen.update(topic=topic, refresh=refresh) or BRIEFING)
    with caplog.at_level(logging.INFO):
        assert _run(["briefing", "momentum crashes", "--refresh"]) == 0
    assert seen == {"topic": "momentum crashes", "refresh": True}
    assert "Built from 4 library papers" in capsys.readouterr().out and "cost $0.21" in caplog.text


def test_briefing_reports_nothing_failed_and_busy(monkeypatch, caplog):
    monkeypatch.delenv("PULL_FROM", raising=False)
    for result, code, words in (({"status": "nothing", "relevant": 1}, 0, "nothing close"),
                                ({"status": "failed", "error": "too few claims survived checking",
                                  "removed": [{"text": "X.", "reason": "absent"}]}, 1, "removed: X."),
                                ({"status": "busy"}, 1, "already running")):
        monkeypatch.setattr(build, "build_briefing", lambda *a, _r=result, **k: _r)
        with caplog.at_level(logging.INFO):
            assert _run(["briefing", "x"]) == code
        assert words in caplog.text


def test_briefings_lists_newest_first(monkeypatch, caplog):
    monkeypatch.setattr(store, "load_index", lambda: {
        "a": {"topic": "Older", "built_at": "2026-12-01T09:00:00", "status": "fresh", "papers": 5},
        "b": {"topic": "Newer", "built_at": "2026-12-07T09:00:00", "status": "failed", "papers": 7}})
    with caplog.at_level(logging.INFO):
        assert _run(["briefings"]) == 0
    assert caplog.text.index("Newer") < caplog.text.index("Older") and "last build failed" in caplog.text
