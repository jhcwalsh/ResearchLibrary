"""Tests for building a briefing end to end with a fake model. Nothing here calls a real service."""
import json
from datetime import datetime

import numpy as np

from research_library.briefings import build, store

NOW = datetime(2026, 12, 7, 9, 0)
SENT = {
    "A": "Momentum strategies earn high average returns but suffer infrequent and severe crashes.",
    "B": "Scaling exposure by forecast variance roughly doubles the Sharpe ratio of momentum.",
    "C": "Momentum crashes occur in panic states following market declines when volatility is high.",
    "D": "Bread made with a sourdough starter keeps longer than bread made with commercial yeast.",
}
PAPERS = [{"key": k, "title": f"Paper {k}", "authors": [f"Author{k}, X"], "year": "2016", "abstract": s, "doi": f"10.1/{k}"}
          for k, s in SENT.items()]
INDEX = {"categories": {"T": {"papers": PAPERS}}}
EMB = {"keys": list(SENT), "vectors": np.array([[1, 0], [0.9, 0.436], [0.8, 0.6], [0, 1]], dtype=np.float32)}


def _claim(text, key):
    return {"text": text, "keys": [key], "support": [{"key": key, "passage": SENT[key]}]}


class FakeModel:
    """Answers the four prompts. `verdicts` maps claim text to a verdict; the default is supported."""

    def __init__(self, relevant=("A", "B", "C"), verdicts=None, rewrites=None, fail_on=None):
        self.relevant, self.verdicts, self.rewrites, self.fail_on = list(relevant), verdicts or {}, rewrites or [], fail_on
        self.calls = []
        self.usage = {"input_tokens": 10, "output_tokens": 5, "cost_usd": 0.12, "calls": 3}

    def __call__(self, model, prompt, **kw):
        kind = ("screen" if "List the ones that bear" in prompt else "draft" if prompt.startswith("Write a briefing")
                else "rewrite" if "found only" in prompt else "judge")
        self.calls.append(kind)
        if kind == self.fail_on:
            raise RuntimeError("model down")
        if kind == "screen":
            return json.dumps({"relevant": self.relevant})
        if kind == "draft":
            return json.dumps({
                "headline": "Momentum pays on average and occasionally crashes hard.",
                "what_we_know": [_claim("Momentum crashes are rare but severe.", "A"), _claim("Variance scaling roughly doubles Sharpe.", "B")],
                "thin_or_contested": [_claim("Crashes cluster in panic states.", "C")],
                "papers_to_name": [{"key": "A", "why": "the crash evidence"}],
                "sections": [{"title": "Evidence", "claims": [_claim("Momentum crashes are rare but severe.", "A")]},
                             {"title": "Empty", "claims": []}]})
        if kind == "rewrite":
            return json.dumps({"claims": self.rewrites})
        claim = prompt.split("Claim: ")[1].split("\n")[0]
        verdict = self.verdicts.get(claim, "supported")
        return json.dumps({"verdict": verdict, "passage": "", "reason": f"{verdict} by the fake"})


def _build(tmp_path, model=None, **kw):
    model = model or FakeModel()
    out = build.build_briefing("Momentum crashes", ask=model, embed_query=lambda q: np.array([1.0, 0.0]),
                               index=INDEX, emb=EMB, fulltext=None, root=tmp_path, now=NOW, **kw)
    return out, model


def test_happy_path_stores_a_fresh_checked_briefing(tmp_path):
    out, model = _build(tmp_path)
    stored = store.load_briefing("momentum-crashes", root=tmp_path)
    assert out == stored and stored["status"] == "fresh" and stored["built_at"] == "2026-12-07T09:00:00"
    assert stored["quick"]["banner"].endswith("Built from 3 library papers (0 read inside the PDF).")
    assert [c["text"] for c in stored["quick"]["what_we_know"]] == ["Momentum crashes are rare but severe.", "Variance scaling roughly doubles Sharpe."]
    assert stored["quick"]["what_we_know"][0]["support"] == [{"key": "A", "passage": SENT["A"]}]
    assert [s["title"] for s in stored["detail"]["sections"]] == ["Evidence"]  # the empty section is dropped
    assert stored["detail"]["papers"]["A"] == {"cite": "AuthorA 2016", "title": "Paper A", "year": "2016",
                                               "link": "https://doi.org/10.1/A", "read_as": "abstract"}
    assert set(stored["sources"]) == {"A", "B", "C"} and stored["sources"]["A"].endswith(SENT["A"])
    prov = stored["provenance"]
    assert prov["library_keys"] == ["A", "B", "C", "D"] and prov["relevant_keys"] == ["A", "B", "C"]
    assert prov["quick_words"] > 10 and stored["usage"]["cost_usd"] == 0.12 and stored["removed"] == []
    assert store.load_index(root=tmp_path)["momentum-crashes"]["status"] == "fresh"
    assert model.calls[:2] == ["screen", "draft"]


