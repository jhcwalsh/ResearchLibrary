"""Files under .cache/discovery/: follow settings, daily digests and the ledger.

follow.json      which topics are followed (all by default, minus `unfollowed`),
                 cached search queries per topic, thresholds, last run time.
digest-DATE.json everything one run found and scored, plus `sent` candidates
                 from consider_paper. Candidates carry their embedding vector
                 so `keep` can update the index without re-embedding.
seen.json        ledger {candidate id: {status, date, digest, title, zotero_key}}
                 with status pending | kept | dismissed | expired. Only candidates
                 that were put in front of James are recorded.
"""
import hashlib
import json
import os
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

from ..analysis import CACHE_PATH as INDEX_CACHE_PATH, _title_key
from ..zotero_client import _normalize_doi

DISCOVERY_DIR = INDEX_CACHE_PATH.parent / "discovery"

DEFAULTS = {
    "unfollowed": [],
    "queries": {},
    "ssrn_bindings": [203],
    # Publishers whose journals are followed whole, by DOI prefix. 10.3905 = pm-research.com.
    "journal_doi_prefixes": ["10.3905"],
    # Calibrated on a 3-day window, 16 Oct 2026: papers with abstracts that belonged scored
    # 0.49-0.61 against the library; title-only SSRN papers score higher across the board and
    # the relevant ones sat at 0.78-0.83. See SESSION_NOTES.md.
    "min_fit": 0.50,
    "min_fit_title_only": 0.76,
    "per_topic": 3,
    "max_total": 15,
    # Topic phrases that add or take off a point in the interest score (discovery/taste.py),
    # matched inside the topic name so they survive a rename. From James's decisions to 26 Dec 2026.
    "lean_up": ["Asset Allocation", "Private Equity", "Private Credit", "Pension", "Endowment"],
    "lean_down": ["Generative", "Topological", "Crypto", "Reinforcement", "Portfolio Construction"],
    "last_run": None,
}


def moved_message(env=None) -> str | None:
    """On a machine whose inbox has moved to the Mini (INBOX_MOVED_URL set), the line to show instead."""
    url = ((os.environ if env is None else env).get("INBOX_MOVED_URL") or "").strip()
    return f"The inbox now lives on the Mini: {url}" if url else None


def _root(root: Path | None) -> Path:
    return Path(root) if root else DISCOVERY_DIR


