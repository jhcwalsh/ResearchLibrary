# Inbox Top Picks Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Score every pending discovery paper with four rules drawn from James's keep and dismiss history, and lead the Inbox page, the Saturday email and the Claude Desktop inbox with the likely keeps.

**Architecture:** One new pure module, `discovery/taste.py`, turns a candidate plus the list of past decisions into points, a tier and reasons. `store.decided_candidates` supplies the decisions by joining the ledger to the digests. The three views (`inbox.inbox_view`, `weekly.build_weekly`, `cards.format_inbox`) call it at view time; nothing is stored on the candidate.

**Tech Stack:** Python 3.12, numpy (already a dependency), Streamlit for the page, pytest. No new dependency, no model calls.

**Spec:** `docs/superpowers/specs/2026-12-26-inbox-top-picks-design.md`. Read it first; this plan argues from it.

## Global Constraints

- No new dependency and no new model call anywhere in this work.
- The nightly pick (`scoring.select_candidates`), the 14-day expiry and `candidate_id` are not changed. Nothing is dismissed automatically.
- Every pending paper appears in exactly one tier and is reachable from every view; a folded tier is always counted.
- Tiers: **top** at 3.0 points or more, **low** under 0.5, **middle** between.
- Like-what-you-kept rule: 10 neighbours, `8 × (share − base)` limited to −2..+2, zero until 20 decisions with at least 5 kept and 5 dismissed, bulk dismissals at weight 0.5 in both `share` and `base`.
- Run tests with `.venv/Scripts/python -m pytest -q`. The suite stands at 467 passing; it must stay green and no test may be skipped or deleted to get there. Where an existing test asserts email or card text this plan changes, rewrite the assertion to the new text.
- Every commit must stage `SESSION_NOTES.md` (a hook refuses it otherwise): append one line to the newest entry saying what the commit did. Commit message: a plain sentence, then a short body saying why. Do not push and do not deploy.
- Files in this repo mix LF and CRLF. Edit in place; do not rewrite a whole file's line endings.

## Review Focus

