"""Tests for the abstract backfill: matching, the published record, the PDF step, plan and apply.

No network, no Zotero and no model: lookups go through a fake `get`, Haiku through a fake client.
"""
import json
import logging
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest

from research_library import abstracts, cli

LOG = logging.getLogger("t")
LONG = ("We study how hedge fund returns change across market regimes and find that exposures to equity and "
        "credit risk rise sharply in stressed periods, which reduces the diversification that investors expect. ")
ABSTRACT = LONG + "The effect is strongest for funds of funds."


def _paper(key="AAAA1111", title="Hedge fund returns across market regimes and cycles", authors=("Doe, Jane",),
           year="2012", abstract="", doi="", url="", item_type="journalArticle"):
    return {"key": key, "title": title, "authors": list(authors), "year": year, "abstract": abstract,
            "doi": doi, "url": url, "item_type": item_type}


def _work(title="Hedge fund returns across market regimes and cycles", family="Doe", year=2012,
          doi="10.1000/hf.1", abstract=f"<jats:title>Abstract</jats:title><jats:p>{ABSTRACT}</jats:p>"):
    return {"DOI": doi, "title": [title], "author": [{"family": family, "given": "J."}],
            "issued": {"date-parts": [[year]]}, "abstract": abstract}


def _get(by_doi=None, search=None, openalex=None, calls=None):
    """A fake `get`: Crossref by DOI, Crossref title search, OpenAlex by DOI. Unknown DOIs raise."""
    by_doi, search, openalex = by_doi or {}, search or [], openalex or {}

    def get(url):
        if calls is not None:
            calls.append(url)
        parsed = urlparse(url)
        if parsed.netloc == "api.openalex.org":
            doi = parsed.path.split("doi.org/", 1)[1]
            inverted: dict[str, list[int]] = {}
            for i, word in enumerate(openalex[doi].split()):
                inverted.setdefault(word, []).append(i)
            return json.dumps({"abstract_inverted_index": inverted}).encode()
        if parsed.path == "/works":
            return json.dumps({"message": {"items": search}}).encode()
        return json.dumps({"message": by_doi[parsed.path.removeprefix("/works/").lower()]}).encode()

    return get


def _client(payloads, sent=None):
    """A fake Anthropic client that answers each call with the next payload."""
    queue = list(payloads)

    def create(**kw):
        if sent is not None:
            sent.append(kw)
        return SimpleNamespace(content=[SimpleNamespace(type="thinking", thinking="", signature="s"),
                                        SimpleNamespace(type="text", text=json.dumps(queue.pop(0)))],
                               stop_reason="end_turn", stop_details=None)

    return SimpleNamespace(messages=SimpleNamespace(create=create))


# ── Matching ──────────────────────────────────────────────────────────────────

def test_title_words_drops_tags_accents_and_punctuation():
    assert abstracts.title_words("Qualitative Hedge-Fund Characteristics: <i>Changes Over Time</i> &amp; Café") == \
        ["qualitative", "hedge", "fund", "characteristics", "changes", "over", "time", "cafe"]
    assert abstracts.surnames(["Heinen, Andréas", "Bank of America", ""]) == {"heinen", "america"}


def test_same_paper_needs_a_shared_surname_when_both_list_authors():
    paper = _paper(authors=("Alfonso, Ana", "Valdesogo, Alberto"))
    assert abstracts.same_paper(paper, {"title": paper["title"], "authors": ["Heinen, A.", "Valdesogo, A."], "year": "2012"})
    assert not abstracts.same_paper(paper, {"title": paper["title"], "authors": ["Smith, B."], "year": "2012"})
    assert not abstracts.same_paper(paper, {"title": "Hedge fund returns", "authors": ["Valdesogo, A."], "year": "2012"})


