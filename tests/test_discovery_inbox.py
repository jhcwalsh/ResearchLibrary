"""Tests for the Inbox page helpers: days left, the filtered and grouped view, keep messages."""
from datetime import date

from research_library.discovery import inbox

TODAY = date(2026, 11, 28)


def _c(cid, digest, topic="Risk", fit=0.6, rec="maybe", title="T"):
    c = {"id": cid, "title": title, "digest": digest, "fit": fit}
    if topic is not None:
        c["topic"] = topic
    if rec is not None:
        c["recommendation"] = rec
    return c


def test_days_left_counts_down_and_floors_at_zero():
    assert inbox.days_left("2026-11-28", TODAY) == 14
    assert inbox.days_left("2026-11-15", TODAY) == 1
    assert inbox.days_left("2026-11-14", TODAY) == 0
    assert inbox.days_left("2026-11-01", TODAY) == 0


def test_view_groups_by_topic_newest_group_first_then_fit():
    cands = [_c("a", "2026-11-20", "Risk", 0.5), _c("b", "2026-11-26", "PE", 0.6),
             _c("c", "2026-11-26", "PE", 0.8), _c("d", "2026-11-14", "Risk", 0.9)]
    v = inbox.inbox_view(cands, TODAY)
    assert [t for t, _ in v["groups"]] == ["PE", "Risk"]
    assert [c["id"] for c in v["groups"][0][1]] == ["c", "b"]
    assert [c["id"] for c in v["groups"][1][1]] == ["a", "d"]
    assert v["groups"][1][1][1]["days_left"] == 0
    assert (v["total"], v["shown"], v["expiring"], v["topics"]) == (4, 4, 1, ["PE", "Risk"])


def test_view_filters_leave_totals_alone():
    cands = [_c("a", "2026-11-20", "Risk", rec="keep"), _c("b", "2026-11-26", "PE", rec="maybe"),
             _c("c", "2026-11-14", "PE", rec=None)]
    v = inbox.inbox_view(cands, TODAY, recs={"keep", "none"})
    assert sorted(c["id"] for _, cs in v["groups"] for c in cs) == ["a", "c"]
    assert (v["total"], v["shown"], v["expiring"]) == (3, 2, 1)
    v = inbox.inbox_view(cands, TODAY, topic="PE")
    assert [t for t, _ in v["groups"]] == ["PE"] and v["shown"] == 2 and v["topics"] == ["PE", "Risk"]


def test_view_handles_missing_topic_fit_and_odd_recommendation():
    cands = [{"id": "x", "title": "T", "digest": "2026-11-27"},
             _c("y", "2026-11-27", rec="definitely")]
    v = inbox.inbox_view(cands, TODAY, recs={"none"})
    assert v["shown"] == 2 and "Unsorted" in v["topics"]
    assert inbox.inbox_view([], TODAY) == {"total": 0, "expiring": 0, "topics": [], "groups": [], "shown": 0, "top": [],
                                           "middle_groups": [], "low_groups": [], "tier_counts": {"top": 0, "middle": 0, "low": 0}}


def test_keep_message_levels_and_wording():
    base = {"id": "a", "title": "T", "zotero_key": "ZK1", "message": ""}
    level, text = inbox.keep_message({**base, "status": "kept", "pdf": "attached", "index": "updated"})
    assert level == "success" and "ZK1" in text and "PDF attached" in text
    level, text = inbox.keep_message({**base, "status": "kept", "pdf": "not_found", "index": "topic_missing"})
    assert level == "success" and "no PDF found" in text and "research-admin refresh" in text
    assert inbox.keep_message({**base, "status": "already_kept", "pdf": "skipped", "index": "skipped"})[0] == "info"
    assert inbox.keep_message({**base, "status": "already_owned", "pdf": "skipped", "index": "updated"})[0] == "info"
    level, text = inbox.keep_message({**base, "zotero_key": None, "status": "error", "pdf": "skipped",
                                      "index": "skipped", "message": "Zotero rejected the item: boom"})
    assert level == "error" and "boom" in text
    assert inbox.keep_message({**base, "zotero_key": None, "status": "unknown", "pdf": "skipped",
                               "index": "skipped", "message": "No candidate with that id."})[0] == "error"


def test_clean_title_strips_tags_and_entities():
    assert inbox.clean_title("Risk in S&amp;P <i>500</i>&nbsp;") == "Risk in S&P 500"
    assert inbox.clean_title(None) == ""


def test_view_shows_a_paper_listed_twice_only_once_keeping_the_later_copy():
    cands = [_c("a", "2026-11-27", title="from the run"), _c("b", "2026-11-27"),
             _c("a", "2026-11-27", title="sent in again")]
    v = inbox.inbox_view(cands, TODAY)
    cards = [c for _, cs in v["groups"] for c in cs]
    assert (v["total"], v["shown"]) == (2, 2)
    assert sorted(c["id"] for c in cards) == ["a", "b"]
    assert [c["title"] for c in cards if c["id"] == "a"] == ["sent in again"]