def _read_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def atomic_write_text(path: Path, text: str) -> None:
    """Write to a sibling temp file and rename, so a crash never leaves a half-written file.

    The temp file gets a name of its own each time: the app and the nightly job can
    write the same file at once, and a shared temp name would let one clobber the other.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _write_json(path: Path, data) -> None:
    atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ── Candidate ids ─────────────────────────────────────────────────────────────

def candidate_id(cand: dict) -> str:
    """Stable 12-hex id: DOI, else arXiv id, else SSRN id, else normalised title."""
    doi = _normalize_doi(cand.get("doi") or "").lower()
    if doi:
        seed = "doi:" + doi
    elif cand.get("arxiv_id"):
        seed = "arxiv:" + str(cand["arxiv_id"])
    elif cand.get("ssrn_id"):
        seed = "ssrn:" + str(cand["ssrn_id"])
    else:
        seed = "title:" + _title_key(cand.get("title") or "")
    return hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]


# ── Follow settings ───────────────────────────────────────────────────────────

def load_follow(root: Path | None = None) -> dict:
    data = _read_json(_root(root) / "follow.json", {})
    return {**DEFAULTS, **data}


def save_follow(follow: dict, root: Path | None = None) -> None:
    """Persist only what differs from DEFAULTS, so a later change to a default takes effect."""
    explicit = {k: v for k, v in follow.items() if k not in DEFAULTS or v != DEFAULTS[k]}
    _write_json(_root(root) / "follow.json", explicit)


def followed_topics(follow: dict, index_topics: list[str]) -> list[str]:
    """Index order, minus the topics James has unfollowed."""
    unfollowed = set(follow.get("unfollowed") or [])
    return [t for t in index_topics if t not in unfollowed]


# ── Ledger ────────────────────────────────────────────────────────────────────

def load_ledger(root: Path | None = None) -> dict:
    return _read_json(_root(root) / "seen.json", {})


def save_ledger(ledger: dict, root: Path | None = None) -> None:
    _write_json(_root(root) / "seen.json", ledger)


def set_status(cand_id: str, status: str, root: Path | None = None, zotero_key: str | None = None,
               digest: str | None = None, bulk: bool = False) -> None:
    """Record a decision. `bulk` marks one made by dismissing a whole list at once, which says
    less about the paper than a single dismissal (the interest score counts it at half weight)."""
    ledger = load_ledger(root)
    entry = ledger.setdefault(cand_id, {"title": "", "digest": None, "zotero_key": None})
    entry["status"] = status
    entry["date"] = _now()
    if bulk:
        entry["bulk"] = True
    else:
        entry.pop("bulk", None)
    if zotero_key:
        entry["zotero_key"] = zotero_key
    if digest:
        entry["digest"] = digest
    save_ledger(ledger, root)


def expire_pending(today: date, days: int = 14, root: Path | None = None) -> int:
    """Pending candidates from digests older than `days` become `expired`."""
    ledger = load_ledger(root)
    expired = 0
    for entry in ledger.values():
        if entry.get("status") != "pending" or not entry.get("digest"):
            continue
        age = (today - date.fromisoformat(entry["digest"])).days
        if age > days:
            entry["status"] = "expired"
            entry["date"] = _now()
            expired += 1
    if expired:
        save_ledger(ledger, root)
    return expired


# ── Digests ───────────────────────────────────────────────────────────────────

def digest_path(date_str: str, root: Path | None = None) -> Path:
    return _root(root) / f"digest-{date_str}.json"


def load_digest(date_str: str, root: Path | None = None) -> dict | None:
    return _read_json(digest_path(date_str, root), None)


def save_digest(digest: dict, root: Path | None = None) -> None:
    _write_json(digest_path(digest["date"], root), digest)


def digest_dates(root: Path | None = None) -> list[str]:
    """Digest dates on disk, newest first."""
    base = _root(root)
    if not base.exists():
        return []
    dates = [p.stem[len("digest-"):] for p in base.glob("digest-*.json")]
    return sorted(dates, reverse=True)


def record_pending(digest: dict, root: Path | None = None) -> None:
    """Every candidate in the digest enters the ledger as pending, unless already known."""
    ledger = load_ledger(root)
    for cand in list(digest.get("candidates", [])) + list(digest.get("sent", [])):
        if cand["id"] in ledger:
            continue
        ledger[cand["id"]] = {"status": "pending", "date": _now(), "digest": digest["date"],
                              "title": cand.get("title", ""), "zotero_key": None}
    save_ledger(ledger, root)


def _candidates_in(digest: dict) -> list[dict]:
    out = []
    for cand in list(digest.get("candidates", [])) + list(digest.get("sent", [])):
        out.append({**cand, "digest": digest["date"]})
    return out


def pending_candidates(root: Path | None = None) -> list[dict]:
    """Candidates still awaiting a decision, newest digest first."""
    ledger = load_ledger(root)
    pending = {cid: e for cid, e in ledger.items() if e.get("status") == "pending"}
    dates = sorted({e["digest"] for e in pending.values() if e.get("digest")}, reverse=True)
    out = []
    for date_str in dates:  # only the digests that still hold something pending
        digest = load_digest(date_str, root) or {}
        out.extend(c for c in _candidates_in(digest)
                   if c["id"] in pending and pending[c["id"]].get("digest") == date_str)
    return out


def decided_candidates(root: Path | None = None) -> list[dict]:
    """The papers James has kept or dismissed, oldest decision first, for the interest score.

    Each is its digest entry plus `kept`, `bulk` and `decided` (when). A decision whose digest
    is gone, no longer lists it, or holds no vector for it is left out.
    """
    by_digest: dict[str, list[tuple[str, dict]]] = {}
    for cid, entry in load_ledger(root).items():
        if entry.get("status") in ("kept", "dismissed") and entry.get("digest"):
            by_digest.setdefault(entry["digest"], []).append((cid, entry))
    out = []
    for date_str, entries in by_digest.items():
        digest = load_digest(date_str, root) or {}
        listed = {c.get("id"): c for c in list(digest.get("candidates") or []) + list(digest.get("sent") or [])}
        for cid, entry in entries:
            cand = listed.get(cid)
            if cand and cand.get("vector"):
                out.append({**cand, "digest": date_str, "kept": entry["status"] == "kept",
                            "bulk": bool(entry.get("bulk")), "decided": entry.get("date") or ""})
    out.sort(key=lambda c: c["decided"])
    return out


def find_candidate(cand_id: str, root: Path | None = None) -> dict | None:
    """The candidate dict (with its digest date) for an id the ledger knows."""
    entry = load_ledger(root).get(cand_id)
    if not entry:
        return None
    dates = [entry["digest"]] if entry.get("digest") else digest_dates(root)
    for date_str in dates:
        digest = load_digest(date_str, root)
        if not digest:
            continue
        for cand in _candidates_in(digest):
            if cand["id"] == cand_id:
                return cand
    return None