def test_nothing_is_built_when_fewer_than_two_papers_bear_on_the_question(tmp_path):
    out, model = _build(tmp_path, FakeModel(relevant=["A"]))
    assert out["status"] == "nothing" and out["relevant"] == 1 and model.calls == ["screen"]
    assert store.load_index(root=tmp_path) == {} and store.load_briefing("momentum-crashes", root=tmp_path) is None


def test_banner_says_thin_only_below_four_papers():
    assert build.banner(4, 3) == "Built from 4 library papers (3 read inside the PDF)."
    assert build.banner(3, 1).startswith("The library is thin on this: only 3 papers bear on it. ")


def test_a_thin_library_is_said_at_the_top(tmp_path):
    out, _ = _build(tmp_path, FakeModel(relevant=["A", "B"]))
    assert out["quick"]["banner"].startswith("The library is thin on this: only 2 papers bear on it. Built from 2 library papers")


def test_a_partial_claim_is_rewritten_once_and_kept_if_it_then_stands(tmp_path):
    fixed = {"index": 0, "text": "Crashes occur in panic states.", "keys": ["C"], "support": [{"key": "C", "passage": SENT["C"]}]}
    out, model = _build(tmp_path, FakeModel(verdicts={"Crashes cluster in panic states.": "partial"}, rewrites=[fixed]))
    assert [c["text"] for c in out["quick"]["thin_or_contested"]] == ["Crashes occur in panic states."]
    assert out["removed"] == [] and model.calls.count("rewrite") == 1


def test_a_claim_still_failing_after_the_rewrite_is_listed_as_removed(tmp_path):
    again = {"index": 0, "text": "Still too strong.", "keys": ["C"], "support": []}
    out, model = _build(tmp_path, FakeModel(verdicts={"Crashes cluster in panic states.": "partial", "Still too strong.": "partial"},
                                            rewrites=[again]))
    assert out["quick"]["thin_or_contested"] == []
    assert [(r["text"], r["verdict"]) for r in out["removed"]] == [("Still too strong.", "partial")]
    assert model.calls.count("rewrite") == 1  # no third round


def test_a_partial_claim_the_rewrite_leaves_out_is_listed_as_removed(tmp_path):
    out, _ = _build(tmp_path, FakeModel(verdicts={"Crashes cluster in panic states.": "partial"}, rewrites=[]))
    assert [(r["text"], r["verdict"]) for r in out["removed"]] == [("Crashes cluster in panic states.", "partial")]


def test_too_few_surviving_claims_is_a_failed_build_that_keeps_the_removed_list(tmp_path):
    bad = {t: "unsupported" for t in ["Momentum crashes are rare but severe.", "Variance scaling roughly doubles Sharpe."]}
    out, _ = _build(tmp_path, FakeModel(verdicts=bad))
    assert out["status"] == "failed" and "too few claims" in out["error"]
    entry = store.load_index(root=tmp_path)["momentum-crashes"]
    assert entry["status"] == "failed" and len(entry["removed"]) == 3
    assert store.load_briefing("momentum-crashes", root=tmp_path) is None


def test_an_error_midway_is_recorded_as_failed_not_left_building(tmp_path):
    out, _ = _build(tmp_path, FakeModel(fail_on="draft"))
    assert out["status"] == "failed" and "model down" in out["error"]
    assert store.load_index(root=tmp_path)["momentum-crashes"]["status"] == "failed"


