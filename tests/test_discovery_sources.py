"""Tests for discovery sources: arXiv, SSRN and OpenAlex parsing and fetching."""
import json
from pathlib import Path

import pytest

from research_library.discovery import sources

FIX = Path(__file__).parent / "fixtures"


# ── Parsers ───────────────────────────────────────────────────────────────────

def test_last_first():
    assert sources.last_first("Jane Q. Doe") == "Doe, Jane Q."
    assert sources.last_first("Plato") == "Plato"
    assert sources.last_first(" Doe, Jane ") == "Doe, Jane"


def test_parse_arxiv_atom():
    cands = sources.parse_arxiv_atom((FIX / "arxiv_sample.xml").read_text(encoding="utf-8"))
    assert len(cands) == 2
    c = cands[0]
    assert c["source"] == "arxiv" and c["arxiv_id"] == "2610.22144"
    assert c["doi"] == "10.48550/arXiv.2610.22144" and c["pdf_url"] == "https://arxiv.org/pdf/2610.22144v1"
    assert c["authors"] == ["Lovelace, Ada", "Babbage, Charles"]
    assert c["published"] == "2026-10-15" and c["year"] == "2026" and c["venue"] == "arXiv q-fin.PM"
    assert "  " not in c["title"] and "\n" not in c["title"]
    assert cands[1]["doi"] == "10.1000/abc"


def test_parse_ssrn_page_skips_bad_dates():
    cands = sources.parse_ssrn_page(json.loads((FIX / "ssrn_sample.json").read_text(encoding="utf-8")))
    assert [c["ssrn_id"] for c in cands] == ["7620718", "7619999"]
    c = cands[0]
    assert c["source"] == "ssrn" and c["published"] == "2026-10-16" and c["year"] == "2026"
    assert c["abstract"] == "" and c["venue"] == "SSRN" and c["extra"]["pages"] == 52 and c["extra"]["downloads"] == 11
    assert c["authors"][0].count(",") == 1


def test_openalex_abstract_and_work():
    assert sources.rebuild_abstract({"We": [0], "study": [1], "it.": [2]}) == "We study it."
    assert sources.rebuild_abstract(None) == ""
    works = json.loads((FIX / "openalex_sample.json").read_text(encoding="utf-8"))["results"]
    a, b = (sources.parse_openalex_work(w) for w in works)
    assert a["source"] == "openalex" and a["doi"] == "10.2139/ssrn.1234"
    assert a["abstract"] == "We study private equity cash flows." and a["venue"] == "SSRN Electronic Journal"
    assert a["pdf_url"].startswith("http") and len(a["authors"]) == 2 and "," in a["authors"][0]
    assert b["arxiv_id"] == "2610.00002" and b["abstract"] == ""


# ── Fetching, merging, owned check ────────────────────────────────────────────

from datetime import date, datetime  # noqa: E402


def _fake_http(monkeypatch, routes):
    calls = []

    def fake(url, headers=None, timeout=30):
        calls.append(url)
        for prefix, body in routes.items():
            if url.startswith(prefix):
                return body if isinstance(body, bytes) else body.encode("utf-8")
        raise AssertionError(f"unexpected url {url}")

    monkeypatch.setattr(sources, "_http_get", fake)
    return calls


def test_fetch_arxiv_builds_firehose_and_topic_queries(monkeypatch):
    calls = _fake_http(monkeypatch, {"https://export.arxiv.org/api/query": (FIX / "arxiv_sample.xml").read_text(encoding="utf-8")})
    out = sources.fetch_arxiv(datetime(2026, 10, 14, 6, 30), datetime(2026, 10, 16, 6, 30),
                              {"PE": ["private equity", "buyout returns"]}, pause=0, sleep=lambda s: None)
    assert len(calls) == 2
    assert "cat:q-fin.*" in calls[0] and "submittedDate" in calls[0]
    # arXiv lists a paper a day or more after it is submitted (longer over a weekend), so the
    # search starts 4 days before the window; papers already shown are dropped later.
    lo, hi = (sources._arxiv_stamp(d) for d in (datetime(2026, 10, 10, 6, 30), datetime(2026, 10, 16, 6, 30)))
    assert all(f"[{lo}+TO+{hi}]" in c for c in calls)
    assert "all:%22private+equity%22" in calls[1] or 'all:"private equity"' in calls[1]
    assert len(out) == 4  # both fixture entries, twice; merge happens later


