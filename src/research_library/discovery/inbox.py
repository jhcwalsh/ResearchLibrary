"""The Inbox page's view of the pending papers: pure helpers, no Streamlit.

`inbox_view` filters, groups and orders what `store.pending_candidates` returns;
`keep_message` turns one `keep.keep_candidates` result into a sentence for the page.
"""
import hashlib
import html
import re
from datetime import date

from .run import EXPIRE_DAYS

__all__ = ["EXPIRE_DAYS", "RECS", "clean_title", "days_left", "fit_of", "inbox_view", "keep_message", "rec_of",
           "safe_url", "selection_key"]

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


def inbox_view(cands: list[dict], today: date, recs: set[str] | None = None, topic: str | None = None) -> dict:
    """Counts for the whole inbox, plus the filtered cards grouped by topic.

    Groups run newest paper first; inside a group, newest digest then best fit.
    """
    # A paper sent in again after the run listed it appears twice; the later copy is the newer one.
    unique = {c["id"]: c for c in cands}
    cards = [{**c, "days_left": days_left(c["digest"], today)} for c in unique.values()]
    shown = [c for c in cards
             if (recs is None or rec_of(c) in recs) and (topic is None or _topic_of(c) == topic)]

    by_topic: dict[str, list[dict]] = {}
    for c in shown:
        by_topic.setdefault(_topic_of(c), []).append(c)
    for items in by_topic.values():
        items.sort(key=lambda c: fit_of(c) or 0, reverse=True)
        items.sort(key=lambda c: c["digest"], reverse=True)
    names = sorted(by_topic)
    names.sort(key=lambda t: by_topic[t][0]["digest"], reverse=True)

    return {
        "total": len(cards),
        "expiring": sum(1 for c in cards if c["days_left"] == 0),
        "topics": sorted({_topic_of(c) for c in cards}),
        "groups": [(t, by_topic[t]) for t in names],
        "shown": len(shown),
    }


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