def test_same_paper_without_authors_needs_a_long_title_and_close_years():
    cand = {"title": "Hedge fund returns across market regimes and cycles", "authors": ["Doe, J."], "year": "2014"}
    assert abstracts.same_paper(_paper(authors=()), cand)
    assert abstracts.same_paper(_paper(authors=(), year=""), cand)
    assert not abstracts.same_paper(_paper(authors=(), year="2001"), cand)
    short = {"title": "Risk Parity", "authors": ["Doe, J."], "year": "2012"}
    assert not abstracts.same_paper(_paper(title="Risk Parity", authors=()), short)
    assert abstracts.same_paper(_paper(title="Risk Parity"), short)


def test_same_paper_accepts_a_cut_off_subtitle_only_with_authors():
    cand = {"title": "Hedge fund returns across market regimes and cycles: evidence from funds of funds",
            "authors": ["Doe, J."], "year": "2012"}
    assert abstracts.same_paper(_paper(), cand)
    assert not abstracts.same_paper(_paper(authors=()), cand)
    assert not abstracts.same_paper(_paper(title="Hedge fund returns"), cand)  # too short to be a cut-off title


def test_clean_abstract_strips_the_label_and_rejects_stubs():
    assert abstracts.clean_abstract(f"<p>Abstract  {ABSTRACT}</p>") == ABSTRACT
    assert abstracts.clean_abstract(f"SUMMARY: {ABSTRACT}") == ABSTRACT
    kept = "Summary statistics show " + ABSTRACT
    assert abstracts.clean_abstract(kept) == kept  # "Summary" is the first word here, not a label
    assert abstracts.clean_abstract("Abstract not available.") == ""


def test_clean_abstract_drops_topic_tags_and_copyright_and_refuses_author_notes():
    assert abstracts.clean_abstract(f"{ABSTRACT} TOPICS:Currency, portfolio construction, wealth management") == ABSTRACT
    assert abstracts.clean_abstract(f"{ABSTRACT} Copyright © 2016 John Wiley & Sons, Ltd.") == ABSTRACT
    bio = ("1. Bob Jones 1. is Chairman and CIO of System Two Advisors and Chairman of Arwen Advisors in Summit, New Jersey. "
           "(bob{at}example.com) TOPICS: Behavioral finance. " + LONG)
    assert abstracts.clean_abstract(bio) == ""
    reprint = ("Frank J. Fabozzi, Editor. To order reprints of this article, please contact the publisher at the address "
               "given on the journal's website, quoting the volume and the issue number of the article that you need.")
    assert abstracts.clean_abstract(reprint) == ""


# ── The published record ──────────────────────────────────────────────────────

def test_find_published_by_doi_takes_crossref_and_proposes_no_doi():
    calls = []
    out = abstracts.find_published(_paper(doi="https://doi.org/10.1000/HF.1"), "me@x.org",
                                   _get(by_doi={"10.1000/hf.1": _work()}, calls=calls))
    assert out == {"abstract": ABSTRACT, "doi": "", "source": "crossref", "flag": "", "note": ""}
    assert len(calls) == 1 and "mailto=me%40x.org" in calls[0]


def test_find_published_asks_openalex_when_crossref_has_no_abstract():
    get = _get(by_doi={"10.1000/hf.1": _work(abstract="")}, openalex={"10.1000/hf.1": ABSTRACT})
    out = abstracts.find_published(_paper(doi="10.1000/hf.1"), get=get)
    assert (out["abstract"], out["source"]) == (ABSTRACT, "openalex")


def test_find_published_flags_a_doi_that_leads_to_another_title_and_takes_nothing():
    calls = []
    get = _get(by_doi={"10.1000/hf.1": _work(title="A Survey on Uncertainty Quantification of Large Language Models")},
               search=[_work()], calls=calls)
    out = abstracts.find_published(_paper(doi="10.1000/hf.1"), get=get)
    assert out["abstract"] == "" and out["doi"] == "" and "different title" in out["flag"]
    assert len(calls) == 1, "a record with a wrong DOI is not searched by title: it needs a person"