def test_arxiv_times_are_sent_in_gmt():
    from datetime import timedelta, timezone
    pacific = timezone(timedelta(hours=-8))
    assert sources._arxiv_stamp(datetime(2026, 10, 14, 6, 30, tzinfo=pacific)) == "202610141430"
    # a time with no zone is this machine's local time
    local = datetime(2026, 10, 14, 6, 30)
    assert sources._arxiv_stamp(local) == local.astimezone(timezone.utc).strftime("%Y%m%d%H%M")


def test_fetch_arxiv_keeps_the_main_search_when_a_topic_search_is_refused(monkeypatch):
    body = (FIX / "arxiv_sample.xml").read_text(encoding="utf-8").encode("utf-8")
    asked = []

    def refuse_topics(url, headers=None, timeout=30):
        asked.append(url)
        if "all:" in url:
            raise RuntimeError("429 Too Many Requests")
        return body

    monkeypatch.setattr(sources, "_http_get", refuse_topics)
    said = []
    out = sources.fetch_arxiv(datetime(2026, 10, 14), datetime(2026, 10, 16), {"PE": ["buyouts"], "RE": ["farmland"]},
                              pause=0, sleep=lambda s: None, progress=said.append)
    assert len(out) == 2                                  # the q-fin papers survive
    assert sum("all:" in u for u in asked) == sources.ARXIV_ATTEMPTS  # the first topic is retried, the second not tried
    assert len(said) == 1 and "429" in said[0] and "1 of 2" not in said[0] and "0 of 2" in said[0]


def test_fetch_arxiv_waits_long_enough_for_a_rate_limit_to_clear(monkeypatch):
    def refuse(url, headers=None, timeout=30):
        raise RuntimeError("429 Too Many Requests")

    monkeypatch.setattr(sources, "_http_get", refuse)
    waits = []
    try:
        sources.fetch_arxiv(datetime(2026, 10, 14), datetime(2026, 10, 16), {}, pause=3, sleep=waits.append)
    except RuntimeError:
        pass
    else:
        raise AssertionError("a refused main search must raise")
    assert waits == [30, 90]


def test_fetch_ssrn_pages_until_window_edge(monkeypatch):
    page = (FIX / "ssrn_sample.json").read_text(encoding="utf-8")
    calls = _fake_http(monkeypatch, {"https://api.ssrn.com/content/v1/bindings/203/papers": page})
    out = sources.fetch_ssrn([203], since=date(2026, 10, 10), sleep=lambda s: None)
    assert len(calls) == 1 and "index=0" in calls[0] and "count=200" in calls[0]
    assert [c["ssrn_id"] for c in out] == ["7620718"]


def test_fetch_openalex_query_shape(monkeypatch):
    calls = _fake_http(monkeypatch, {"https://api.openalex.org/works": (FIX / "openalex_sample.json").read_text(encoding="utf-8")})
    out = sources.fetch_openalex({"PE": ["private equity"]}, since=date(2026, 10, 14), mailto="me@example.org")
    assert len(out) == 2 and "mailto=me%40example.org" in calls[0]
    assert "from_publication_date%3A2026-10-14" in calls[0] and "title_and_abstract.search" in calls[0]


def test_merge_and_drop_owned():
    a = {"source": "arxiv", "title": "Deep Hedging", "doi": "10.1/x", "abstract": "", "arxiv_id": "1", "ssrn_id": "",
         "authors": [], "year": "", "published": "", "url": "", "pdf_url": "u", "venue": "", "extra": {}}
    b = {**a, "source": "openalex", "abstract": "Full abstract", "pdf_url": ""}
    c = {**a, "doi": "", "arxiv_id": "", "ssrn_id": "9", "title": "Deep Hedging!"}
    d = {**a, "doi": "10.9/owned", "arxiv_id": "", "title": "Owned Paper"}
    merged = sources.merge_candidates([a, b, c, d])
    assert len(merged) == 2
    kept = next(m for m in merged if m["doi"] == "10.1/x")
    assert kept["abstract"] == "Full abstract" and kept["pdf_url"] == "u"
    index = {"categories": {"T": {"papers": [{"key": "K1", "title": "Owned paper", "doi": ""}]}}}
    out = sources.drop_owned(merged, index, ledger={})
    assert [m["doi"] for m in out] == ["10.1/x"]
    assert sources.drop_owned(out, {"categories": {}}, ledger={out[0]["id"]: {"status": "dismissed"}}) == []