def test_an_existing_briefing_is_not_rebuilt_without_refresh(tmp_path):
    _build(tmp_path)
    out, model = _build(tmp_path)
    assert out["status"] == "exists" and model.calls == []
    out, model = _build(tmp_path, refresh=True)
    assert out["status"] == "fresh" and "draft" in model.calls


def test_a_build_already_running_is_reported_busy(tmp_path):
    store.mark_building("momentum-crashes", "Momentum crashes", NOW, root=tmp_path)
    out, model = _build(tmp_path)
    assert out["status"] == "busy" and model.calls == []


def test_progress_reports_the_steps(tmp_path):
    said = []
    _build(tmp_path, progress=said.append)
    assert any("read 3 papers" in s for s in said) and any("checking 4 claims" in s for s in said)


def test_quick_text_reads_as_plain_text_with_cites(tmp_path):
    out, _ = _build(tmp_path)
    text = build.quick_text(out)
    assert text.splitlines()[0] == "Momentum crashes" and "Built from 3 library papers" in text
    assert "- Momentum crashes are rare but severe. [AuthorA 2016]" in text and "Papers to name" in text
    assert "question_vector" not in text


# ── From the review ───────────────────────────────────────────────────────────

def test_start_build_claims_the_slug_before_it_returns(tmp_path, monkeypatch):
    ran = []
    monkeypatch.setattr(build, "build_briefing", lambda topic, **kw: ran.append((topic, kw.get("claimed"))))
    thread = build.start_build("Momentum crashes", root=tmp_path, now=NOW)
    assert store.load_index(root=tmp_path)["momentum-crashes"]["status"] == "building"  # before the thread has done anything
    thread.join()
    assert ran == [("Momentum crashes", True)]
    assert build.start_build("Momentum crashes", root=tmp_path, now=NOW) is None  # a second press does not start a second build


def test_start_build_does_not_rebuild_an_existing_briefing_unless_asked(tmp_path, monkeypatch):
    _build(tmp_path)
    monkeypatch.setattr(build, "build_briefing", lambda topic, **kw: None)
    assert build.start_build("Momentum crashes", root=tmp_path, now=NOW) is None
    assert build.start_build("Momentum crashes", refresh=True, root=tmp_path, now=NOW) is not None


def test_a_rewrite_that_fails_costs_only_the_partial_claims(tmp_path):
    out, _ = _build(tmp_path, FakeModel(verdicts={"Crashes cluster in panic states.": "partial"}, fail_on="rewrite"))
    assert out["status"] == "fresh" and len(out["quick"]["what_we_know"]) == 2
    assert [(r["text"], r["verdict"]) for r in out["removed"]] == [("Crashes cluster in panic states.", "partial")]
    assert "rewrite failed" in out["removed"][0]["reason"]


def test_a_checker_that_is_down_is_reported_as_that_not_as_weak_claims(tmp_path):
    out, _ = _build(tmp_path, FakeModel(fail_on="judge"))
    assert out["status"] == "failed" and "could not be checked" in out["error"] and "model down" in out["error"]
    assert store.load_briefing("momentum-crashes", root=tmp_path) is None


def test_a_corrupt_briefing_file_is_rebuilt_not_fatal(tmp_path):
    (tmp_path / "momentum-crashes.json").write_text("{not json", encoding="utf-8")
    out, _ = _build(tmp_path)
    assert out["status"] == "fresh"


def test_claims_markdown_keeps_each_passage_under_its_claim_as_a_quote():
    papers = {"A": {"cite": "Daniel & Moskowitz 2016", "link": "https://doi.org/10.1/A"}}
    claims = [{"text": "Costs $5 and $6. ", "keys": ["A"], "support": [{"key": "A", "passage": "the exact words"}]}]
    md = build.claims_markdown(claims, papers, passages=True)
    assert md == ("- Costs \$5 and \$6. [Daniel & Moskowitz 2016](https://doi.org/10.1/A)\n\n"
                  "    > the exact words\n    >\n    > Daniel & Moskowitz 2016")
    assert build.claims_markdown(claims, papers, passages=False) == "- Costs \$5 and \$6. [Daniel & Moskowitz 2016](https://doi.org/10.1/A)"