def test_safe_url_escapes_what_would_end_a_markdown_link():
    assert inbox.safe_url("https://x.org/Foo_(bar) baz") == "https://x.org/Foo_%28bar%29%20baz"
    assert inbox.safe_url("https://papers.ssrn.com/sol3/papers.cfm?abstract_id=7720819") == \
        "https://papers.ssrn.com/sol3/papers.cfm?abstract_id=7720819"
    assert inbox.safe_url(None) == ""


def test_selection_key_changes_when_the_shown_papers_change():
    assert inbox.selection_key(["a", "b"]) == inbox.selection_key(["b", "a"])
    assert inbox.selection_key(["a", "b"]) != inbox.selection_key(["a", "b", "c"])
    assert inbox.selection_key([]) != inbox.selection_key(["a"])


def test_safe_url_only_passes_web_links():
    assert inbox.safe_url("javascript:alert(1)") == ""
    assert inbox.safe_url("data:text/html,x") == ""
    assert inbox.safe_url("HTTP://x.org/a") == "HTTP://x.org/a"


def test_fit_that_is_text_or_missing_does_not_break_the_view():
    assert inbox.fit_of({"fit": "0.5"}) == 0.5 and inbox.fit_of({"fit": 0.61}) == 0.61
    assert inbox.fit_of({"fit": "n/a"}) is None and inbox.fit_of({}) is None
    cands = [_c("a", "2026-11-27", fit="0.4"), _c("b", "2026-11-27", fit=0.9), _c("c", "2026-11-27", fit=None)]
    v = inbox.inbox_view(cands, TODAY)
    assert [c["id"] for c in v["groups"][0][1]] == ["b", "a", "c"]


def test_consider_reports_each_outcome_in_one_line():
    def boom(ref):
        raise RuntimeError("timeout")

    def unknown(ref):
        raise LookupError("Nothing found for that reference.")

    assert inbox.consider("  ")[0] == "error"
    assert inbox.consider("10.1/x", lambda r: {"id": "a", "title": "New &amp; Good"}) == \
        ("success", "Added to today's inbox: New & Good")
    assert inbox.consider("10.1/x", lambda r: {"owned": True, "title": "Old", "zotero_key": "ZK"}) == \
        ("info", "Already in the library: Old (Zotero ZK)")
    assert inbox.consider("10.1/x", lambda r: {"owned": True, "title": "Old"}) == ("info", "Already in the library: Old")
    assert inbox.consider("10.1/x", unknown) == ("error", "Nothing found for that reference.")
    assert inbox.consider("10.1/x", boom) == ("error", "Could not look that reference up: RuntimeError: timeout")


def test_archive_marks_each_paper_with_what_happened_to_it():
    digest = {"date": "2026-11-25", "stats": {"new": 3},
              "candidates": [_c("a", "x", topic="Risk", fit=0.5), _c("b", "x", topic="PE", fit=0.9),
                             _c("c", "x", topic="Risk", fit=0.8)],
              "sent": [_c("d", "x", topic="PE", fit=0.1), _c("a", "x", topic="Risk", fit=0.5, title="sent again")]}
    ledger = {"a": {"status": "pending", "date": "2026-11-25T13:30:00+00:00", "digest": "2026-11-25"},
              "b": {"status": "kept", "date": "2026-11-26T18:00:00+00:00", "digest": "2026-11-25", "zotero_key": "ZK"},
              "c": {"status": "expired", "date": "2026-12-10T13:30:00+00:00", "digest": "2026-11-25"}}
    v = inbox.archive_view(digest, ledger, TODAY)
    assert v["date"] == "2026-11-25" and v["stats"] == {"new": 3}
    assert [c["id"] for c in v["cards"]] == ["b", "d", "c", "a"]
    by = {c["id"]: c for c in v["cards"]}
    assert (by["b"]["status"], by["b"]["decided_on"], by["b"]["zotero_key"]) == ("kept", "2026-11-26", "ZK")
    assert by["a"]["status"] == "pending" and by["a"]["title"] == "sent again" and by["a"]["days_left"] == 11
    assert by["c"]["status"] == "expired"
    assert (by["d"]["status"], by["d"]["decided_on"], by["d"]["zotero_key"]) == ("unknown", "", None)
    assert all(c["digest"] == "2026-11-25" for c in v["cards"])


def test_archive_copes_with_an_empty_day_and_an_empty_cache():
    assert inbox.archive_view({"date": "2026-11-28"}, {}, TODAY) == {"date": "2026-11-28", "stats": {}, "cards": []}
    days = {"2026-11-28": {"candidates": [], "sent": []}, "2026-11-27": {"candidates": []},
            "2026-11-26": {"candidates": [{"id": "x"}]}}
    assert inbox.first_nonempty(list(days), days.get) == "2026-11-26"
    assert inbox.first_nonempty(["2026-11-28", "2026-11-27"], days.get) == "2026-11-28"
    assert inbox.first_nonempty([], days.get) is None
    assert inbox.first_nonempty(["2026-11-20"], days.get) == "2026-11-20"   # the file is missing: load gives None