def test_find_published_uses_the_ssrn_id_in_the_url():
    get = _get(by_doi={"10.2139/ssrn.2081838": _work(doi="10.2139/ssrn.2081838")})
    out = abstracts.find_published(_paper(url="https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2081838"), get=get)
    assert out == {"abstract": ABSTRACT, "doi": "10.2139/ssrn.2081838", "source": "crossref", "flag": "", "note": ""}


def test_find_published_by_title_takes_only_the_matching_record():
    calls = []
    wrong = _work(title="Hedge fund returns across market regimes and cycles", family="Smith", doi="10.1000/other")
    get = _get(search=[wrong, _work(abstract=""), _work(doi="10.1000/hf.2")], calls=calls)
    out = abstracts.find_published(_paper(), get=get)
    # the first matching record gives the DOI; the abstract comes from whichever matching record has one
    assert (out["abstract"], out["doi"], out["source"]) == (ABSTRACT, "10.1000/hf.1", "crossref")
    query = parse_qs(urlparse(calls[0]).query)
    assert query["query.author"] == ["doe"] and query["rows"] == ["5"]


def test_find_published_gives_the_journal_doi_and_the_working_papers_abstract():
    """Zotero holds the 2018 journal article; Crossref lists the 2016 SSRN copy first, and only it has an abstract."""
    ssrn = _work(doi="10.2139/ssrn.2840729", year=2016)
    journal = _work(doi="10.3905/jpm.2018.44.2.089", year=2018, abstract="")
    out = abstracts.find_published(_paper(year="2018"), get=_get(search=[ssrn, journal]))
    assert (out["doi"], out["abstract"], out["source"]) == ("10.3905/jpm.2018.44.2.089", ABSTRACT, "crossref")
    undated = abstracts.find_published(_paper(year=""), get=_get(search=[ssrn, journal]))
    assert undated["doi"] == "10.3905/jpm.2018.44.2.089", "with no year to go on, the journal version is the record"
    preprint = abstracts.find_published(_paper(year="2016"), get=_get(search=[journal, ssrn]))
    assert preprint["doi"] == "10.2139/ssrn.2840729"


def test_find_published_keeps_the_doi_when_no_abstract_exists_anywhere():
    get = _get(search=[_work(abstract="")], openalex={"10.1000/hf.1": ""})
    assert abstracts.find_published(_paper(), get=get) == {"abstract": "", "doi": "10.1000/hf.1", "source": "", "flag": "", "note": ""}
    assert abstracts.find_published(_paper(), get=_get(search=[])) == {"abstract": "", "doi": "", "source": "", "flag": "", "note": ""}


class _Busy(Exception):
    """An HTTP error the way requests raises it: the status and headers ride on `.response`."""
    def __init__(self, status, headers=None):
        super().__init__(f"{status}")
        self.response = SimpleNamespace(status_code=status, headers=headers or {})


def test_crossref_subtitles_count_as_part_of_the_title():
    paper = _paper(title="Commercial Real Estate: New Paradigm or Old Story?", authors=())
    work = dict(_work(title="Commercial Real Estate", doi="10.3905/jpm.2007.698903"), subtitle=["New Paradigm or Old Story?"])
    by_title = abstracts.find_published(paper, get=_get(search=[work]))
    assert (by_title["abstract"], by_title["doi"]) == (ABSTRACT, "10.3905/jpm.2007.698903")
    by_doi = abstracts.find_published(dict(paper, doi="10.3905/jpm.2007.698903"), get=_get(by_doi={"10.3905/jpm.2007.698903": work}))
    assert by_doi["abstract"] == ABSTRACT and by_doi["flag"] == ""


def test_a_doi_on_the_record_is_trusted_when_the_titles_agree():
    """A short title with no shared author would not pass a title search, but this DOI is the record's own."""
    paper = _paper(title="Finding Groups in Data", authors=("Unknown, A.",), doi="10.1002/9780470316801")
    work = _work(title="Finding Groups in Data", family="Kaufman", doi="10.1002/9780470316801")
    out = abstracts.find_published(paper, get=_get(by_doi={"10.1002/9780470316801": work}))
    assert out["abstract"] == ABSTRACT and out["flag"] == ""


