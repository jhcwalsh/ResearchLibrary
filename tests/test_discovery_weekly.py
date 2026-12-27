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


def test_email_sorts_papers_into_top_picks_worth_a_look_and_less_likely():
    cands = [_c("t1", "2026-11-26", rec="keep", topic="PE", venue="The Journal of Portfolio Management"),
             _c("t2", "2026-11-16", rec="keep", venue="The Journal of Portfolio Management"),
             _c("w1", "2026-11-25", rec="keep"), _c("w2", "2026-11-18", rec="keep", topic="PE", title="Old One"),
             _c("l1", "2026-11-24", topic="PE"), _c("l2", "2026-11-21", topic="PE"), _c("l3", "2026-11-14")]
    mail = weekly.build_weekly(cands, {}, TODAY)
    assert mail["subject"] == "Research Library: 2 top picks, 7 waiting" and mail["pending"] == 7
    text = mail["text"]
    assert "7 pending · 3 new this week · 3 expire before the next email" in text
    top, rest = text.split("Worth a look")
    assert "Top picks" in top and top.index("Paper t1") < top.index("Paper t2")
    assert "https://example.org/t1" in top and "Summary of t1." in top and "2 days left" in top
    assert "Haiku: keep · The Journal of Portfolio Management" in top
    worth, less = rest.split("Less likely")
    assert "Paper w1" in worth and "Old One" in worth and "4 days left" in worth and "https://example.org/w1" in worth
    assert "- PE: 2" in less and "- Risk: 1" in less
    for low in ("Paper l1", "Paper l2", "Paper l3"):
        assert low not in text, "a less likely paper is counted, not listed"
    for shown in ("Paper t1", "Paper t2", "Paper w1", "Old One"):
        assert text.count(shown) == 1, "each listed paper appears once"
    assert "http://localhost:8501" in text
    for heading in ("Top picks", "Worth a look", "Less likely"):
        assert heading in mail["html"]
    for gone in ("Recommended to keep", "New this week", "Expiring before next Saturday", "Everything else"):
        assert gone not in text and gone not in mail["html"]


def test_subject_counts_the_top_picks_or_says_there_are_none():
    one = weekly.build_weekly([_c("t", "2026-11-26", rec="keep", venue="The Journal of Portfolio Management"), _c("l", "2026-11-26")], {}, TODAY)
    assert one["subject"] == "Research Library: 1 top pick, 2 waiting"
    none = weekly.build_weekly([_c("w", "2026-11-26", rec="keep"), _c("l", "2026-11-26")], {}, TODAY)
    assert none["subject"] == "Research Library: 2 waiting, no top picks"
    assert "Top picks" not in none["text"] and "Top picks" not in none["html"]
    only_low = weekly.build_weekly([_c("l", "2026-11-26")], {}, TODAY)
    assert "Worth a look" not in only_low["text"] and "- Risk: 1" in only_low["text"]


def test_the_history_of_decisions_moves_a_paper_between_tiers():
    decided = ([{"vector": [1, 0], "kept": True, "bulk": False, "decided": "2026-11-01"}] * 12
               + [{"vector": [0, 1], "kept": False, "bulk": False, "decided": "2026-11-01"}] * 12)
    cands = [_c("near", "2026-11-26", rec="keep", vector=[1, 0]), _c("far", "2026-11-26", rec="keep", vector=[0, 1])]
    text = weekly.build_weekly(cands, {}, TODAY, decided=decided)["text"]
    assert "Paper near" in text.split("Top picks")[1].split("Less likely")[0] and "Paper far" not in text
    assert "like 10 of 10 similar papers you kept" in text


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


def test_a_long_list_of_top_picks_is_capped():
    cands = [_c(f"p{i:02d}", "2026-11-25", rec="keep", title=f"Title {i:02d}", venue="The Journal of Portfolio Management") for i in range(35)]
    mail = weekly.build_weekly(cands, {}, TODAY)
    assert mail["text"].count("Title ") == 30 and "and 5 more in the Inbox" in mail["text"]
    assert mail["html"].count("Title ") == 30 and "and 5 more in the Inbox" in mail["html"]
    assert mail["subject"] == "Research Library: 35 top picks, 35 waiting"


def test_send_weekly_sends_one_email_through_gmail(tmp_path):
    FakeSMTP.sent = []
    _seed(tmp_path, [_c("k", "2026-11-27", rec="keep")])
    result = weekly.send_weekly(today=TODAY, env=ENV, root=tmp_path, smtp_factory=FakeSMTP)
    assert result["status"] == "sent" and result["pending"] == 1 and result["to"] == "reader@example.org"
    (smtp, msg), = FakeSMTP.sent
    assert (smtp.host, smtp.port) == ("smtp.gmail.com", 465) and smtp.login_args == ("sender@example.org", "app-pw")
    assert msg["To"] == "reader@example.org" and msg["From"] == "sender@example.org"
    assert msg["Subject"] == "Research Library: 1 waiting, no top picks"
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
    cands = [_c("k", "2026-11-27", rec="keep", fit="0.5", url="javascript:alert(1)", summary=None, venue="The Journal of Portfolio Management"),
             _c("j", "2026-11-26", rec="keep", fit="n/a", venue="The Journal of Portfolio Management"),
             _c("v", "2026-11-26", rec=None, topic=None, venue=None, vector="not a vector", fit=None)]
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


