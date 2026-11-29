# Inbox Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An "Inbox" page in the Streamlit app that lists pending discovery papers and keeps or dismisses them with a click.

**Architecture:** Pure helpers in `discovery/inbox.py` turn the pending list into a filtered, grouped view and turn a keep result into a sentence. `app.py` renders that view and calls the existing `keep.keep_candidates` / `keep.dismiss_candidates`. Nothing in the daily run or the MCP tools changes.

**Tech Stack:** Python, Streamlit, pytest. No new dependency.

**Spec:** `docs/superpowers/specs/2026-11-28-inbox-page-design.md`

## Global Constraints

- No model calls from the page.
- Keep is the only Zotero write and only follows a click on that paper's Keep button. No "keep all".
- Bulk dismiss needs a confirm tick and dismisses exactly the papers the current filters show.
- Expiry window is `run.EXPIRE_DAYS` (14); do not hard-code 14 elsewhere.
- Tests run offline (`python -m pytest -q`); all existing tests stay green.
- `app.py` imports use the `src.research_library...` prefix; tests import `research_library...`.

## Review Focus

- A candidate with no `recommendation` (summary failed, or a `consider_paper` link): it must still show under the "none" filter, not vanish.
- A candidate with no `topic`: grouped under "Unsorted", as `cards._sections` does.
- A digest older than 14 days that the run has not yet expired: days left must floor at 0, never go negative.
- Titles with `$`, `[`, `]` or HTML entities (`&amp;`, `&nbsp;` appear in SSRN titles): must not break Streamlit markdown or the link.
- A click on Keep for a paper kept a moment ago from Claude Desktop: `already_kept` reads as information, not an error.

---

### Task 1: Inbox helpers

**Files:**
- Create: `src/research_library/discovery/inbox.py`
- Test: `tests/test_discovery_inbox.py`

**Interfaces:**
- Consumes: `run.EXPIRE_DAYS`; candidate dicts as returned by `store.pending_candidates()` (each has `id`, `title`, `digest` "YYYY-MM-DD", and optionally `topic`, `fit`, `recommendation`); result dicts from `keep.keep_candidates` (`status`, `zotero_key`, `pdf`, `index`, `message`, `title`).
- Produces:
  - `RECS = ["keep", "maybe", "skip", "none"]`
  - `days_left(digest_date: str, today: date, days: int = run.EXPIRE_DAYS) -> int`
  - `rec_of(cand: dict) -> str` (the recommendation if it is keep/maybe/skip, else `"none"`)
  - `inbox_view(cands: list[dict], today: date, recs: set[str] | None = None, topic: str | None = None) -> dict` returning `{"total": int, "expiring": int, "topics": list[str], "groups": list[tuple[str, list[dict]]], "shown": int}`. `total`, `expiring` (days left == 0) and `topics` (sorted, all topics present) describe the whole inbox before filters; `groups` and `shown` are after filters. Each card in a group is the candidate plus `"days_left"`. `recs=None` and `topic=None` mean no filter.
  - `keep_message(result: dict) -> tuple[str, str]` returning `(level, text)` with level `"success"`, `"info"` or `"error"`.
  - `clean_title(title: str) -> str`: strips HTML tags, unescapes entities (`html.unescape`), turns non-breaking spaces into spaces and trims.

- [ ] **Step 1: Write the failing tests** in `tests/test_discovery_inbox.py`

```python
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
    assert inbox.inbox_view([], TODAY) == {"total": 0, "expiring": 0, "topics": [], "groups": [], "shown": 0}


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
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv\Scripts\python.exe -m pytest tests/test_discovery_inbox.py -q`
Expected: collection error, `cannot import name 'inbox'`.

- [ ] **Step 3: Implement `inbox.py`** with the signatures above.

Decisions the tests do not fully pin:
- Group order: by the newest `digest` in the group, descending; ties by topic name. Within a group: `digest` descending, then `fit` descending (missing fit counts as 0).
- `keep_message` wording. PDF: `attached` → "PDF attached"; `not_found` → "no PDF found"; `failed` → "PDF attach failed"; `skipped` → nothing. Index: `updated` → "added to the index"; `updated_no_vector` → "added to the index (no embedding, so not in semantic search until `research-admin embed`)"; `topic_missing` or `no_index` → "will join the app's index at the next `research-admin refresh`"; `failed` → the result's `message`. `kept` starts "Kept in Zotero (KEY)"; `already_owned` starts "Already in Zotero (KEY)"; `already_kept` is "Already kept (KEY)."; `error` and `unknown` return the result's `message`.

- [ ] **Step 4: Run to verify they pass**

Run: `.venv\Scripts\python.exe -m pytest tests/test_discovery_inbox.py -q`
Expected: 6 passed.

- [ ] **Step 5: Commit** (with the SESSION_NOTES.md entry; the hook requires it).

### Task 2: The Inbox page

**Files:**
- Modify: `app.py` (sidebar radio at line 38; new `elif mode == "Inbox":` branch after the Contents branch; imports at the top)
- Modify: `README.md` (one line under "Daily paper discovery" saying the app's Inbox page does the same job as "What's new?")

**Interfaces:**
- Consumes: everything Task 1 produces; `store.pending_candidates()`, `store.digest_dates()`, `keep.keep_candidates(ids)`, `keep.dismiss_candidates(ids)`, `cards._nearest_names` is private so use `short_cite` over `cand["nearest"]` keys found in the cached index; `md_safe`, `short_cite`, `load_cached_index` already in `app.py`.

- [ ] **Step 1: Add "Inbox" to the sidebar radio**, second, after "Contents".

- [ ] **Step 2: Render the page.**
  - Header caption: "N pending" plus " · M expire at the next run" when M > 0. With N == 0: `st.info` saying nothing is pending and the latest digest date (or that no digest exists yet), then stop.
  - Filters in two columns: `st.multiselect("Recommendation", inbox.RECS, default=inbox.RECS)` and `st.selectbox("Topic", ["All"] + view["topics"])`.
  - Messages from the last action (kept in `st.session_state["inbox_messages"]` as `(level, text)` pairs) shown above the list, then cleared.
  - Per group `st.subheader(topic)`; per card a bordered `st.container`: title as a markdown link (via `inbox.clean_title`, `md_safe`, `[`→`(`, `]`→`)`; plain bold when there is no `url`), a caption facts line (short cite · venue or source · published · fit 0.00 · recommend: X · N days left, or "expires at the next run" when 0), then summary / no-abstract / summary-unavailable line following `cards.format_candidate`'s fallbacks, "Why it fits", "Nearest owned", and two buttons keyed `keep_<id>` and `dismiss_<id>`.
  - Keep click: `st.spinner`, `keep.keep_candidates([id])`, store `inbox.keep_message(r)` for each result, `st.rerun()`. Dismiss click: `keep.dismiss_candidates([id])`, `st.rerun()`.
  - Foot: `st.checkbox("Yes, dismiss all N shown")` and a `st.button("Dismiss everything shown", disabled=not ticked)` that dismisses the ids in the filtered view, records "Dismissed N papers." and reruns. The checkbox is reset after use.

- [ ] **Step 3: Run the whole suite**

Run: `.venv\Scripts\python.exe -m pytest -q`
Expected: 197 passed (191 before, plus 6).

- [ ] **Step 4: See it in Chrome** at http://localhost:8501: the count matches `store.pending_candidates()`, filters narrow the list, a title with `&amp;` renders cleanly, and Dismiss on one paper James names (or one marked "skip") drops the count by one. Do not click Keep without James saying which paper: it writes to his Zotero.

- [ ] **Step 5: Commit** (with SESSION_NOTES.md).