def test_a_doi_record_with_no_title_is_neither_used_nor_flagged():
    calls = []
    get = _get(by_doi={"10.1787/x": _work(title="")}, search=[_work()], calls=calls)
    out = abstracts.find_published(_paper(doi="10.1787/x"), get=get)
    assert out["flag"] == "" and out["abstract"] == ABSTRACT and len(calls) == 2  # went on to the title search


def test_a_busy_service_is_asked_again_and_a_missing_page_is_not():
    waits, attempts = [], []

    def get(url):
        attempts.append(url)
        if len(attempts) == 1:
            raise _Busy(429, {"Retry-After": "3"})
        if len(attempts) == 2:
            raise _Busy(503)
        return json.dumps({"message": {"items": [_work()]}}).encode()

    out = abstracts.find_published(_paper(), get=get, sleep=waits.append)
    assert out["abstract"] == ABSTRACT and len(attempts) == 3 and waits == [3.0, 4.0]

    def gone(url):
        attempts.append(url)
        raise _Busy(404)

    attempts.clear()
    with pytest.raises(_Busy):
        abstracts.find_published(_paper(), get=gone, sleep=waits.append)
    assert len(attempts) == 1


def test_openalex_not_answering_is_noted_but_not_knowing_the_paper_is_not():
    def get_with(openalex_status):
        def get(url):
            if urlparse(url).netloc == "api.openalex.org":
                raise _Busy(openalex_status)
            return json.dumps({"message": {"items": [_work(abstract="")]}}).encode()
        return get

    down = abstracts.find_published(_paper(), get=get_with(500), sleep=lambda s: None)
    assert down["abstract"] == "" and down["doi"] == "10.1000/hf.1" and "OpenAlex did not answer" in down["note"]
    assert abstracts.find_published(_paper(), get=get_with(404), sleep=lambda s: None)["note"] == ""
    plan = abstracts.build_plan([_paper()], {}, get=get_with(500), sleep=lambda s: None)
    assert plan["openalex_unanswered"] == 1 and abstracts.plan_counts(plan)["openalex_unanswered"] == 1


# ── The PDF ───────────────────────────────────────────────────────────────────

OPENING = ("The Journal of Alternative Investments Fall 2012 Jane Doe is a director at Example Capital. "
           f"{ABSTRACT} KEY WORDS hedge funds, regimes. Hedge funds are often described as diversifiers, "
           "but the evidence for that claim comes largely from calm markets.")


def test_copied_from_accepts_a_repaired_copy_and_rejects_a_paraphrase():
    assert abstracts.copied_from(ABSTRACT, OPENING)
    broken = OPENING.replace("diversification", "diversifi- cation").replace("stressed periods", "stressedperiods")
    assert abstracts.copied_from(ABSTRACT, broken)
    paraphrase = ("This paper looks at the way returns of hedge funds move when markets shift between regimes, and "
                  "reports that equity and credit exposure climbs in stress, cutting the diversification benefit.")
    assert not abstracts.copied_from(paraphrase, OPENING)
    assert not abstracts.copied_from("too short", OPENING)


def test_read_opening_keeps_a_checked_copy_and_drops_an_unchecked_one():
    sent = []
    out = abstracts.read_opening(_client([{"kind": "abstract", "text": f"Abstract: {ABSTRACT}"}], sent), "T", OPENING)
    assert out == {"kind": "abstract", "text": ABSTRACT}
    assert sent[0]["model"] == "claude-haiku-5-5" and OPENING in sent[0]["messages"][0]["content"]
    invented = {"kind": "abstract", "text": "This paper proves that hedge funds always beat the market in every regime, "
                                            "using a new dataset of ten thousand funds and a novel estimator of skill "
                                            "that nobody has used before."}
    assert abstracts.read_opening(_client([invented]), "T", OPENING) == {"kind": "none", "text": ""}


