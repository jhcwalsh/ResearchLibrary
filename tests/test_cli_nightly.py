"""Tests for `research-admin nightly`: refresh, then embed and contents only after a rebuild, then discover."""
import logging

from research_library import cli


def _run(monkeypatch, refresh=(0, False), embed=0, contents=0, pdfs=0, fulltext=0, discover=0, argv=("nightly",)):
    calls = []
    monkeypatch.delenv("INBOX_MOVED_URL", raising=False)
    monkeypatch.setattr(cli, "_refresh", lambda a, log: (calls.append(("refresh", a.check)), refresh)[1])
    monkeypatch.setattr(cli, "cmd_embed", lambda a, log: (calls.append(("embed", a.force)), embed)[1])
    monkeypatch.setattr(cli, "cmd_contents", lambda a, log: (calls.append(("contents", a.force)), contents)[1])
    monkeypatch.setattr(cli, "cmd_pdfs", lambda a, log: (calls.append(("pdfs",)), pdfs)[1])
    monkeypatch.setattr(cli, "cmd_fulltext", lambda a, log: (calls.append(("fulltext", a.limit)), fulltext)[1])
    monkeypatch.setattr(cli, "cmd_discover", lambda a, log: (calls.append(("discover", a.dry_run)), discover)[1])
    args = cli.build_parser().parse_args(list(argv))
    return args.func(args, logging.getLogger("t")), calls


def test_unchanged_library_goes_straight_to_discover(monkeypatch):
    assert _run(monkeypatch) == (0, [("refresh", False), ("pdfs",), ("fulltext", None), ("discover", False)])


def test_rebuilt_library_is_embedded_and_summarised_before_discover(monkeypatch):
    code, calls = _run(monkeypatch, refresh=(0, True))
    assert code == 0 and calls == [("refresh", False), ("embed", True), ("contents", False), ("pdfs",), ("fulltext", None), ("discover", False)]


def test_a_failed_refresh_still_runs_discover_and_reports_failure(monkeypatch):
    code, calls = _run(monkeypatch, refresh=(1, False))
    assert code == 1 and calls[-1] == ("discover", False)


def test_dry_run_only_checks_and_writes_nothing(monkeypatch):
    assert _run(monkeypatch, argv=("nightly", "--dry-run")) == (0, [("refresh", True), ("discover", True)])


def test_a_step_that_raises_is_a_failure_not_a_traceback(monkeypatch):
    monkeypatch.delenv("INBOX_MOVED_URL", raising=False)
    monkeypatch.setattr(cli, "_refresh", lambda a, log: (0, False))
    monkeypatch.setattr(cli, "cmd_pdfs", lambda a, log: 0)  # these two would call Zotero and Voyage for real
    monkeypatch.setattr(cli, "cmd_fulltext", lambda a, log: 0)
    monkeypatch.setattr(cli, "cmd_discover", lambda a, log: (_ for _ in ()).throw(RuntimeError("boom")))
    args = cli.build_parser().parse_args(["nightly"])
    assert args.func(args, logging.getLogger("t")) == 1


def test_a_failed_pdf_record_still_runs_discover_and_reports_failure(monkeypatch):
    code, calls = _run(monkeypatch, pdfs=1)
    assert code == 1 and calls[-1] == ("discover", False)


def test_a_failed_full_text_build_still_runs_discover_and_reports_failure(monkeypatch):
    code, calls = _run(monkeypatch, fulltext=1)
    assert code == 1 and calls[-1] == ("discover", False)
