"""Tests for the interest score: four rules, points, a tier and the reasons."""
from research_library.discovery import store, taste


def _d(vector, kept, bulk=False):
    return {"vector": vector, "kept": kept, "bulk": bulk, "decided": "2026-12-01T00:00:00+00:00"}


def test_fixed_rules_add_up_and_name_their_reasons():
    c = {"recommendation": "keep", "venue": "The Journal of Portfolio Management",
         "topic": "Strategic Asset Allocation & Capital Market Assumptions"}
    out = taste.interest(c, [], store.DEFAULTS)
    assert out["points"] == 5.0 and out["tier"] == "top"
    assert out["reasons"] == ["Haiku: keep", "The Journal of Portfolio Management", "a topic you keep"]


def test_arxiv_sections_and_ssrn():
    pts = lambda venue: taste.interest({"venue": venue}, [], store.DEFAULTS)["points"]  # noqa: E731
    assert pts("arXiv q-fin.PM") == 1.0 and pts("arXiv q-fin.MF") == -2.0 and pts("arXiv math.ST") == -2.0
    assert pts("arXiv q-fin.RM") == 0.0 and pts("SSRN") == 0.0 and pts("SSRN Electronic Journal") == 0.0 and pts("") == 0.0
    assert taste.interest({"venue": "arXiv q-fin.PM"}, [], store.DEFAULTS)["reasons"] == ["arXiv q-fin.PM"]
    assert taste.interest({"venue": "arXiv stat.ML"}, [], store.DEFAULTS)["reasons"] == ["arXiv maths section"]
    assert taste.interest({"recommendation": "skip"}, [], store.DEFAULTS) == {"points": -1.0, "tier": "low", "reasons": ["Haiku: skip"]}


def test_tier_cut_offs():
    assert taste.interest({"recommendation": "keep", "venue": "arXiv q-fin.PM"}, [], store.DEFAULTS)["tier"] == "top"      # 3.0
    assert taste.interest({"recommendation": "keep"}, [], store.DEFAULTS)["tier"] == "middle"                              # 2.0
    assert taste.interest({}, [], store.DEFAULTS)["tier"] == "low"                                                         # 0.0


def test_like_rule_follows_the_neighbours():
    kept = [_d([1, 0.02 * i], True) for i in range(12)]
    gone = [_d([0.02 * i, 1], False) for i in range(12)]
    near_kept = taste.interest({"vector": [1, 0.1]}, kept + gone, store.DEFAULTS)
    near_gone = taste.interest({"vector": [0.1, 1]}, kept + gone, store.DEFAULTS)
    assert near_kept["points"] == 2.0 and near_kept["reasons"] == ["like 10 of 10 similar papers you kept"]
    assert near_gone["points"] == -2.0 and near_gone["reasons"] == ["like papers you dismissed"]


def test_like_rule_waits_for_enough_history():
    few = [_d([1, 0], True)] * 15 + [_d([0, 1], False)] * 4          # 19 decisions, only 4 dismissals
    assert taste.interest({"vector": [1, 0]}, few, store.DEFAULTS)["points"] == 0.0
    lopsided = [_d([1, 0], True)] * 30 + [_d([0, 1], False)] * 4     # enough decisions, too few dismissals
    assert taste.interest({"vector": [1, 0]}, lopsided, store.DEFAULTS)["points"] == 0.0


def test_bulk_dismissals_count_half_in_both_share_and_base():
    def history(bulk):   # near the paper: 6 kept, 4 dismissed; far from it: 4 kept, 6 dismissed
        return ([_d([1, 0], True)] * 6 + [_d([1, 0], False, bulk=bulk)] * 4
                + [_d([0, 1], True)] * 4 + [_d([0, 1], False)] * 6)
    paper = {"vector": [1, 0]}
    assert taste.interest(paper, history(False), store.DEFAULTS)["points"] == 0.8    # share 0.60, base 0.50
    assert taste.interest(paper, history(True), store.DEFAULTS)["points"] == 1.56    # share 6/8, base 10/18


def test_odd_inputs_still_get_a_tier():
    decided = [_d([1, 0], True)] * 12 + [_d([0, 1], False)] * 12 + [_d([], True), _d(None, False), _d([1, 0, 0], True)]
    for c in ({"vector": None}, {"vector": []}, {"vector": [1, 0, 0, 0]}, {"vector": [0, 0]},
              {"recommendation": None, "fit": "0.6"}, {"recommendation": "perhaps", "topic": None, "venue": None}):
        assert taste.interest(c, decided, store.DEFAULTS)["tier"] in taste.TIERS
    # the odd history entries are ignored, not counted: a paper among the kept ones still scores +2
    assert taste.interest({"vector": [1, 0]}, decided, store.DEFAULTS)["points"] == 2.0