def test_read_opening_passes_a_summary_through_and_rejects_a_stub():
    summary = "The piece argues that real assets differ widely in their inflation sensitivity. " * 3
    assert abstracts.read_opening(_client([{"kind": "summary", "text": summary}]), "T", OPENING) == \
        {"kind": "summary", "text": summary.strip()}
    assert abstracts.read_opening(_client([{"kind": "summary", "text": "Too thin."}]), "T", OPENING)["kind"] == "none"


SUMMARY = "The article argues that real assets differ widely in how they respond to inflation. " * 2


def test_read_opening_asks_again_for_a_summary_when_the_first_answer_is_none():
    # Asked once, Haiku answered "none" for readable articles that print no abstract (33 of
    # 36 tried), so they went without a summary. Rewording the one question got them
    # summaries but lost real abstracts elsewhere, so the question is left alone and a
    # second one is asked.
    sent = []
    client = _client([{"kind": "none", "text": ""}, {"kind": "summary", "text": SUMMARY}], sent)
    assert abstracts.read_opening(client, "T", OPENING) == {"kind": "summary", "text": SUMMARY.strip()}
    assert len(sent) == 2
    assert sent[1]["output_config"]["format"]["schema"]["properties"]["kind"]["enum"] == ["summary", "unreadable"]
    assert OPENING in sent[1]["messages"][0]["content"]


def test_read_opening_gives_nothing_when_the_second_answer_is_unreadable_or_thin():
    none = {"kind": "none", "text": ""}
    assert abstracts.read_opening(_client([none, {"kind": "unreadable", "text": ""}]), "T", OPENING) == \
        {"kind": "none", "text": ""}
    assert abstracts.read_opening(_client([none, {"kind": "summary", "text": "Too thin."}]), "T", OPENING) == \
        {"kind": "none", "text": ""}


def test_read_opening_asks_only_once_when_the_first_answer_is_an_abstract_or_a_summary():
    for first in ({"kind": "abstract", "text": ABSTRACT}, {"kind": "summary", "text": SUMMARY}):
        sent = []
        assert abstracts.read_opening(_client([first], sent), "T", OPENING)["kind"] == first["kind"]
        assert len(sent) == 1


def test_load_openings_joins_each_papers_first_passages_up_to_the_cap(tmp_path):
    path = tmp_path / "fulltext_chunks.json"
    path.write_text(json.dumps({"done": {}, "keys": ["A", "A", "B", "A"], "texts": ["a" * 40, "b" * 40, "only", "c" * 40]}),
                    encoding="utf-8")
    out = abstracts.load_openings(path, chars=60)
    assert out == {"A": ("a" * 40 + " " + "b" * 40)[:60], "B": "only"}
    assert abstracts.load_openings(tmp_path / "missing.json") == {}


# ── Plan ──────────────────────────────────────────────────────────────────────

def test_blank_abstracts_leaves_a_blank_copy_whose_twin_has_one():
    papers = [_paper("BLANK001"), _paper("TWIN0001", abstract="has one"), _paper("ALONE001", title="Another paper entirely")]
    assert [p["key"] for p in abstracts.blank_abstracts(papers)] == ["ALONE001"]


