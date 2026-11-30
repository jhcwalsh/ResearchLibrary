"""Tests for the Saturday email: what it says, when it sends, and the `weekly` subcommand."""
import logging
from datetime import date

from research_library import cli
from research_library.discovery import store, weekly

TODAY = date(2026, 11, 28)
ENV = {"GMAIL_USER": "sender@example.org", "GMAIL_APP_PASSWORD": "app-pw", "DIGEST_TO": "reader@example.org"}


def _c(cid, digest, rec="maybe", topic="Risk", title=None, **kw):
    c = {"id": cid, "title": title or f"Paper {cid}", "digest": digest, "fit": 0.6, "topic": topic,
         "recommendation": rec, "authors": ["Doe, Jane"], "year": "2026",
         "url": f"https://example.org/{cid}", "summary": f"Summary of {cid}."}
    c.update(kw)
    return c


class FakeSMTP:
    sent = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port, self.timeout, self.login_args = host, port, timeout, None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def login(self, user, password):
        self.login_args = (user, password)

    def send_message(self, msg):
        FakeSMTP.sent.append((self, msg))


def _seed(tmp_path, cands, day="2026-11-27"):
    digest = {"date": day, "generated_at": "x", "window": {}, "stats": {}, "candidates": cands, "sent": []}
    store.save_digest(digest, tmp_path)
    store.record_pending(digest, tmp_path)


def test_nothing_pending_builds_no_email():
    assert weekly.build_weekly([], {}, TODAY) is None


def test_email_counts_recommended_expiring_and_the_rest():
    cands = [_c("k1", "2026-11-26", rec="keep", topic="PE"), _c("k2", "2026-11-16", rec="keep"),
             _c("m1", "2026-11-25"), _c("m2", "2026-11-24", topic="PE"),
             _c("mid", "2026-11-21", topic="PE"),
             _c("old", "2026-11-18", title="Old One"), _c("older", "2026-11-14", title="Older One")]
    mail = weekly.build_weekly(cands, {}, TODAY)
    assert mail["subject"] == "Research Library: 7 papers waiting, 2 recommended"
    text = mail["text"]
    assert "7 pending · 3 new this week · 3 expire before the next email" in text
    keep_part, rest = text.split("Expiring before next Saturday")
    assert keep_part.index("Paper k1") < keep_part.index("Paper k2")
    assert "https://example.org/k1" in keep_part and "Summary of k1." in keep_part and "2 days left" in keep_part
    expiring, everything_else = rest.split("Everything else")
    assert "Old One" in expiring and "Older One" in expiring and "Paper k2" not in expiring
    # m1 and m2 arrived this week, so they are named under "New this week", not counted here
    assert "PE: 1" in everything_else and "Risk:" not in everything_else
    assert "http://localhost:8501" in text


def test_email_reports_last_weeks_activity_from_the_ledger():
    ledger = {"a": {"status": "kept", "date": "2026-11-25T10:00:00+00:00"},
              "b": {"status": "dismissed", "date": "2026-11-22T10:00:00+00:00"},
              "c": {"status": "expired", "date": "2026-11-27T05:30:00+00:00"},
              "d": {"status": "expired", "date": "2026-11-28T05:30:00+00:00"},
              "e": {"status": "kept", "date": "2026-11-10T10:00:00+00:00"},
              "f": {"status": "pending", "date": "2026-11-27T05:30:00+00:00"},
              # the Saturday before: already in last week's email, so not counted again
              "g": {"status": "kept", "date": "2026-11-21T05:30:00+00:00"}}
    mail = weekly.build_weekly([_c("x", "2026-11-27")], ledger, TODAY)
    assert "Last week: 1 kept, 1 dismissed, 2 expired unread" in mail["text"]


