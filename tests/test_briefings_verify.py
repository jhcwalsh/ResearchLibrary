"""Tests for claim checking: the word-for-word passage check and the supported/partial/unsupported verdicts."""
from research_library.briefings import verify

SRC = ("Momentum strategies earn high average returns but suffer infrequent and severe crashes. "
       "These crashes occur in “panic” states, following market declines and when volatility is high. "
       "A dynamic strategy that scales exposure by forecast vari-\nance roughly doubles the Sharpe ratio.")
SOURCES = {"A": SRC, "B": "Volatility-managed portfolios produce large alphas across many equity factors in sample."}


def _judge(verdict, passage="", reason=""):
    return lambda claim, source: {"verdict": verdict, "passage": passage, "reason": reason}


def test_passage_matches_despite_curly_quotes_line_breaks_and_hyphenation():
    assert verify.passage_ok('These crashes occur in "panic" states, following market declines', SRC)
    assert verify.passage_ok("scales exposure by forecast variance roughly doubles the Sharpe ratio", SRC)


def test_passage_stitched_from_two_places_fails():
    assert not verify.passage_ok("Momentum strategies earn high average returns roughly doubles the Sharpe ratio", SRC)


def test_passage_shorter_than_eight_words_fails():
    assert not verify.passage_ok("infrequent and severe crashes", SRC)


def test_claim_with_a_good_quote_and_a_supported_verdict_stands():
    claim = {"text": "Momentum crashes are rare but severe.", "keys": ["A"],
             "support": [{"key": "A", "passage": "Momentum strategies earn high average returns but suffer infrequent and severe crashes."}]}
    out = verify.check_claim(claim, SOURCES, _judge("supported"))
    assert out["verdict"] == "ok" and out["support"][0]["key"] == "A"


def test_a_key_that_was_never_read_is_unsupported_not_a_crash():
    claim = {"text": "Something.", "keys": ["ZZ"], "support": [{"key": "ZZ", "passage": "x " * 10}]}
    out = verify.check_claim(claim, SOURCES, _judge("supported"))
    assert out["verdict"] == "unsupported" and "not read" in out["reason"]


def test_supported_verdict_without_any_checked_passage_does_not_stand():
    claim = {"text": "Crashes follow rallies.", "keys": ["A"], "support": [{"key": "A", "passage": "This sentence is nowhere in the source text at all."}]}
    out = verify.check_claim(claim, SOURCES, _judge("supported", passage="Another invented sentence that the paper never wrote down."))
    assert out["verdict"] == "unsupported" and out["support"] == []


def test_the_judges_passage_rescues_a_claim_whose_drafted_quote_failed():
    claim = {"text": "Crashes come in panic states.", "keys": ["A"], "support": [{"key": "A", "passage": "made up quote that is long enough to count here"}]}
    good = "These crashes occur in “panic” states, following market declines and when volatility is high."
    out = verify.check_claim(claim, SOURCES, _judge("supported", passage=good))
    assert out["verdict"] == "ok" and out["support"] == [{"key": "A", "passage": good}]


def test_partial_and_unsupported_verdicts_carry_the_reason():
    claim = {"text": "Scaling always doubles Sharpe.", "keys": ["A"], "support": []}
    assert verify.check_claim(claim, SOURCES, _judge("partial", reason="says roughly"))["verdict"] == "partial"
    out = verify.check_claim(claim, SOURCES, _judge("unsupported", reason="not stated"))
    assert out["verdict"] == "unsupported" and out["reason"] == "not stated"


def test_a_claim_with_two_keys_stands_on_the_one_that_supports_it():
    claim = {"text": "Volatility scaling helps.", "keys": ["B", "A"], "support": []}
    judge = lambda c, source: ({"verdict": "supported", "passage": "A dynamic strategy that scales exposure by forecast variance roughly doubles the Sharpe ratio.", "reason": ""}
                               if source == SRC else {"verdict": "unsupported", "passage": "", "reason": "no"})
    out = verify.check_claim(claim, SOURCES, judge)
    assert out["verdict"] == "ok" and [s["key"] for s in out["support"]] == ["A"]


def test_a_judge_that_raises_counts_as_unsupported():
    def broken(claim, source):
        raise RuntimeError("model down")

    out = verify.check_claim({"text": "x", "keys": ["A"], "support": []}, SOURCES, broken)
    assert out["verdict"] == "unsupported" and "model down" in out["reason"]


def test_check_all_sorts_every_layer_into_kept_partial_and_removed():
    good = {"text": "Rare but severe.", "keys": ["A"], "support": []}
    part = {"text": "Always doubles.", "keys": ["A"], "support": []}
    bad = {"text": "Invented.", "keys": ["A"], "support": []}
    draft = {"quick": {"headline": "h", "what_we_know": [good, bad], "thin_or_contested": [part], "papers_to_name": []},
             "detail": {"sections": [{"title": "S", "claims": [good, bad]}]}}
    passage = "Momentum strategies earn high average returns but suffer infrequent and severe crashes."

    def judge(claim, source):
        return {"Rare but severe.": {"verdict": "supported", "passage": passage, "reason": ""},
                "Always doubles.": {"verdict": "partial", "passage": "", "reason": "roughly"},
                "Invented.": {"verdict": "unsupported", "passage": "", "reason": "absent"}}[claim]

    kept, partial, removed = verify.check_all(draft, SOURCES, judge)
    assert [c["text"] for c in kept["quick"]["what_we_know"]] == ["Rare but severe."]
    assert kept["quick"]["thin_or_contested"] == []
    assert [c["text"] for c in kept["detail"]["sections"][0]["claims"]] == ["Rare but severe."]
    assert [(p["where"], p["claim"]["text"]) for p in partial] == [("quick.thin_or_contested", "Always doubles.")]
    assert [r["text"] for r in removed] == ["Invented.", "Invented."] and removed[0]["verdict"] == "unsupported"