def test_build_plan_tries_the_published_record_then_the_pdf():
    papers = [
        _paper("PUB00001", title="Published paper with a findable abstract here"),
        _paper("PDFABS01", title="Practitioner article that prints its abstract unlabelled"),
        _paper("PDFSUM01", title="White paper from an asset manager with no abstract"),
        _paper("DOIONLY1", title="Paper known to Crossref but with no abstract anywhere"),
        _paper("NOTHING1", title="Old scan with nothing to go on at all"),
        _paper("FILLED01", title="Paper that already has an abstract", abstract="already here"),
    ]

    def get(url):
        query = parse_qs(urlparse(url).query).get("query.bibliographic", [""])[0]
        if urlparse(url).netloc == "api.openalex.org":
            return json.dumps({"abstract_inverted_index": None}).encode()
        if query.startswith("published paper"):
            return json.dumps({"message": {"items": [_work(title=papers[0]["title"], doi="10.1000/pub")]}}).encode()
        if query.startswith("paper known to crossref"):
            return json.dumps({"message": {"items": [_work(title=papers[3]["title"], doi="10.1000/doi", abstract="")]}}).encode()
        return json.dumps({"message": {"items": []}}).encode()

    summary = "The paper sets out how real assets differ in their sensitivity to inflation and growth. " * 2
    client = _client([{"kind": "abstract", "text": ABSTRACT}, {"kind": "summary", "text": summary}, {"kind": "none", "text": ""},
                      {"kind": "unreadable", "text": ""}])
    openings = {"PDFABS01": OPENING, "PDFSUM01": "PGIM Institutional Advisory June 2019 ...", "DOIONLY1": "garbled"}
    plan = abstracts.build_plan(papers, openings, client=client, get=get, sleep=lambda s: None)

    by_key = {e["key"]: e for e in plan["entries"]}
    assert {k: e["kind"] for k, e in by_key.items()} == {"PUB00001": "published", "PDFABS01": "pdf-abstract",
                                                         "PDFSUM01": "pdf-summary", "DOIONLY1": "doi"}
    assert by_key["PUB00001"]["abstract"] == ABSTRACT and by_key["PUB00001"]["doi"] == "10.1000/pub"
    assert by_key["PDFABS01"]["abstract"] == ABSTRACT
    assert by_key["PDFSUM01"]["abstract"] == abstracts.SUMMARY_LABEL + summary.strip()
    assert by_key["DOIONLY1"]["abstract"] == "" and by_key["DOIONLY1"]["doi"] == "10.1000/doi"
    assert {s["key"]: s["reason"] for s in plan["skipped"]} == {
        "DOIONLY1": "no published abstract found, and none in the PDF",
        "NOTHING1": "no published abstract found and no PDF text to read"}
    assert abstracts.plan_counts(plan) == {"published": 1, "pdf-abstract": 1, "pdf-summary": 1, "doi": 1,
                                           "dois": 2, "skipped": 2, "flags": 0, "openalex_unanswered": 0}


def test_build_plan_without_a_client_skips_the_pdf_and_honours_the_limit():
    papers = [_paper("ONE00001", title="First paper with a long enough title"),
              _paper("TWO00001", title="Second paper with a long enough title")]
    plan = abstracts.build_plan(papers, {"ONE00001": OPENING}, client=None, get=_get(search=[]), limit=1, sleep=lambda s: None)
    assert plan["entries"] == []
    assert plan["skipped"] == [{"key": "ONE00001", "title": papers[0]["title"],
                                "reason": "no published abstract found (PDF step not run)"}]


def test_build_plan_carries_on_past_a_failed_lookup_and_records_flags():
    papers = [_paper("BADNET01", title="Paper whose lookup hits a network error"),
              _paper("BADDOI01", title="Paper whose DOI is someone else's", doi="10.1000/wrong")]

    def get(url):
        if "10.1000/wrong" in url:
            return json.dumps({"message": _work(title="A completely different paper about something else")}).encode()
        raise ConnectionError("down")

    plan = abstracts.build_plan(papers, {}, get=get, sleep=lambda s: None)
    assert plan["entries"] == []
    assert [s["reason"] for s in plan["skipped"]] == ["lookup failed: ConnectionError",
                                                     "no published abstract found and no PDF text to read"]
    assert [f["key"] for f in plan["flags"]] == ["BADDOI01"]


def test_plan_round_trips_through_its_file(tmp_path):
    plan = {"generated_at": "2026-12-11T22:00:00", "entries": [{"key": "A", "title": "Café", "kind": "published",
            "source": "crossref", "abstract": "x", "doi": ""}], "skipped": [], "flags": []}
    path = abstracts.save_plan(plan, tmp_path / "plan.json")
    assert abstracts.load_plan(path) == plan and "Café" in path.read_text(encoding="utf-8")
    assert abstracts.load_plan(tmp_path / "none.json") is None