def test_html_part_escapes_paper_text_and_links_the_title():
    cands = [_c("k", "2026-11-27", rec="keep", title="Risk in S&amp;P <i>500</i> <script>x</script>",
                summary="Uses <b>bold</b> & more.")]
    html_part = weekly.build_weekly(cands, {}, TODAY)["html"]
    assert "<script>" not in html_part and "<b>bold</b>" not in html_part
    assert "Risk in S&amp;P 500" in html_part and "&lt;b&gt;bold&lt;/b&gt; &amp; more." in html_part
    assert '<a href="https://example.org/k"' in html_part


def test_long_expiring_list_is_capped():
    cands = [_c(f"p{i:02d}", "2026-11-15", title=f"Title {i:02d}") for i in range(20)]
    text = weekly.build_weekly(cands, {}, TODAY)["text"]
    assert text.count("Title ") == 15 and "and 5 more" in text


def test_send_weekly_sends_one_email_through_gmail(tmp_path):
    FakeSMTP.sent = []
    _seed(tmp_path, [_c("k", "2026-11-27", rec="keep")])
    result = weekly.send_weekly(today=TODAY, env=ENV, root=tmp_path, smtp_factory=FakeSMTP)
    assert result["status"] == "sent" and result["pending"] == 1 and result["to"] == "reader@example.org"
    (smtp, msg), = FakeSMTP.sent
    assert (smtp.host, smtp.port) == ("smtp.gmail.com", 465) and smtp.login_args == ("sender@example.org", "app-pw")
    assert msg["To"] == "reader@example.org" and msg["From"] == "sender@example.org"
    assert msg["Subject"] == "Research Library: 1 paper waiting, 1 recommended"
    kinds = [part.get_content_type() for part in msg.iter_parts()]
    assert kinds == ["text/plain", "text/html"]


def test_send_weekly_defaults_recipient_to_the_sender(tmp_path):
    FakeSMTP.sent = []
    _seed(tmp_path, [_c("k", "2026-11-27")])
    env = {k: v for k, v in ENV.items() if k != "DIGEST_TO"}
    assert weekly.send_weekly(today=TODAY, env=env, root=tmp_path, smtp_factory=FakeSMTP)["to"] == "sender@example.org"


def test_send_weekly_without_settings_sends_nothing_and_names_what_is_missing(tmp_path):
    FakeSMTP.sent = []
    _seed(tmp_path, [_c("k", "2026-11-27")])
    result = weekly.send_weekly(today=TODAY, env={"GMAIL_USER": "sender@example.org"}, root=tmp_path,
                                smtp_factory=FakeSMTP)
    assert result["status"] == "not_configured" and result["missing"] == ["GMAIL_APP_PASSWORD"]
    assert FakeSMTP.sent == []


def test_send_weekly_skips_when_nothing_is_pending_and_on_dry_run(tmp_path):
    FakeSMTP.sent = []
    assert weekly.send_weekly(today=TODAY, env=ENV, root=tmp_path, smtp_factory=FakeSMTP)["status"] == "nothing_pending"
    _seed(tmp_path, [_c("k", "2026-11-27", rec="keep")])
    result = weekly.send_weekly(today=TODAY, env={}, root=tmp_path, smtp_factory=FakeSMTP, dry_run=True)
    assert result["status"] == "dry_run" and "Paper k" in result["text"]
    assert FakeSMTP.sent == []


def test_weekly_subcommand_exit_codes(monkeypatch):
    seen = {}

    def fake(**kw):
        seen.update(kw)
        return seen["result"]

    monkeypatch.setattr("research_library.discovery.weekly.send_weekly", fake)
    log = logging.getLogger("t")
    for result, code in [({"status": "sent", "pending": 3, "subject": "s", "to": "r@example.org"}, 0),
                         ({"status": "nothing_pending"}, 0),
                         ({"status": "dry_run", "subject": "s", "text": "body"}, 0),
                         ({"status": "not_configured", "missing": ["GMAIL_USER"]}, 1)]:
        seen["result"] = result
        args = cli.build_parser().parse_args(["weekly", "--dry-run"])
        assert args.func(args, log) == code
    assert seen["dry_run"] is True

    def boom(**kw):
        raise OSError("connection refused")

    monkeypatch.setattr("research_library.discovery.weekly.send_weekly", boom)
    args = cli.build_parser().parse_args(["weekly"])
    assert args.func(args, log) == 1