def test_drop_owned_drops_a_paper_already_seen_under_another_id():
    # SSRN re-posts a paper under a new id (seen 3 and 4 Dec 2026): the ids differ, the title does not.
    again = {"id": "newid", "source": "ssrn", "title": "Topological Reduction: and Quadratic Replication",
             "doi": "10.2139/ssrn.7744858", "ssrn_id": "7744858"}
    other = {"id": "other", "source": "ssrn", "title": "A Different Paper", "doi": "10.2139/ssrn.1", "ssrn_id": "1"}
    ledger = {"oldid": {"status": "pending", "title": "Topological reduction and quadratic replication"},
              "blank": {"status": "dismissed", "title": ""}}
    assert sources.drop_owned([again, other], {"categories": {}}, ledger) == [other]


def test_drop_owned_matches_a_library_title_across_a_hyphen():
    # The library has "Self-Driving"; a source spells it "Self Driving". One paper.
    cand = {"id": "c1", "source": "ssrn", "title": "Toward a Self Driving Portfolio", "doi": ""}
    other = {"id": "c2", "source": "ssrn", "title": "Toward a Self-Funding Portfolio", "doi": ""}
    index = {"categories": {"T": {"papers": [{"key": "K1", "title": "Toward a Self-Driving Portfolio", "doi": ""}]}}}
    assert sources.drop_owned([cand, other], index, ledger={}) == [other]


def test_drop_owned_matches_a_seen_title_across_a_hyphen():
    cand = {"id": "newid", "source": "ssrn", "title": "Toward a Self Driving Portfolio", "doi": ""}
    ledger = {"oldid": {"status": "dismissed", "title": "Toward a Self-Driving Portfolio"}}
    assert sources.drop_owned([cand], {"categories": {}}, ledger) == []


def test_drop_owned_keeps_long_titles_that_differ_only_at_the_end():
    cand = {"id": "c1", "source": "ssrn", "doi": "",
            "title": "Demystifying Illiquid Assets: Expected Returns for Private Real Estate"}
    index = {"categories": {"T": {"papers": [
        {"key": "K1", "doi": "10.1/pe", "title": "Demystifying Illiquid Assets: Expected Returns for Private Equity"}]}}}
    assert sources.drop_owned([cand], index, ledger={}) == [cand]


def test_merge_folds_the_same_paper_across_a_hyphen():
    # arXiv spells it "Self-Driving", SSRN "Self Driving": no shared id, one paper.
    a = {"source": "arxiv", "title": "Toward a Self-Driving Portfolio", "doi": "", "arxiv_id": "1", "ssrn_id": "",
         "abstract": "", "extra": {}}
    b = {"source": "ssrn", "title": "Toward a Self Driving Portfolio", "doi": "", "arxiv_id": "", "ssrn_id": "9",
         "abstract": "Full abstract", "extra": {}}
    merged = sources.merge_candidates([a, b])
    assert len(merged) == 1 and merged[0]["abstract"] == "Full abstract" and merged[0]["arxiv_id"] == "1"


def test_merge_keeps_long_titles_that_differ_only_at_the_end():
    a = {"source": "ssrn", "title": "Demystifying Illiquid Assets: Expected Returns for Private Equity",
         "doi": "", "arxiv_id": "", "ssrn_id": "1", "abstract": "", "extra": {}}
    b = {**a, "ssrn_id": "2", "title": "Demystifying Illiquid Assets: Expected Returns for Private Real Estate"}
    assert len(sources.merge_candidates([a, b])) == 2


def test_fetch_arxiv_retries_once_after_a_failed_request(monkeypatch):
    attempts = []
    body = (FIX / "arxiv_sample.xml").read_text(encoding="utf-8").encode("utf-8")

    def flaky(url, headers=None, timeout=30):
        attempts.append(url)
        if len(attempts) == 1:
            raise TimeoutError("read timed out")
        return body

    monkeypatch.setattr(sources, "_http_get", flaky)
    waits = []
    out = sources.fetch_arxiv(datetime(2026, 10, 14), datetime(2026, 10, 16), {}, pause=3, sleep=waits.append)
    assert len(out) == 2 and len(attempts) == 2 and attempts[0].startswith("https://")
    assert waits and waits[0] >= 3


def _work(title, venue, doi="10.3905/jpm.2026.1.001", abstract=True):
    return {"doi": f"https://doi.org/{doi}", "title": title, "publication_date": "2026-11-26",
            "primary_location": {"landing_page_url": f"https://doi.org/{doi}", "source": {"display_name": venue}},
            "authorships": [{"author": {"display_name": "Ada Lovelace"}}],
            "abstract_inverted_index": {"Breadth": [0], "tested": [1]} if abstract else None, "open_access": {}}


def _refused_then(body, refusals):
    attempts = []

    def flaky(url, headers=None, timeout=30):
        attempts.append(url)
        if len(attempts) <= refusals:
            raise OSError("429 Client Error: Too Many Requests")
        return body

    return attempts, flaky