# ── Apply ─────────────────────────────────────────────────────────────────────

def _entry(key, kind="published", abstract=ABSTRACT, doi=""):
    return {"key": key, "title": f"Title {key}", "kind": kind, "source": "x", "abstract": abstract, "doi": doi}


def test_apply_fills_only_blank_fields_and_holds_summaries_back(tmp_path):
    zotero = {"BLANK001": _paper("BLANK001"), "HASABS01": _paper("HASABS01", abstract="written by hand since the plan"),
              "HASDOI01": _paper("HASDOI01", doi="10.1/own"), "REPORT01": _paper("REPORT01", item_type="report"),
              "SUMMARY1": _paper("SUMMARY1")}
    plan = {"entries": [_entry("BLANK001", doi="10.1/new"), _entry("HASABS01", doi="10.1/new2"),
                        _entry("HASDOI01", doi="10.1/other"), _entry("REPORT01", doi="10.1/rep"),
                        _entry("SUMMARY1", kind="pdf-summary", abstract=abstracts.SUMMARY_LABEL + "s"),
                        _entry("GONE0001")]}
    updates = []
    log = tmp_path / "log.json"
    out = abstracts.apply_plan(plan, get_paper=zotero.get, update=lambda key, **f: updates.append((key, f)),
                               log_path=log, sleep=lambda s: None)
    assert updates == [("BLANK001", {"abstract": ABSTRACT, "doi": "10.1/new"}),
                       ("HASABS01", {"doi": "10.1/new2"}),       # the hand-written abstract stays
                       ("HASDOI01", {"abstract": ABSTRACT}),      # its own DOI stays
                       ("REPORT01", {"abstract": ABSTRACT})]      # a report has no DOI field
    assert out == {"abstracts": 3, "dois": 2, "held": 1, "unchanged": 1, "failed": 0, "log": log}
    assert [(w["key"], sorted(w["set"])) for w in json.loads(log.read_text(encoding="utf-8"))] == [
        ("BLANK001", ["abstract", "doi"]), ("HASABS01", ["doi"]), ("HASDOI01", ["abstract"]), ("REPORT01", ["abstract"])]

    updates.clear()
    out = abstracts.apply_plan({"entries": [plan["entries"][4]]}, summaries=True, get_paper=zotero.get,
                               update=lambda key, **f: updates.append((key, f)), log_path=log, sleep=lambda s: None)
    assert updates == [("SUMMARY1", {"abstract": abstracts.SUMMARY_LABEL + "s"})] and out["held"] == 0


def test_apply_writes_the_doi_of_a_summary_that_is_held_back(tmp_path):
    # A DOI is a fact about the paper: it does not wait on whether the summary is wanted.
    summary = abstracts.SUMMARY_LABEL + "s"
    zotero = {"SUMDOI01": _paper("SUMDOI01"), "SUMOWN01": _paper("SUMOWN01", doi="10.1/own")}
    plan = {"entries": [_entry("SUMDOI01", kind="pdf-summary", abstract=summary, doi="10.1/found"),
                        _entry("SUMOWN01", kind="pdf-summary", abstract=summary, doi="10.1/other")]}
    updates = []
    log = tmp_path / "log.json"
    out = abstracts.apply_plan(plan, get_paper=zotero.get, update=lambda key, **f: updates.append((key, f)),
                               log_path=log, sleep=lambda s: None)
    assert updates == [("SUMDOI01", {"doi": "10.1/found"})]
    assert out == {"abstracts": 0, "dois": 1, "held": 2, "unchanged": 0, "failed": 0, "log": log}
    assert json.loads(log.read_text(encoding="utf-8")) == [
        {"key": "SUMDOI01", "title": "Title SUMDOI01", "set": {"doi": "10.1/found"}}]


