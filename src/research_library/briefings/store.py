"""Where briefings live: one JSON file per briefing under .cache/briefings, plus index.json.

The index lists every briefing (and every build in progress) so listing and lookup never open
the briefing files. Its `status` is the state of the latest build: "fresh", "building" or
"failed". `built_at` is set only once a briefing file exists, so a failed rebuild leaves the
earlier briefing readable.
"""
import json
import os
import re
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from ..analysis import CACHE_PATH
from ..discovery.store import atomic_write_text

BRIEFINGS_DIR = CACHE_PATH.parent / "briefings"
MATCH_FLOOR = 0.80        # similarity between a question and a stored briefing's question
BUILD_TIMEOUT_MIN = 15    # a build older than this is taken to have died
NEAREST = 3
LOCK_WAIT = 20      # seconds to wait for another writer before giving up
LOCK_STALE = 30     # a lock file older than this was left by a process that died


def _root(root: Path | None) -> Path:
    return Path(root) if root else BRIEFINGS_DIR


def slugify(topic: str) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", (topic or "").lower()))[:80].strip("-") or "briefing"


def _write(path: Path, data) -> None:
    atomic_write_text(path, json.dumps(data, indent=1, ensure_ascii=False))


def load_index(root: Path | None = None) -> dict:
    path = _root(root) / "index.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_index(index: dict, root: Path | None = None) -> None:
    _write(_root(root) / "index.json", index)


@contextmanager
def _index_lock(root: Path | None):
    """Hold index.lock while the index is read, changed and written back.

    The web app builds in threads and the command line is another process, so a plain
    read-change-write could lose one writer's update to another's older copy. The lock is a
    file created exclusively, which works across threads and processes on Windows and macOS.
    """
    folder = _root(root)
    folder.mkdir(parents=True, exist_ok=True)
    lock = folder / "index.lock"
    deadline = time.monotonic() + LOCK_WAIT
    while True:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except (FileExistsError, PermissionError):
            try:
                if time.time() - lock.stat().st_mtime > LOCK_STALE:
                    lock.unlink(missing_ok=True)
                    continue
            except OSError:
                pass  # the holder just released it; try again
            if time.monotonic() > deadline:
                raise TimeoutError("the briefings index is locked by another build")
            time.sleep(0.02)
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def load_briefing(slug: str, root: Path | None = None) -> dict | None:
    """The stored briefing, or None when there is none. Raises ValueError if the file is damaged."""
    path = _root(root) / f"{slug}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def save_briefing(briefing: dict, root: Path | None = None) -> None:
    """Store a finished briefing and make its index entry "fresh"."""
    _write(_root(root) / f"{briefing['slug']}.json", briefing)
    prov = briefing.get("provenance") or {}
    with _index_lock(root):
        index = load_index(root)
        index[briefing["slug"]] = {
            "slug": briefing["slug"], "topic": briefing["topic"], "aliases": briefing.get("aliases") or [],
            "built_at": briefing["built_at"], "status": "fresh",
            "papers": len(prov.get("relevant_keys") or []), "pdf_papers": len(prov.get("pdf_keys") or []),
            "question_vector": briefing.get("question_vector") or [],
        }
        save_index(index, root)


def effective_status(entry: dict, now: datetime) -> str:
    """The entry's status, with a build that has run too long read as failed."""
    if entry.get("status") == "building":
        started = datetime.fromisoformat(entry.get("started_at") or "2000-01-01T00:00:00")
        if now - started > timedelta(minutes=BUILD_TIMEOUT_MIN):
            return "failed"
    return entry.get("status") or "failed"


def mark_building(slug: str, topic: str, now: datetime, root: Path | None = None) -> bool:
    """Claim the slug for a build. False when another build of it is still running."""
    with _index_lock(root):
        index = load_index(root)
        entry = index.get(slug) or {"slug": slug, "topic": topic, "aliases": [], "built_at": None}
        if effective_status(entry, now) == "building":
            return False
        entry.update(status="building", started_at=now.isoformat(timespec="seconds"), step="starting")
        entry.pop("error", None)
        index[slug] = entry
        save_index(index, root)
    return True


def mark_step(slug: str, step: str, root: Path | None = None) -> None:
    with _index_lock(root):
        index = load_index(root)
        if slug in index:
            index[slug]["step"] = step
            save_index(index, root)


def mark_failed(slug: str, error: str, root: Path | None = None, removed: list | None = None) -> None:
    """Record a failed build; `removed` keeps the claims that did not survive, so James can see why."""
    with _index_lock(root):
        index = load_index(root)
        if slug in index:
            index[slug].update(status="failed", error=str(error)[:500], removed=removed or [])
            save_index(index, root)


def clear_building(slug: str, root: Path | None = None) -> None:
    """Undo mark_building for a build that ended with nothing to store and nothing wrong."""
    with _index_lock(root):
        index = load_index(root)
        entry = index.get(slug)
        if not entry:
            return
        if entry.get("built_at"):
            entry["status"] = "fresh"
            entry.pop("started_at", None), entry.pop("step", None)
        else:
            del index[slug]
        save_index(index, root)


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def find(topic: str, root: Path | None = None, embed_query=None) -> tuple[str | None, list[dict]]:
    """The slug of the stored briefing that answers `topic`, or None with the nearest few.

    Tried in order: the slug, an alias, the topic's words all appearing in a briefing's topic,
    then similarity between `topic` and each stored question (needs `embed_query`; if that
    fails the search stops at the word match).
    """
    built = {s: e for s, e in load_index(root).items() if e.get("built_at")}
    slug = slugify(topic)
    if slug in built:
        return slug, []
    wanted = " ".join(_words(topic))
    for s, e in built.items():
        if any(" ".join(_words(a)) == wanted for a in e.get("aliases") or []):
            return s, []
    words = set(_words(topic))
    for s, e in built.items():
        if words and words <= set(_words(e.get("topic"))):
            return s, []
    if embed_query is None or not built:
        return None, []
    try:
        qvec = np.asarray(embed_query(topic), dtype=np.float32)
    except Exception:
        return None, []
    scored = []
    for s, e in built.items():
        vec = np.asarray(e.get("question_vector") or [], dtype=np.float32)
        if vec.shape == qvec.shape and len(vec):
            scored.append((float(vec @ qvec), s))
    scored.sort(reverse=True)
    if scored and scored[0][0] >= MATCH_FLOOR:
        return scored[0][1], []
    return None, [{"slug": s, "topic": built[s]["topic"], "built_at": built[s]["built_at"]} for _, s in scored[:NEAREST]]