def test_fetch_openalex_waits_and_asks_once_more_after_a_refusal(monkeypatch):
    attempts, flaky = _refused_then((FIX / "openalex_sample.json").read_text(encoding="utf-8"), refusals=1)
    monkeypatch.setattr(sources, "_http_get", flaky)
    waits = []
    out = sources.fetch_openalex({"PE": ["private equity"]}, since=date(2026, 10, 14), mailto="me@example.org",
                                 sleep=waits.append)
    assert len(out) == 2 and len(attempts) == 2 and attempts[0] == attempts[1]
    assert waits == [sources.OPENALEX_RETRY_WAIT]


def test_fetch_openalex_gives_up_after_the_second_refusal(monkeypatch):
    attempts, flaky = _refused_then("{}", refusals=99)
    monkeypatch.setattr(sources, "_http_get", flaky)
    waits = []
    with pytest.raises(OSError):
        sources.fetch_openalex({"PE": ["private equity"], "RE": ["real estate"]}, since=date(2026, 10, 14),
                               mailto="me@example.org", sleep=waits.append)
    assert len(attempts) == 2 and len(waits) == 1


def test_fetch_journals_waits_and_asks_once_more_after_a_refusal(monkeypatch):
    attempts, flaky = _refused_then(json.dumps({"results": [_work("Breadth", "The Journal of Portfolio Management")],
                                                "meta": {"next_cursor": None}}), refusals=1)
    monkeypatch.setattr(sources, "_http_get", flaky)
    waits = []
    out = sources.fetch_journals(["10.3905"], since=date(2026, 11, 28), mailto="me@example.org", sleep=waits.append)
    assert len(out) == 1 and len(attempts) == 2 and waits == [sources.OPENALEX_RETRY_WAIT]


def test_merge_counts_what_it_folds_and_what_only_the_looser_title_caught():
    blank = {"doi": "", "arxiv_id": "", "ssrn_id": "", "abstract": "", "extra": {}}
    cands = [{**blank, "source": "arxiv", "title": "Toward a Self-Driving Portfolio", "arxiv_id": "1"},
             {**blank, "source": "ssrn", "title": "Toward a Self Driving Portfolio", "ssrn_id": "9"},
             {**blank, "source": "arxiv", "title": "Deep Hedging", "arxiv_id": "2"},
             {**blank, "source": "ssrn", "title": "Deep Hedging!", "ssrn_id": "8"}]
    counts = {}
    assert len(sources.merge_candidates(cands, counts)) == 2
    assert counts == {"folded": 2, "folded_loose": 1}


def test_drop_owned_counts_each_reason_and_what_only_the_looser_title_caught():
    index = {"categories": {"T": {"papers": [{"key": "K1", "title": "Held By Doi", "doi": "10.1/held"},
                                             {"key": "K2", "title": "Held by Title", "doi": ""},
                                             {"key": "K3", "title": "Toward a Self-Driving Portfolio", "doi": ""}]}}}
    ledger = {"seenid": {"status": "dismissed", "title": "Seen by Id"},
              "old1": {"status": "pending", "title": "Seen by Title"},
              "old2": {"status": "pending", "title": "A Risk-Parity Primer"}}
    cands = [{"id": "a", "title": "Something Else", "doi": "10.1/HELD"},
             {"id": "b", "title": "Held by title!", "doi": ""},
             {"id": "c", "title": "Toward a Self Driving Portfolio", "doi": ""},
             {"id": "seenid", "title": "Renamed Since", "doi": ""},
             {"id": "e", "title": "Seen by Title", "doi": ""},
             {"id": "f", "title": "A Risk Parity Primer", "doi": ""},
             {"id": "g", "title": "Brand New", "doi": ""}]
    counts = {}
    assert [c["id"] for c in sources.drop_owned(cands, index, ledger, counts)] == ["g"]
    assert counts == {"held": 3, "held_loose": 1, "seen": 3, "seen_loose": 1}


def test_fetch_journals_asks_for_the_publisher_prefix_with_a_look_back_for_indexing_lag(monkeypatch):
    body = json.dumps({"results": [_work("Phantom Diversification", "The Journal of Portfolio Management")]})
    calls = _fake_http(monkeypatch, {"https://api.openalex.org/works": body})
    out = sources.fetch_journals(["10.3905"], since=date(2026, 11, 28), mailto="me@example.org")
    assert "doi_starts_with%3A10.3905" in calls[0] and "mailto=me%40example.org" in calls[0]
    # OpenAlex lists these a day or two after they are published; without a look-back they are missed.
    assert "from_publication_date%3A2026-11-25" in calls[0]
    assert [c["title"] for c in out] == ["Phantom Diversification"]
    assert out[0]["venue"] == "The Journal of Portfolio Management" and out[0]["doi"] == "10.3905/jpm.2026.1.001"
    assert out[0]["abstract"] == "Breadth tested" and out[0]["source"] == "openalex"