1. A venue such as "SSRN Electronic Journal" (OpenAlex's name for SSRN) must not earn the journal bonus. Pinned in Task 1.
2. A candidate or a past decision whose `vector` is missing, empty or a different length from the others must not crash; the like rule gives 0 for it. Pinned in Task 1.
3. A candidate with `recommendation` missing or unexpected, `fit` stored as text, or no `topic` still gets a tier. Pinned in Task 1.
4. A ledger entry whose digest file is gone, or whose digest no longer lists it, is left out of the history without error. Pinned in Task 2.
5. An inbox with no top picks: the page shows no empty "Top picks" heading and the email subject reads "no top picks". Pinned in Tasks 3 and 5.

---

### Task 1: The score

**Files:**
- Create: `src/research_library/discovery/taste.py`
- Modify: `src/research_library/discovery/store.py` (`DEFAULTS`)
- Test: `tests/test_discovery_taste.py` (new)

**Interfaces:**
- Produces, in `taste.py`:
  - Constants: `NEIGHBOURS = 10`, `LIKE_MULTIPLIER = 8.0`, `LIKE_LIMIT = 2.0`, `MIN_DECISIONS = 20`, `MIN_EACH = 5`, `BULK_WEIGHT = 0.5`, `TOP_AT = 3.0`, `LOW_BELOW = 0.5`, `TIERS = ("top", "middle", "low")`, `ARXIV_UP = ("q-fin.PM", "cs.AI")`, `ARXIV_DOWN = ("q-fin.MF", "q-fin.ST", "q-fin.CP", "q-fin.PR")`, `ARXIV_DOWN_PREFIXES = ("math.", "stat.")`.
  - `interest(cand: dict, decided: list[dict], follow: dict) -> dict` returning `{"points": float, "tier": str, "reasons": list[str]}`. Points rounded to 2 places.
  - `rank(cands: list[dict], decided: list[dict], follow: dict) -> list[dict]`: a copy of each candidate with an `"interest"` key, ordered by points (highest first), then `digest` (newest first), then fit (highest first).
- Consumes: a **decided item** is a candidate dict with three extra keys: `"kept": bool`, `"bulk": bool`, `"decided": str` (ISO time). Task 2 produces them.
- Produces, in `store.DEFAULTS`: `"lean_up": ["Asset Allocation", "Private Equity", "Private Credit", "Pension", "Endowment"]` and `"lean_down": ["Generative", "Topological", "Crypto", "Reinforcement", "Portfolio Construction"]`.

Rules (spec, "The score"). Each contributes points and at most one reason:

| Rule | Points | Reason text |
|---|---|---|
| Like | see Global Constraints | at +0.5 or more: `like {k} of {n} similar papers you kept` (`k` kept among the `n` neighbours used); at −0.5 or less: `like papers you dismissed`; otherwise none |
| Verdict | `recommendation == "keep"`: +2; `"skip"`: −1 | `Haiku: keep` / `Haiku: skip` |
| Source | venue starts with "arXiv": +1 if it names a category in `ARXIV_UP`, −2 if one in `ARXIV_DOWN` or starting with an `ARXIV_DOWN_PREFIXES` entry, else 0. Venue blank or containing "ssrn" (any case): 0. Any other venue: +2 | `arXiv {category}` / `arXiv maths section` / the venue name, cut to 40 characters |
| Topic | topic contains a `lean_up` phrase (any case): +1; a `lean_down` phrase: −1; both or neither: 0 | `a topic you keep` / `a topic you pass over` |

Reasons are ordered by the size of their points, largest first; ties keep the order of the table (like, verdict, source, topic). The views show the first three.

Like rule detail: use only decided items whose vector has the same length as the candidate's. Weight of an item is `BULK_WEIGHT` if it is a bulk dismissal, else 1. `base` = weighted kept ÷ weighted total. Neighbours are the `NEIGHBOURS` highest cosines; `share` = Σ(cosine × weight × kept) ÷ Σ(cosine × weight).

- [ ] **Step 1: Write the failing tests** in `tests/test_discovery_taste.py`. Build decided items with a small helper `_d(vector, kept, bulk=False)`. Tests, each asserting on `interest(...)`:

```python
def test_fixed_rules_add_up_and_name_their_reasons():
    c = {"recommendation": "keep", "venue": "The Journal of Portfolio Management",
         "topic": "Strategic Asset Allocation & Capital Market Assumptions"}
    out = taste.interest(c, [], store.DEFAULTS)
    assert out["points"] == 5.0 and out["tier"] == "top"
    assert out["reasons"] == ["Haiku: keep", "The Journal of Portfolio Management", "a topic you keep"]

def test_arxiv_sections_and_ssrn():
    pts = lambda venue: taste.interest({"venue": venue}, [], store.DEFAULTS)["points"]
    assert pts("arXiv q-fin.PM") == 1.0 and pts("arXiv q-fin.MF") == -2.0 and pts("arXiv math.ST") == -2.0
    assert pts("arXiv q-fin.RM") == 0.0 and pts("SSRN") == 0.0 and pts("SSRN Electronic Journal") == 0.0 and pts("") == 0.0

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
    few = [_d([1, 0], True)] * 15 + [_d([0, 1], False)] * 4          # only 4 dismissals
    assert taste.interest({"vector": [1, 0]}, few, store.DEFAULTS)["points"] == 0.0

def test_bulk_dismissals_count_half_in_both_share_and_base():
    def history(bulk):   # near the paper: 6 kept, 4 dismissed; far from it: 4 kept, 6 dismissed
        return ([_d([1, 0], True)] * 6 + [_d([1, 0], False, bulk=bulk)] * 4
                + [_d([0, 1], True)] * 4 + [_d([0, 1], False)] * 6)
    paper = {"vector": [1, 0]}
    assert taste.interest(paper, history(False), store.DEFAULTS)["points"] == 0.8    # share 0.60, base 0.50
    assert taste.interest(paper, history(True), store.DEFAULTS)["points"] == 1.56    # share 6/8, base 10/18

def test_odd_inputs_still_get_a_tier():
    decided = [_d([1, 0], True)] * 12 + [_d([0, 1], False)] * 12 + [_d([], True), _d(None, False), _d([1, 0, 0], True)]
    for c in ({"vector": None}, {"vector": []}, {"vector": [1, 0, 0, 0]}, {"recommendation": None, "fit": "0.6"},
              {"recommendation": "perhaps", "topic": None, "venue": None}):
        assert taste.interest(c, decided, store.DEFAULTS)["tier"] in taste.TIERS

def test_topic_phrases_survive_a_rename_and_follow_settings():
    assert taste.interest({"topic": "Private equity, venture and buyouts"}, [], store.DEFAULTS)["points"] == 1.0
    assert taste.interest({"topic": "Crypto"}, [], {"lean_up": ["crypto"], "lean_down": []})["points"] == 1.0

def test_rank_orders_by_points_then_newest_then_fit():
    cands = [{"id": "a", "digest": "2026-12-01", "fit": 0.9}, {"id": "b", "digest": "2026-12-02", "fit": 0.5},
             {"id": "c", "digest": "2026-12-02", "fit": 0.7}, {"id": "d", "digest": "2026-11-01", "recommendation": "keep"}]
    out = taste.rank(cands, [], store.DEFAULTS)
    assert [c["id"] for c in out] == ["d", "c", "b", "a"] and out[0]["interest"]["tier"] == "middle" and "interest" not in cands[0]
```

- [ ] **Step 2: Run them and see them fail.** `.venv/Scripts/python -m pytest tests/test_discovery_taste.py -q` — expected: import error for `taste`.
- [ ] **Step 3: Add the two settings to `store.DEFAULTS` and write `taste.py`** with the constants, `interest` and `rank` above. `follow.get("lean_up")` falls back to the default list when the key is absent.
- [ ] **Step 4: Run the file, then the suite.** Expected: all pass.
- [ ] **Step 5: Commit** `taste.py`, `store.py`, the test file and the notes line.

---

### Task 2: The history, and marking bulk dismissals

**Files:**
- Modify: `src/research_library/discovery/store.py` (`set_status`; new `decided_candidates`)
- Modify: `src/research_library/discovery/keep.py` (`dismiss_candidates`)
- Test: `tests/test_discovery_store.py`, `tests/test_discovery_keep.py`

**Interfaces:**
- Produces: `store.decided_candidates(root: Path | None = None) -> list[dict]` — one decided item (see Task 1) per ledger entry with status `kept` or `dismissed` whose digest (the one named by the entry's `digest`) lists it, in `candidates` or `sent`, with a non-empty `vector`. Ordered by `decided`, oldest first. Each digest file is read once.
- Produces: `store.set_status(cand_id, status, root=None, zotero_key=None, digest=None, bulk: bool = False)` — stores `"bulk": True` on the entry when set, and removes the key otherwise.
- Produces: `keep.dismiss_candidates(ids=None, all_pending=False, root=None, bulk: bool | None = None)` — `bulk` defaults to `all_pending`.

- [ ] **Step 1: Write the failing tests.**

In `tests/test_discovery_store.py`:

```python
def test_decided_candidates_joins_the_ledger_to_the_digests(tmp_path):
    store.save_digest({"date": "2026-12-01", "candidates": [
        {"id": "k", "title": "Kept", "vector": [1, 0]}, {"id": "d", "title": "Gone", "vector": [0, 1]},
        {"id": "p", "title": "Pending", "vector": [1, 1]}, {"id": "n", "title": "No vector", "vector": []}],
        "sent": [{"id": "s", "title": "Sent in", "vector": [1, 0]}]}, tmp_path)
    store.save_ledger({
        "k": {"status": "kept", "date": "2026-12-03T10:00:00+00:00", "digest": "2026-12-01", "title": "Kept"},
        "d": {"status": "dismissed", "date": "2026-12-02T10:00:00+00:00", "digest": "2026-12-01", "title": "Gone", "bulk": True},
        "s": {"status": "dismissed", "date": "2026-12-04T10:00:00+00:00", "digest": "2026-12-01", "title": "Sent in"},
        "p": {"status": "pending", "date": "2026-12-01T10:00:00+00:00", "digest": "2026-12-01", "title": "Pending"},
        "n": {"status": "kept", "date": "2026-12-05T10:00:00+00:00", "digest": "2026-12-01", "title": "No vector"},
        "x": {"status": "expired", "date": "2026-12-06T10:00:00+00:00", "digest": "2026-12-01", "title": "Expired"},
        "lost": {"status": "kept", "date": "2026-12-07T10:00:00+00:00", "digest": "2026-11-01", "title": "Digest gone"},
        "gone": {"status": "kept", "date": "2026-12-08T10:00:00+00:00", "digest": "2026-12-01", "title": "Not listed"},
        "none": {"status": "kept", "date": "2026-12-09T10:00:00+00:00", "digest": None, "title": "No digest"}}, tmp_path)
    out = store.decided_candidates(tmp_path)
    assert [(c["id"], c["kept"], c["bulk"]) for c in out] == [("d", False, True), ("k", True, False), ("s", False, False)]
    assert out[0]["decided"] == "2026-12-02T10:00:00+00:00" and out[1]["title"] == "Kept"

def test_set_status_records_and_clears_the_bulk_mark(tmp_path):
    store.set_status("a", "dismissed", tmp_path, bulk=True)
    assert store.load_ledger(tmp_path)["a"]["bulk"] is True
    store.set_status("a", "kept", tmp_path)
    assert "bulk" not in store.load_ledger(tmp_path)["a"]
```

In `tests/test_discovery_keep.py`, using that file's existing setup helper for a root with pending candidates: `dismiss_candidates(all_pending=True)` leaves every entry with `bulk` True; `dismiss_candidates([one_id])` leaves no `bulk` key; `dismiss_candidates([one_id], bulk=True)` sets it.

- [ ] **Step 2: Run and see them fail** (`decided_candidates` missing; unexpected keyword `bulk`).
- [ ] **Step 3: Implement** the three changes.
- [ ] **Step 4: Run the two files, then the suite.**
- [ ] **Step 5: Commit.**

---

### Task 3: The inbox view knows the tiers

**Files:**
- Modify: `src/research_library/discovery/inbox.py` (`inbox_view`, `__all__`)
- Test: `tests/test_discovery_inbox.py`

**Interfaces:**
- Consumes: `taste.rank`, `taste.TIERS`.
- Produces: `inbox_view(cands, today, recs=None, topic=None, tiers: set[str] | None = None, decided: list[dict] | None = None, follow: dict | None = None) -> dict`. `decided` defaults to `[]` and `follow` to `store.DEFAULTS`. Existing keys keep their meaning (`groups` is still every shown card by topic, in today's order). Every card gains `"interest"`. New keys:
  - `"top"`: shown top-tier cards, in `taste.rank` order.
  - `"middle_groups"` and `"low_groups"`: `[(topic, cards)]` for the shown cards of that tier, ordered as `groups` is.
  - `"tier_counts"`: `{"top": n, "middle": n, "low": n}` over the whole inbox, before filters (like `total`).
  - `tiers` filters like `recs` does; `None` means all.

- [ ] **Step 1: Write the failing tests** in `tests/test_discovery_inbox.py`, with three pending cards: A (`recommendation: "keep"`, venue a journal → top), B (`recommendation: "keep"` only → middle), C (nothing → low), across two topics.

```python
def test_inbox_view_sorts_cards_into_tiers_and_loses_none():
    view = inbox.inbox_view(CARDS, date(2026, 12, 20))
    assert [c["id"] for c in view["top"]] == ["A"]
    assert [c["id"] for _t, g in view["middle_groups"] for c in g] == ["B"]
    assert [c["id"] for _t, g in view["low_groups"] for c in g] == ["C"]
    assert view["tier_counts"] == {"top": 1, "middle": 1, "low": 1}
    assert sorted(c["id"] for _t, g in view["groups"] for c in g) == ["A", "B", "C"] and view["shown"] == 3
    assert view["top"][0]["interest"]["reasons"][0] == "Haiku: keep"

def test_inbox_view_tier_filter_narrows_what_is_shown_but_not_the_counts():
    view = inbox.inbox_view(CARDS, date(2026, 12, 20), tiers={"low"})
    assert view["top"] == [] and view["shown"] == 1 and view["tier_counts"]["top"] == 1

def test_inbox_view_uses_the_history_it_is_given():
    decided = ([{"vector": [1, 0], "kept": True, "bulk": False, "decided": "2026-12-01"}] * 12
               + [{"vector": [0, 1], "kept": False, "bulk": False, "decided": "2026-12-01"}] * 12)
    bare = [{"id": "V", "title": "Bare", "topic": "T", "digest": "2026-12-19", "vector": [1, 0]}]
    assert inbox.inbox_view(bare, date(2026, 12, 20))["tier_counts"] == {"top": 0, "middle": 0, "low": 1}
    assert inbox.inbox_view(bare, date(2026, 12, 20), decided=decided)["tier_counts"] == {"top": 0, "middle": 1, "low": 0}
```

- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement.** Rank once over the unique cards, then filter and group.
- [ ] **Step 4: Run the file, then the suite.** `build_weekly` still passes because `groups` is unchanged.
- [ ] **Step 5: Commit.**

---

### Task 4: The Inbox page

**Files:**
- Modify: `app.py` (the `mode == "Inbox"` block near line 339 and `render_inbox_card` near line 148)

**Interfaces:**
- Consumes: `inbox.inbox_view(..., tiers=, decided=, follow=)`, `store.decided_candidates`, `store.load_follow`, `keep.dismiss_candidates(..., bulk=True)`.

- [ ] **Step 1: Load the history once per ledger change.** Add a `@st.cache_data` function keyed on the modification time of `seen.json` that returns `discovery_store.decided_candidates()`.
- [ ] **Step 2: Add the "Tier" filter** as a third column beside Recommendation and Topic: a multiselect over `["top", "middle", "low"]`, all selected by default. Pass it, the history and `discovery_store.load_follow()` to both `inbox_view` calls.
- [ ] **Step 3: Lay the page out in three parts** (spec, "Where it shows"):
  - `st.subheader(f"Top picks ({n})")` then each card in `view["top"]`. Omit the heading when there are none.
  - Each `view["middle_groups"]` topic as today's subheader and cards.
  - One closed `st.expander(f"{n} less likely papers")` holding `view["low_groups"]`, omitted when empty.
- [ ] **Step 4: Show the tier on each card.** In `render_inbox_card`, when the card has `interest`: prefix the title line of a top pick with "★ ", and add a caption with the first three reasons joined by " · " directly under the facts line. A card with no reasons gets no extra caption.
- [ ] **Step 5: Mark bulk dismissals.** "Dismiss everything shown" calls `dismiss_candidates(shown_ids, bulk=True)`. Its tick reads `Yes, dismiss all {n} shown` and, when any are low tier, adds ` ({k} of them from the less likely list)`.
- [ ] **Step 6: See it working.** Run the full suite. Then start the app on a spare port with `INBOX_MOVED_URL` unset and the local `.cache` (the PC's copy of the inbox is stale but present), open the Inbox in Chrome and confirm: the Top picks section, a reasons line, the closed expander with its count, the Tier filter changing what is shown. Do not press Keep, Dismiss or "Dismiss everything shown" (Keep writes to Zotero). If the local inbox has nothing pending, say so in the report rather than claiming the page was seen.
- [ ] **Step 7: Commit.**

---

### Task 5: The Saturday email

**Files:**
- Modify: `src/research_library/discovery/weekly.py` (`build_weekly`, `send_weekly`)
- Test: `tests/test_discovery_weekly.py`

**Interfaces:**
- Consumes: `inbox.inbox_view` (Task 3), `store.decided_candidates`, `store.load_follow`.
- Produces: `build_weekly(cands, ledger, today, app_url=None, overview_writer=None, decided=None, follow=None)`; new constant `MAX_TOP = 30`. `send_weekly` passes `store.decided_candidates(root)` and `store.load_follow(root)`.

The email, top to bottom (plain text and HTML carry the same content; every paper string in the HTML still goes through `html.escape`):

1. Counts line, unchanged.
2. "This week in brief", unchanged.
3. **Top picks**: the first `MAX_TOP` of `view["top"]`. Per paper: linked title; the facts line as now (cite, topic, fit, days phrase); the first three reasons joined by " · "; the first sentence of the summary. Then `and {n} more in the Inbox` when cut. Section omitted when there are none.
4. **Worth a look**: the middle tier by topic, one line per paper in today's "New this week" form, with the days phrase added when under 7 days remain.
5. **Less likely**: `- {topic}: {n}` per topic for the low tier, under one line saying they are in the Inbox.
6. Last-week line and footer, unchanged.

The "Recommended to keep", "New this week", "Expiring before next Saturday" and "Everything else" sections are removed; everything they listed is now in 3, 4 or 5. Subject: `Research Library: {n} top picks, {total} waiting` (`1 top pick`; with none, `Research Library: {total} waiting, no top picks`).

- [ ] **Step 1: Rewrite the existing assertions and add tests** in `tests/test_discovery_weekly.py`:
  - a top pick appears under "Top picks" with its reasons line and first sentence; a middle paper under "Worth a look"; a low paper only as a topic count under "Less likely"; every pending title or its topic count is present exactly once across the three sections;
  - 35 top picks give 30 listed and "and 5 more in the Inbox";
  - the three subject forms above;
  - a paper title containing `<b>` is escaped in the HTML (keep the existing test of this);
  - `send_weekly(dry_run=True, root=tmp)` builds from a root whose ledger has decisions, proving the history is passed through.
- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the file, then the suite. Then read the result:** `.venv/Scripts/research-admin weekly --dry-run` prints the email from the local cache; check the three sections read sensibly. (On this PC `INBOX_MOVED_URL` is set, so the command only says the inbox moved; run it with that variable cleared for this one command.)
- [ ] **Step 5: Commit.**

---

### Task 6: The Claude Desktop inbox

**Files:**
- Modify: `src/research_library/discovery/cards.py` (`format_inbox`, `format_candidate`)
- Modify: `src/research_library/discovery/handlers.py` (`handle`, `_get_new_papers`)
- Modify: `src/research_library/tools.py` (the `get_new_papers` tool, near line 393)
- Test: `tests/test_discovery_tools.py`

**Interfaces:**
- Produces: `format_inbox(cands, latest, papers_by_key, decided=None, follow=None, tier: str | None = None)`. `tier` is one of "top", "middle", "low", "all" or `None`.
  - `None`: a "Top picks" section (ranked), then the middle tier by topic, then `Less likely: {n} papers ({topic}: {n}, ...). Ask for tier="low" to list them.`
  - "top", "middle", "low": only that tier, in full. "all": all three in full.
  - Header gains the counts: `Inbox: 41 pending papers (11 top picks, 11 worth a look, 19 less likely)`.
- Produces: `format_candidate` adds a line `Interest: {tier} · {first three reasons}` after the facts line when the card has `interest`. Unchanged otherwise, so `format_digest` output does not change.
- Produces: `get_new_papers` accepts `tier` (enum of the four values) in its schema; its description says top picks come first and the less likely ones are counted. An unknown value is treated as `None`. `tier` is ignored when `date` is given.
- Consumes: `dismiss_new_papers` with `all` already reaches `dismiss_candidates(all_pending=True)`, which Task 2 marks as bulk; no change needed there.

- [ ] **Step 1: Write the failing tests** in `tests/test_discovery_tools.py`: default output has "Top picks" before the middle topic heading, the low paper's title absent and the "Less likely: 1 papers" line present; `tier="low"` lists the low paper in full; `tier="all"` lists all three titles; the header counts; a card shows its `Interest:` line; `handle("get_new_papers", {"tier": "bogus"})` behaves as the default; the tool schema lists the four values.
- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the file, then the suite.**
- [ ] **Step 5: Commit.**

---

### Task 7: The check-up command and the nightly log line

**Files:**
- Modify: `src/research_library/discovery/taste.py` (new `replay`)
- Modify: `src/research_library/cli.py` (new `cmd_taste`, parser entry, the command list in the module docstring)
- Modify: `src/research_library/discovery/run.py` (one log line)
- Modify: `README.md` (the command table; one paragraph on top picks under the discovery section)
- Test: `tests/test_discovery_taste.py`, `tests/test_discovery_cli.py`, `tests/test_discovery_run.py`

**Interfaces:**
- Produces: `taste.SEED_DECISIONS = 60` and `taste.replay(decided: list[dict], follow: dict, seed: int = SEED_DECISIONS) -> dict | None`. Walks `decided` in order; item `i` (from `seed` on) is scored by `interest(item, decided[:i], follow)`. Returns `{"scored": n, "kept": n, "tiers": {"top": {"papers": n, "kept": n}, "middle": {...}, "low": {...}}}`, or `None` when fewer than `seed + 20` decisions.
- Produces: `research-admin taste` — no flags, no writes, no model calls. Prints the table (tier, papers, kept, percentage kept, and an "all" row), or "Too little history to check the tiers yet (N decisions; needs 80)." Then one line: `Pending now: {t} top, {m} middle, {l} low`. On a machine whose inbox has moved it prints `store.moved_message()` and stops, like `discover` and `weekly`.
- Produces: in `run.discover`, after the summaries are written onto the selected candidates and before the digest is saved: `step(f"tiers: {t} top, {m} middle, {l} low")`, from `taste.rank(selected, store.decided_candidates(root), follow)`. Not logged on a dry run (there are no verdicts yet). A failure here is logged as `tiers: could not be worked out ({exc})` and the run carries on.

- [ ] **Step 1: Write the failing tests.**
  - `replay`: 100 decisions built so that kept ones carry `recommendation: "keep"` plus a journal venue (5 points) and dismissed ones carry nothing: every scored kept item is top and every dismissed one low; counts add to 40 scored. 79 decisions return `None`.
  - CLI: with a temp root holding that ledger and its digests, `research-admin taste` exits 0 and prints the top row with `100%`; with a near-empty ledger it prints the too-little-history line; with `INBOX_MOVED_URL` set it prints the moved message.
  - Run: a non-dry `discover` with one selected candidate logs a line starting `tiers: `; a dry run does not; with `store.decided_candidates` patched to raise, the run still returns and logs `tiers: could not be worked out`.
- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement,** then update `README.md`.
- [ ] **Step 4: Run the suite.** Then run `research-admin taste` for real against a copy of the Mini's history: copy `cache/discovery` from the Mini to a scratch folder (read-only use), point the command at it, and compare with the spec's Evidence table. Expect the same shape (top well above 33% kept, low well below), not identical numbers: decisions have been added since.
- [ ] **Step 5: Commit.**

---

## After the last task

- Run the whole suite once more and report the count.
- Report what was not checked: the page against the live inbox on the Mini, and the email as delivered.
- Do not push or deploy; James says when. Deploy needs no data change: the `bulk` mark and the two follow settings are read with defaults.
