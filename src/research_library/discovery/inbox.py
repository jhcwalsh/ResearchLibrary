"""The Inbox page's view of the pending papers: pure helpers, no Streamlit.

`inbox_view` filters, groups and orders what `store.pending_candidates` returns;
`keep_message` turns one `keep.keep_candidates` result into a sentence for the page.
"""
import hashlib
import html
import re
from datetime import date, datetime

from . import store, taste
from .run import EXPIRE_DAYS

__all__ = ["EXPIRE_DAYS", "RECS", "archive_view", "clean_title", "consider", "days_left", "first_nonempty", "fit_of", "inbox_view", "keep_message", "rec_of",
           "safe_url", "selection_key", "status_caption", "tier_of"]

RECS = ["keep", "maybe", "skip", "none"]


def days_left(digest_date: str, today: date, days: int = EXPIRE_DAYS) -> int:
    """Daily runs left before the paper expires; 0 means the next run takes it."""
    age = (today - date.fromisoformat(digest_date)).days
    return max(0, days - age)


def rec_of(cand: dict) -> str:
    rec = cand.get("recommendation")
    return rec if rec in ("keep", "maybe", "skip") else "none"


def _topic_of(cand: dict) -> str:
    return cand.get("topic") or "Unsorted"


def clean_title(title: str | None) -> str:
    """SSRN and Zotero titles carry HTML tags and entities; show plain text."""
    text = html.unescape(re.sub(r"<[^>]+>", "", title or ""))
    return text.replace("\xa0", " ").strip()