def test_status_caption_says_what_happened_and_when():
    assert inbox.status_caption({"status": "kept", "decided_on": "2026-11-05", "zotero_key": "ZK"}) == "Kept 5 Nov · Zotero ZK"
    assert inbox.status_caption({"status": "kept", "decided_on": "2026-11-25", "zotero_key": None}) == "Kept 25 Nov"
    assert inbox.status_caption({"status": "dismissed", "decided_on": "2026-11-25"}) == "Dismissed 25 Nov"
    assert inbox.status_caption({"status": "expired", "decided_on": ""}) == "Expired"
    assert inbox.status_caption({"status": "unknown", "decided_on": ""}) == "Not in the inbox record"
    assert inbox.status_caption({"status": "pending", "decided_on": "2026-11-25"}) == ""


def test_archive_dates_a_decision_by_the_local_day_not_the_utc_one():
    from datetime import timedelta, timezone
    digest = {"date": "2026-11-26", "candidates": [_c("a", "x")]}
    ledger = {"a": {"status": "kept", "date": "2026-11-29T06:14:22+00:00", "zotero_key": "ZK"}}   # 22:14 on the 28th, Pacific
    pacific = timezone(timedelta(hours=-8))
    assert inbox.archive_view(digest, ledger, TODAY, tz=pacific)["cards"][0]["decided_on"] == "2026-11-28"
    assert inbox.archive_view(digest, ledger, TODAY, tz=timezone.utc)["cards"][0]["decided_on"] == "2026-11-29"
    ledger["a"]["date"] = "not a date"
    assert inbox.archive_view(digest, ledger, TODAY, tz=pacific)["cards"][0]["decided_on"] == ""


# ── Tiers ────────────────────────────────────────────────────────────────────

TIER_DAY = date(2026, 12, 20)
TIER_CARDS = [
    {"id": "A", "title": "Top one", "topic": "Risk", "digest": "2026-12-19", "fit": 0.6, "recommendation": "keep",
     "venue": "The Journal of Portfolio Management"},
    {"id": "B", "title": "Middle one", "topic": "PE", "digest": "2026-12-18", "fit": 0.6, "recommendation": "keep"},
    {"id": "C", "title": "Low one", "topic": "Risk", "digest": "2026-12-17", "fit": 0.6},
]


def test_inbox_view_sorts_cards_into_tiers_and_loses_none():
    view = inbox.inbox_view(TIER_CARDS, TIER_DAY)
    assert [c["id"] for c in view["top"]] == ["A"]
    assert [c["id"] for _t, g in view["middle_groups"] for c in g] == ["B"]
    assert [c["id"] for _t, g in view["low_groups"] for c in g] == ["C"]
    assert view["tier_counts"] == {"top": 1, "middle": 1, "low": 1}
    assert sorted(c["id"] for _t, g in view["groups"] for c in g) == ["A", "B", "C"] and view["shown"] == 3
    assert view["top"][0]["interest"]["reasons"][0] == "Haiku: keep" and view["top"][0]["days_left"] == 13


def test_inbox_view_tier_filter_narrows_what_is_shown_but_not_the_counts():
    view = inbox.inbox_view(TIER_CARDS, TIER_DAY, tiers={"low"})
    assert view["top"] == [] and view["middle_groups"] == [] and view["shown"] == 1 and view["tier_counts"]["top"] == 1
    assert [c["id"] for _t, g in view["groups"] for c in g] == ["C"]


def test_inbox_view_with_no_top_picks_has_an_empty_top_list():
    view = inbox.inbox_view(TIER_CARDS[1:], TIER_DAY)
    assert view["top"] == [] and view["tier_counts"] == {"top": 0, "middle": 1, "low": 1}


def test_inbox_view_orders_top_picks_best_first():
    more = TIER_CARDS + [{"id": "D", "title": "Better", "topic": "Private Equity", "digest": "2026-12-10", "fit": 0.5,
                          "recommendation": "keep", "venue": "The Journal of Investing"}]
    assert [c["id"] for c in inbox.inbox_view(more, TIER_DAY)["top"]] == ["D", "A"]


def test_inbox_view_uses_the_history_it_is_given():
    decided = ([{"vector": [1, 0], "kept": True, "bulk": False, "decided": "2026-12-01"}] * 12
               + [{"vector": [0, 1], "kept": False, "bulk": False, "decided": "2026-12-01"}] * 12)
    bare = [{"id": "V", "title": "Bare", "topic": "T", "digest": "2026-12-19", "vector": [1, 0]}]
    assert inbox.inbox_view(bare, TIER_DAY)["tier_counts"] == {"top": 0, "middle": 0, "low": 1}
    assert inbox.inbox_view(bare, TIER_DAY, decided=decided)["tier_counts"] == {"top": 0, "middle": 1, "low": 0}