def test_apply_retries_without_the_doi_and_counts_what_fails(tmp_path):
    zotero = {"PAIR0001": _paper("PAIR0001"), "DEAD0001": _paper("DEAD0001")}
    seen = []

    def update(key, **fields):
        seen.append((key, sorted(fields)))
        if "doi" in fields or key == "DEAD0001":
            raise RuntimeError("400 from Zotero")

    said = []
    out = abstracts.apply_plan({"entries": [_entry("PAIR0001", doi="10.1/x"), _entry("DEAD0001")]}, get_paper=zotero.get,
                               update=update, log_path=tmp_path / "log.json", progress=said.append, sleep=lambda s: None)
    assert seen == [("PAIR0001", ["abstract", "doi"]), ("PAIR0001", ["abstract"]), ("DEAD0001", ["abstract"])]
    assert (out["abstracts"], out["dois"], out["failed"]) == (1, 0, 1) and "DEAD0001 failed" in said[0]
    assert [w["set"] for w in json.loads((tmp_path / "log.json").read_text(encoding="utf-8"))] == [{"abstract": ABSTRACT}]


def test_apply_writes_no_log_when_nothing_changes(tmp_path):
    out = abstracts.apply_plan({"entries": [_entry("HASABS01")]}, get_paper=lambda k: _paper(k, abstract="x"),
                               update=lambda *a, **k: pytest.fail("must not write"), log_path=tmp_path / "log.json")
    assert out["unchanged"] == 1 and out["log"] is None and not (tmp_path / "log.json").exists()


# ── The command ───────────────────────────────────────────────────────────────

def _run(argv):
    args = cli.build_parser().parse_args(argv)
    return args.func(args, LOG)


def test_command_dry_run_saves_a_plan_and_writes_nothing(monkeypatch, tmp_path, caplog):
    from research_library import zotero_client
    plan_path = tmp_path / "plan.json"
    monkeypatch.setattr(abstracts, "PLAN_PATH", plan_path)
    monkeypatch.setattr(zotero_client, "get_all_papers", lambda: [_paper("PUB00001"), _paper("FILLED01", title="Other", abstract="x")])
    monkeypatch.setattr(zotero_client, "update_paper", lambda *a, **k: pytest.fail("a dry run must not write"))
    monkeypatch.setattr("research_library.discovery.sources._http_get", _get(search=[_work()]))
    monkeypatch.setattr(abstracts.time, "sleep", lambda s: None)
    monkeypatch.setenv("UNPAYWALL_EMAIL", "me@x.org")
    with caplog.at_level(logging.INFO):
        assert _run(["abstracts", "--no-pdf"]) == 0
    assert "1 papers to look up (2 records in Zotero)" in caplog.text and "1 published abstracts found" in caplog.text
    assert [e["key"] for e in json.loads(plan_path.read_text(encoding="utf-8"))["entries"]] == ["PUB00001"]


def test_command_apply_needs_a_plan_then_reports_what_it_wrote(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(abstracts, "PLAN_PATH", tmp_path / "plan.json")
    with caplog.at_level(logging.INFO):
        assert _run(["abstracts", "--apply"]) == 1
    assert "no plan yet" in caplog.text

    abstracts.save_plan({"entries": [_entry("BLANK001")], "skipped": [], "flags": []})
    seen = {}

    def fake_apply(plan, summaries=False, progress=None):
        seen.update(keys=[e["key"] for e in plan["entries"]], summaries=summaries)
        return {"abstracts": 1, "dois": 0, "held": 2, "unchanged": 0, "failed": 0, "log": tmp_path / "log.json"}

    monkeypatch.setattr(abstracts, "apply_plan", fake_apply)
    with caplog.at_level(logging.INFO):
        assert _run(["abstracts", "--apply", "--summaries"]) == 0
    assert seen == {"keys": ["BLANK001"], "summaries": True}
    assert "wrote 1 abstracts and 0 DOIs" in caplog.text and "refresh --force" in caplog.text