def test_fetch_journals_leaves_out_practical_applications_digests(monkeypatch):
    body = json.dumps({"results": [_work("Real Paper", "The Journal of Fixed Income", doi="10.3905/jfi.1"),
                                   _work("Practical Applications of Real Paper", "Practical Applications", doi="10.3905/pa.1")]})
    _fake_http(monkeypatch, {"https://api.openalex.org/works": body})
    out = sources.fetch_journals(["10.3905"], since=date(2026, 11, 28), mailto="me@example.org")
    assert [c["title"] for c in out] == ["Real Paper"]


def test_fetch_journals_reads_every_page_and_every_prefix(monkeypatch):
    seen = []

    def fake(url, headers=None, timeout=30):
        seen.append(url)
        page2 = "cursor=abc" in url
        works = [_work("Second page", "The Journal of Investing", doi="10.3905/joi.2")] if page2 else \
                [_work("First page", "The Journal of Investing", doi="10.3905/joi.1")]
        nxt = None if page2 or "10.9999" in url else "abc"
        return json.dumps({"meta": {"next_cursor": nxt}, "results": works}).encode("utf-8")

    monkeypatch.setattr(sources, "_http_get", fake)
    out = sources.fetch_journals(["10.3905", "10.9999"], since=date(2026, 11, 28), mailto="me@example.org")
    assert len(seen) == 3 and [c["title"] for c in out] == ["First page", "Second page", "First page"]


def test_fetch_journals_with_no_prefixes_asks_nothing(monkeypatch):
    calls = _fake_http(monkeypatch, {})
    assert sources.fetch_journals([], since=date(2026, 11, 28), mailto="me@example.org") == [] and calls == []


def _ssrn(sid, abstract=""):
    c = sources._blank_candidate("ssrn")
    c.update(ssrn_id=sid, title=f"Paper {sid}", abstract=abstract)
    return c


def test_ssrn_papers_get_their_abstract_and_doi_from_crossref_in_one_request(monkeypatch):
    asked = []

    def get(url, headers=None, timeout=30):
        asked.append(url)
        return json.dumps({"message": {"items": [
            {"DOI": "10.2139/SSRN.111", "abstract": "<jats:p>Funds  beat <jats:italic>the</jats:italic> index.</jats:p>"},
            {"DOI": "10.2139/ssrn.222"}]}}).encode()

    monkeypatch.setattr(sources, "_http_get", get)
    arxiv = sources._blank_candidate("arxiv")
    cands = [_ssrn("111"), _ssrn("222"), _ssrn("333"), _ssrn("444", abstract="already here"), arxiv]
    assert sources.fill_ssrn_abstracts(cands, mailto="me@example.org") == 1
    assert cands[0]["abstract"] == "Funds beat the index." and cands[0]["doi"] == "10.2139/ssrn.111"
    assert cands[1]["abstract"] == "" and cands[2]["abstract"] == "" and cands[2]["doi"] == ""
    assert cands[3]["abstract"] == "already here"
    assert len(asked) == 1 and "ssrn.111" in asked[0] and "ssrn.333" in asked[0] and "ssrn.444" not in asked[0]
    assert "mailto=me%40example.org" in asked[0]


def test_a_crossref_failure_leaves_the_papers_as_they_were_and_later_batches_still_run(monkeypatch):
    calls = []

    def get(url, headers=None, timeout=30):
        calls.append(url)
        if len(calls) == 1:
            raise OSError("crossref is down")
        return json.dumps({"message": {"items": [{"DOI": "10.2139/ssrn.3", "abstract": "Found."}]}}).encode()

    monkeypatch.setattr(sources, "_http_get", get)
    cands = [_ssrn("1"), _ssrn("2"), _ssrn("3")]
    assert sources.fill_ssrn_abstracts(cands, mailto="", batch=2) == 1
    assert len(calls) == 2 and cands[0]["abstract"] == "" and cands[2]["abstract"] == "Found."


def test_no_ssrn_papers_means_no_request(monkeypatch):
    monkeypatch.setattr(sources, "_http_get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no call expected")))
    assert sources.fill_ssrn_abstracts([sources._blank_candidate("arxiv")], mailto="") == 0
