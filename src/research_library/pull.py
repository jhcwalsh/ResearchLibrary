"""Copy the Mini's library files to this machine (`research-admin pull`).

Papers are kept on the Mini, so its index, embeddings and PDF text move ahead of the PC's,
and Claude Desktop reads the PC's. This fetches them over scp. The inbox (discovery/) is not
copied: it lives on the Mini only.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

from .analysis import CACHE_PATH

REQUIRED = ["library_index.json", "embeddings.npz"]  # without both, nothing is replaced
OPTIONAL = ["pdf_keys.json", "topic_summaries.json", "fulltext.npz", "fulltext_chunks.json"]
SCP_TIMEOUT = 300  # seconds per file; the PDF text files are tens of megabytes


def pull_cache(source: str, dest: Path | None = None, run=subprocess.run) -> dict:
    """Fetch each file from `source` (an scp location, user@host:folder) into the cache folder.

    Files arrive beside their targets as <name>.pull and are moved into place only once the
    index and embeddings have both arrived and the index reads as an index. Returns
    {"copied": [...], "missing": [...], "error": str | None, "papers": int | None,
     "briefings": int | None, "briefings_error": str | None}; the briefings are copied only
    after the library files are in place (see pull_briefings).
    """
    dest = Path(dest or CACHE_PATH.parent)
    dest.mkdir(parents=True, exist_ok=True)
    fetched, missing = [], []
    for name in REQUIRED + OPTIONAL:
        tmp = dest / f"{name}.pull"
        result = run(["scp", "-q", f"{source.rstrip('/')}/{name}", str(tmp)],
                     capture_output=True, text=True, timeout=SCP_TIMEOUT)
        (fetched if result.returncode == 0 and tmp.exists() else missing).append(name)

    def give_up(reason: str) -> dict:
        for name in fetched:
            (dest / f"{name}.pull").unlink(missing_ok=True)
        return {"copied": [], "missing": missing, "error": reason, "papers": None,
                "briefings": None, "briefings_error": None}

    lost = [n for n in REQUIRED if n in missing]
    if lost:
        return give_up(f"could not copy {', '.join(lost)} from {source}")
    try:
        index = json.loads((dest / "library_index.json.pull").read_text(encoding="utf-8"))
        papers = sum(len(c["papers"]) for c in index["categories"].values())
    except Exception:
        return give_up("library_index.json arrived but is not a library index")

    for name in fetched:
        os.replace(dest / f"{name}.pull", dest / name)
    count, problem = pull_briefings(source, dest, run)
    return {"copied": fetched, "missing": missing, "error": None, "papers": papers,
            "briefings": count, "briefings_error": problem}


def pull_briefings(source: str, dest: Path, run=subprocess.run) -> tuple[int | None, str | None]:
    """Copy the Mini's briefings folder. Returns (how many, None), (None, None) when the Mini
    has none yet, or (None, reason) when the copy was incomplete and the old folder was kept.

    The index comes first, then each briefing it lists as built, into briefings.pull/. The
    local folder is replaced only when every listed file arrived.
    """
    kept = "the briefings here were left as they were"
    try:
        return _pull_briefings(source, dest, run, kept)
    except Exception as exc:  # scp timing out, a locked file: never lose the library pull to this
        shutil.rmtree(dest / "briefings.pull", ignore_errors=True)
        return None, f"could not copy the briefings ({type(exc).__name__}: {exc}); {kept}"


def _pull_briefings(source: str, dest: Path, run, kept: str) -> tuple[int | None, str | None]:
    remote = f"{source.rstrip('/')}/briefings"
    tmp, final, old = dest / "briefings.pull", dest / "briefings", dest / "briefings.old"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)

    def fetch(name: str) -> bool:
        result = run(["scp", "-q", f"{remote}/{name}", str(tmp / name)], capture_output=True, text=True,
                     timeout=SCP_TIMEOUT)
        return result.returncode == 0 and (tmp / name).exists()

    def stop(count, reason):
        shutil.rmtree(tmp, ignore_errors=True)
        return count, reason

    if not fetch("index.json"):
        return stop(None, None)
    try:
        index = json.loads((tmp / "index.json").read_text(encoding="utf-8"))
        built = {slug: {**entry, "status": "fresh"} for slug, entry in index.items() if entry.get("built_at")}
    except Exception:
        return stop(None, f"the Mini's briefings index could not be read; {kept}")
    lost = [slug for slug in built if not fetch(f"{slug}.json")]
    if lost:
        return stop(None, f"could not copy the briefing {', '.join(lost)}; {kept}")
    # This machine only reads briefings, so a build in progress on the Mini is not carried over.
    (tmp / "index.json").write_text(json.dumps(built, indent=1, ensure_ascii=False), encoding="utf-8")
    # Move the old folder aside, move the new one in, then delete the old one. If the new one
    # cannot be moved in (a file held open on Windows), the old folder goes back.
    shutil.rmtree(old, ignore_errors=True)
    if final.exists():
        os.replace(final, old)
    try:
        os.replace(tmp, final)
    except Exception:
        if old.exists():
            os.replace(old, final)
        raise
    shutil.rmtree(old, ignore_errors=True)
    return len(built), None