def safe_url(url: str | None) -> str:
    """A web link that cannot end a markdown link early; anything that is not http(s) becomes ""."""
    url = (url or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return ""
    return url.replace(" ", "%20").replace("(", "%28").replace(")", "%29")


def fit_of(cand: dict) -> float | None:
    """The fit score as a number, or None when it is missing or not a number."""
    try:
        return float(cand.get("fit"))
    except (TypeError, ValueError):
        return None


def selection_key(ids: list[str]) -> str:
    """Short stable key for a set of papers, so a confirm tick cannot outlive the list it was for."""
    return hashlib.sha1(",".join(sorted(ids)).encode("utf-8")).hexdigest()[:10]


def _by_topic(cards: list[dict]) -> list[tuple[str, list[dict]]]:
    """Groups run newest paper first; inside a group, newest digest then best fit."""
    by_topic: dict[str, list[dict]] = {}
    for c in cards:
        by_topic.setdefault(_topic_of(c), []).append(c)
    for items in by_topic.values():
        items.sort(key=lambda c: fit_of(c) or 0, reverse=True)
        items.sort(key=lambda c: c["digest"], reverse=True)
    names = sorted(by_topic)
    names.sort(key=lambda t: by_topic[t][0]["digest"], reverse=True)
    return [(t, by_topic[t]) for t in names]


def tier_of(cand: dict) -> str:
    return (cand.get("interest") or {}).get("tier") or "middle"


def inbox_view(cands: list[dict], today: date, recs: set[str] | None = None, topic: str | None = None,
               tiers: set[str] | None = None, decided: list[dict] | None = None, follow: dict | None = None) -> dict:
    """Counts for the whole inbox, plus the filtered cards grouped by topic and sorted into tiers.

    Every card carries `interest` (points, tier, reasons) from `taste`, worked out against
    `decided`, the papers James has already kept or dismissed. `groups` is every shown card;
    `top`, `middle_groups` and `low_groups` are the same cards split by tier, so each shown
    card is in exactly one of the three.
    """
    # A paper sent in again after the run listed it appears twice; the later copy is the newer one.
    unique = {c["id"]: c for c in cands}
    cards = [{**c, "days_left": days_left(c["digest"], today)} for c in unique.values()]
    cards = taste.rank(cards, decided or [], store.DEFAULTS if follow is None else follow)   # best first
    shown = [c for c in cards
             if (recs is None or rec_of(c) in recs) and (topic is None or _topic_of(c) == topic)
             and (tiers is None or tier_of(c) in tiers)]

    return {
        "total": len(cards),
        "expiring": sum(1 for c in cards if c["days_left"] == 0),
        "topics": sorted({_topic_of(c) for c in cards}),
        "groups": _by_topic(shown),
        "shown": len(shown),
        "top": [c for c in shown if tier_of(c) == "top"],
        "middle_groups": _by_topic([c for c in shown if tier_of(c) == "middle"]),
        "low_groups": _by_topic([c for c in shown if tier_of(c) == "low"]),
        "tier_counts": {t: sum(1 for c in cards if tier_of(c) == t) for t in taste.TIERS},
    }


def first_nonempty(dates: list[str], load_digest) -> str | None:
    """The newest date whose digest has any papers; the newest date if none has; None with no dates."""
    for d in dates:
        digest = load_digest(d) or {}
        if digest.get("candidates") or digest.get("sent"):
            return d
    return dates[0] if dates else None


def _local_day(stamp: str, tz=None) -> str:
    """The calendar day of a ledger timestamp (stored in UTC) in `tz`, or in local time; "" if unreadable."""
    try:
        return datetime.fromisoformat(stamp).astimezone(tz).date().isoformat()
    except (TypeError, ValueError):
        return ""


def archive_view(digest: dict, ledger: dict, today: date, tz=None) -> dict:
    """One day's digest with what has happened to each paper since, ordered by topic then fit.

    `tz` is the timezone decisions are dated in; None means this machine's local time.
    """
    day = digest["date"]
    unique = {c["id"]: c for c in list(digest.get("candidates") or []) + list(digest.get("sent") or [])}
    cards = []
    for c in unique.values():
        entry = ledger.get(c["id"]) or {}
        cards.append({**c, "digest": day, "days_left": days_left(day, today),
                      "status": entry.get("status") or "unknown",
                      "decided_on": _local_day(entry.get("date") or "", tz),
                      "zotero_key": entry.get("zotero_key") or None})
    cards.sort(key=lambda c: fit_of(c) or 0, reverse=True)
    cards.sort(key=_topic_of)
    return {"date": day, "stats": digest.get("stats") or {}, "cards": cards}


def status_caption(card: dict) -> str:
    """'Kept 25 Nov · Zotero KEY' and the like for a decided paper; "" while it is pending."""
    status = card.get("status")
    if status == "pending":
        return ""
    if status not in ("kept", "dismissed", "expired"):
        return "Not in the inbox record"
    text = status.capitalize()
    try:
        when = date.fromisoformat(card.get("decided_on") or "")
        text += f" {when.day} {when.strftime('%b')}"
    except ValueError:
        pass
    if status == "kept" and card.get("zotero_key"):
        text += f" · Zotero {card['zotero_key']}"
    return text


def consider(reference: str, consider_reference=None) -> tuple[str, str]:
    """Look one pasted DOI or link up and park it in today's inbox; (level, text) for the page."""
    reference = (reference or "").strip()
    if not reference:
        return "error", "Paste a DOI, arXiv or SSRN link first."
    if consider_reference is None:
        from .keep import consider_reference
    try:
        cand = consider_reference(reference)
    except LookupError as exc:
        return "error", str(exc)
    except Exception as exc:  # a dead page, a stalled API, a missing cache: one sentence, not a traceback
        return "error", f"Could not look that reference up: {type(exc).__name__}: {exc}"
    title = clean_title(cand.get("title")) or "(untitled)"
    if cand.get("owned"):
        key = f" (Zotero {cand['zotero_key']})" if cand.get("zotero_key") else ""
        return "info", f"Already in the library: {title}{key}"
    return "success", f"Added to today's inbox: {title}"


_PDF = {"attached": "PDF attached", "not_found": "no PDF found", "failed": "PDF attach failed"}
_INDEX = {
    "updated": "added to the index",
    "updated_no_vector": "added to the index (no embedding, so not in semantic search until `research-admin embed`)",
    "topic_missing": "will join the app's index at the next `research-admin refresh`",
    "no_index": "will join the app's index at the next `research-admin refresh`",
}


def keep_message(result: dict) -> tuple[str, str]:
    """(level, text) for one keep result; level is success, info or error."""
    status = result.get("status")
    title = clean_title(result.get("title")) or "(unknown)"
    key = result.get("zotero_key")
    if status in ("error", "unknown"):
        return "error", f"{title}: {result.get('message') or 'could not keep this paper.'}"
    if status == "already_kept":
        return "info", f"{title}: Already kept ({key})."

    start = f"Kept in Zotero ({key})" if status == "kept" else f"Already in Zotero ({key})"
    index = result.get("index")
    parts = [start, _PDF.get(result.get("pdf"), ""),
             (result.get("message") or "index update failed") if index == "failed" else _INDEX.get(index, "")]
    text = f"{title}: " + ", ".join(p for p in parts if p) + "."
    return ("success" if status == "kept" else "info"), text