def test_worth_a_look_lists_papers_by_topic_with_a_one_line_summary_and_link():
    cands = [_c("t1", "2026-11-26", rec="keep", topic="PE", venue="The Journal of Portfolio Management"),
             _c("m1", "2026-11-25", rec="keep", summary="It tests U.S. momentum funds over forty years of data. Second sentence."),
             _c("m2", "2026-11-24", rec="keep", topic="PE", title="Buyout <b>Fees</b>"),
             _c("old", "2026-11-18", rec="keep", title="Old One")]
    mail = weekly.build_weekly(cands, {}, TODAY)
    section = mail["text"].split("Worth a look")[1].split("Last week:")[0]
    assert section.index("PE") < section.index("Buyout Fees") < section.index("Risk") < section.index("Paper m1")
    assert "It tests U.S. momentum funds over forty years of data." in section and "Second sentence" not in section
    assert "https://example.org/m1" in section and "https://example.org/m2" in section
    assert "Paper t1" not in section, "top picks are already listed in full above"
    assert "Old One (Doe 2026 · fit 0.60 · 4 days left)" in section and "Paper m1 (Doe 2026 · fit 0.60)" in section
    html_part = mail["html"].split("Worth a look")[1]
    assert '<a href="https://example.org/m2">Buyout Fees</a>' in html_part
    assert "Less likely" not in mail["text"], "nothing is in the low tier here"


def test_a_written_overview_of_the_weeks_papers_opens_the_email():
    seen = []

    def writer(papers):
        seen.extend(p["id"] for p in papers)
        return "Private equity fees dominate <this> week."

    cands = [_c("k1", "2026-11-26", rec="keep", topic="PE", venue="The Journal of Portfolio Management"), _c("m1", "2026-11-25"), _c("old", "2026-11-18")]
    mail = weekly.build_weekly(cands, {}, TODAY, overview_writer=writer)
    assert sorted(seen) == ["k1", "m1"], "only this week's arrivals are summarised"
    text = mail["text"]
    assert text.index("This week in brief") < text.index("Private equity fees dominate <this> week.") \
        < text.index("Top picks")
    assert "Private equity fees dominate &lt;this&gt; week." in mail["html"]


def test_the_email_still_goes_when_the_overview_cannot_be_written():
    def broken(papers):
        raise RuntimeError("model unavailable")

    for writer in (broken, lambda papers: None, None):
        mail = weekly.build_weekly([_c("m1", "2026-11-25", rec="keep")], {}, TODAY, overview_writer=writer)
        assert "This week in brief" not in mail["text"] and "Paper m1" in mail["text"]


def test_no_overview_is_asked_for_in_a_week_with_no_new_papers():
    called = []
    weekly.build_weekly([_c("old", "2026-11-18")], {}, TODAY, overview_writer=lambda p: called.append(1) or "x")
    assert called == []


def test_write_overview_gives_the_model_each_paper_and_returns_its_text():
    from types import SimpleNamespace
    asked = {}

    class Client:
        class messages:
            @staticmethod
            def create(**kw):
                asked.update(kw)
                return SimpleNamespace(stop_reason="end_turn",
                                       content=[SimpleNamespace(type="text", text="  Two themes stand out.  ")])

    out = weekly.write_overview([_c("m1", "2026-11-25", topic="PE", title="Buyout Fees")], client=Client)
    prompt = asked["messages"][0]["content"]
    assert out == "Two themes stand out." and "Buyout Fees" in prompt and "PE" in prompt and "Summary of m1." in prompt


def test_send_weekly_passes_the_overview_writer_through(tmp_path):
    _seed(tmp_path, [_c("m1", "2026-11-27")])
    out = weekly.send_weekly(today=TODAY, dry_run=True, env=ENV, root=tmp_path,
                             overview_writer=lambda papers: "A quiet week.")
    assert "A quiet week." in out["text"]


def test_send_weekly_scores_against_the_stored_decisions(tmp_path):
    kept = [{"id": f"k{i}", "title": f"Kept {i}", "vector": [1, 0]} for i in range(12)]
    gone = [{"id": f"g{i}", "title": f"Gone {i}", "vector": [0, 1]} for i in range(12)]
    store.save_digest({"date": "2026-11-01", "candidates": kept + gone, "sent": []}, tmp_path)
    store.save_ledger({c["id"]: {"status": "kept" if c in kept else "dismissed", "date": "2026-11-02T10:00:00+00:00",
                                 "digest": "2026-11-01", "title": c["title"], "zotero_key": None} for c in kept + gone}, tmp_path)
    _seed(tmp_path, [_c("near", "2026-11-27", rec="keep", vector=[1, 0])])
    out = weekly.send_weekly(today=TODAY, dry_run=True, env=ENV, root=tmp_path)
    assert out["subject"] == "Research Library: 1 top pick, 1 waiting" and "like 10 of 10 similar papers you kept" in out["text"]