def test_smtp_connection_has_a_timeout_so_a_dead_network_cannot_hang_the_task(tmp_path):
    FakeSMTP.sent = []
    _seed(tmp_path, [_c("k", "2026-11-27")])
    weekly.send_weekly(today=TODAY, env=ENV, root=tmp_path, smtp_factory=FakeSMTP)
    assert FakeSMTP.sent[0][0].timeout == 30


def test_app_password_pasted_with_spaces_of_any_kind_still_logs_in(tmp_path):
    FakeSMTP.sent = []
    _seed(tmp_path, [_c("k", "2026-11-27")])
    env = {**ENV, "GMAIL_APP_PASSWORD": "abcd efgh ijkl "}
    weekly.send_weekly(today=TODAY, env=env, root=tmp_path, smtp_factory=FakeSMTP)
    assert FakeSMTP.sent[0][0].login_args == ("sender@example.org", "abcdefghijkl")


def test_odd_paper_data_does_not_break_the_email():
    cands = [_c("k", "2026-11-27", rec="keep", fit="0.5", url="javascript:alert(1)", summary=None),
             _c("j", "2026-11-26", rec="keep", fit="n/a")]
    mail = weekly.build_weekly(cands, {}, TODAY)
    assert "fit 0.50" in mail["text"] and "n/a" not in mail["text"]
    assert "javascript" not in mail["html"] and "javascript" not in mail["text"]
    assert "<b>Paper k</b>" in mail["html"]


def test_public_address_replaces_the_localhost_footer(tmp_path):
    mail = weekly.build_weekly([_c("k", "2026-11-27")], {}, TODAY, app_url="https://papers.example.org")
    assert "open the Inbox: https://papers.example.org" in mail["text"] and "localhost" not in mail["text"]
    assert '<a href="https://papers.example.org">Inbox</a>' in mail["html"] and "localhost" not in mail["html"]
    _seed(tmp_path, [_c("k", "2026-11-27")])
    out = weekly.send_weekly(today=TODAY, env={"PUBLIC_URL": " https://papers.example.org "}, root=tmp_path, dry_run=True)
    assert "https://papers.example.org" in out["text"]


def test_this_weeks_papers_are_listed_by_topic_with_a_one_line_summary_and_link():
    cands = [_c("k1", "2026-11-26", rec="keep", topic="PE"),
             _c("m1", "2026-11-25", summary="It tests U.S. momentum funds over forty years of data. Second sentence."),
             _c("m2", "2026-11-24", topic="PE", title="Buyout <b>Fees</b>"),
             _c("old", "2026-11-18", title="Old One")]
    mail = weekly.build_weekly(cands, {}, TODAY)
    section = mail["text"].split("New this week")[1].split("Expiring before next Saturday")[0]
    assert section.index("PE") < section.index("Buyout Fees") < section.index("Risk") < section.index("Paper m1")
    assert "It tests U.S. momentum funds over forty years of data." in section and "Second sentence" not in section
    assert "https://example.org/m1" in section and "https://example.org/m2" in section
    assert "Paper k1" not in section, "recommended papers are already listed in full above"
    assert "Old One" not in section, "a paper from an earlier week is not this week's"
    html_part = mail["html"].split("New this week")[1]
    assert '<a href="https://example.org/m2">Buyout Fees</a>' in html_part
    assert "Everything else" not in mail["text"], "papers listed by name are not counted again"


def test_a_week_with_no_new_papers_has_no_new_section():
    mail = weekly.build_weekly([_c("old", "2026-11-18")], {}, TODAY)
    assert "New this week" not in mail["text"] and "New this week" not in mail["html"]
