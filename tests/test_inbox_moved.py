"""Tests for the PC-side switch that points the inbox at the Mini (INBOX_MOVED_URL)."""
import logging

import pytest

from research_library import cli
from research_library.discovery import handlers, store

URL = "https://papers.lazyeconomist.com"


def test_no_message_unless_the_setting_is_filled_in():
    assert store.moved_message({}) is None and store.moved_message({"INBOX_MOVED_URL": "  "}) is None
    assert store.moved_message({"INBOX_MOVED_URL": URL}) == f"The inbox now lives on the Mini: {URL}"


@pytest.mark.parametrize("tool", sorted(handlers.TOOL_NAMES))
def test_every_inbox_tool_points_at_the_mini_and_does_nothing(monkeypatch, tool):
    monkeypatch.setenv("INBOX_MOVED_URL", URL)
    for name in ("keep_candidates", "dismiss_candidates", "consider_reference"):
        monkeypatch.setattr(f"research_library.discovery.keep.{name}",
                            lambda *a, _n=name, **k: pytest.fail(f"{_n} must not be called"))
    monkeypatch.setattr("research_library.discovery.store.save_follow",
                        lambda *a, **k: pytest.fail("follow settings must not be written"))
    assert handlers.handle(tool, {"ids": ["x"], "all": True, "reference": "10.1/x", "follow": ["A"]}) == \
        f"The inbox now lives on the Mini: {URL}"


@pytest.mark.parametrize("argv", [["discover"], ["weekly"], ["nightly"]])
def test_admin_commands_refuse_loudly(monkeypatch, argv):
    monkeypatch.setenv("INBOX_MOVED_URL", URL)
    monkeypatch.setattr("research_library.discovery.run.discover", lambda **k: pytest.fail("must not run"))
    monkeypatch.setattr("research_library.discovery.weekly.send_weekly", lambda **k: pytest.fail("must not send"))
    monkeypatch.setattr(cli, "_refresh", lambda a, log: pytest.fail("must not refresh"))
    args = cli.build_parser().parse_args(argv)
    assert args.func(args, logging.getLogger("t")) == 1