def test_topic_phrases_survive_a_rename_and_follow_settings():
    assert taste.interest({"topic": "Private equity, venture and buyouts"}, [], store.DEFAULTS)["points"] == 1.0
    assert taste.interest({"topic": "Crypto"}, [], store.DEFAULTS)["reasons"] == ["a topic you pass over"]
    assert taste.interest({"topic": "Crypto"}, [], {"lean_up": ["crypto"], "lean_down": []})["points"] == 1.0
    assert taste.interest({"topic": "Private Equity"}, [], {})["points"] == 1.0   # no settings at all: the defaults


def test_a_long_journal_name_is_cut_in_the_reason():
    out = taste.interest({"venue": "International Journal of Economics and Management Engineering"}, [], store.DEFAULTS)
    assert out["points"] == 2.0 and out["reasons"] == ["International Journal of Economics and M"]


def test_rank_orders_by_points_then_newest_then_fit():
    cands = [{"id": "a", "digest": "2026-12-01", "fit": 0.9}, {"id": "b", "digest": "2026-12-02", "fit": 0.5},
             {"id": "c", "digest": "2026-12-02", "fit": 0.7}, {"id": "d", "digest": "2026-11-01", "recommendation": "keep"}]
    out = taste.rank(cands, [], store.DEFAULTS)
    assert [c["id"] for c in out] == ["d", "c", "b", "a"] and out[0]["interest"]["tier"] == "middle" and "interest" not in cands[0]


# ── Replaying the history ────────────────────────────────────────────────────

def _history(n):
    """Alternating decisions: kept ones are JPM papers Haiku liked, dismissed ones carry nothing."""
    out = []
    for i in range(n):
        if i % 2 == 0:
            out.append({**_d([1, 0], True), "recommendation": "keep", "venue": "The Journal of Portfolio Management"})
        else:
            out.append(_d([0, 1], False))
    return out


def test_replay_scores_each_decision_with_only_the_earlier_ones():
    out = taste.replay(_history(100), store.DEFAULTS)
    assert out == {"scored": 40, "kept": 20, "tiers": {"top": {"papers": 20, "kept": 20},
                                                       "middle": {"papers": 0, "kept": 0},
                                                       "low": {"papers": 20, "kept": 0}}}
    assert taste.replay(_history(100), store.DEFAULTS, seed=70)["scored"] == 30
    assert taste.replay(_history(100), store.DEFAULTS, seed=90) is None, "ten scored decisions say nothing"


def test_replay_needs_enough_history():
    assert taste.replay(_history(79), store.DEFAULTS) is None and taste.replay([], store.DEFAULTS) is None
    assert taste.replay(_history(80), store.DEFAULTS)["scored"] == 20


# ── The history is prepared once, not once per paper ─────────────────────────

def test_ranking_normalises_each_past_decision_once(monkeypatch):
    calls = []
    real = taste._unit
    monkeypatch.setattr(taste, "_unit", lambda v: calls.append(1) or real(v))
    decided = [_d([1, 0], True)] * 20 + [_d([0, 1], False)] * 20
    ranked = taste.rank([{"id": str(i), "vector": [1, 0.1 * i]} for i in range(30)], decided, store.DEFAULTS)
    assert len(calls) <= 40 + 30, "one pass over the history, then one vector per paper"
    assert ranked[0]["interest"]["reasons"] == ["like 10 of 10 similar papers you kept"]


def test_a_prepared_history_scores_the_same_as_the_list_it_came_from():
    decided = ([_d([1, 0], True)] * 12 + [_d([0, 1], False)] * 12 + [_d([1, 0, 0], True), _d(None, False), _d("x", True)])
    ready = taste.prepare(decided)
    for vector in ([1, 0], [0, 1], [1, 1], [1, 0, 0], None):
        cand = {"vector": vector, "recommendation": "keep"}
        assert taste.interest(cand, ready, store.DEFAULTS) == taste.interest(cand, decided, store.DEFAULTS)
    assert taste.rank([{"id": "a", "vector": [1, 0]}], ready, store.DEFAULTS)[0]["interest"]["points"] == 2.0
