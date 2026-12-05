"""Copy the Mini's library files to this machine (`research-admin pull`).

Papers are kept on the Mini, so its index, embeddings and PDF text move ahead of the PC's,
and Claude Desktop reads the PC's. This fetches them over scp. The inbox (discovery/) is not
copied: it lives on the Mini only.
"""
import json
import os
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
    {"copied": [...], "missing": [...], "error": str | None, "papers": int | None}.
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
        return {"copied": [], "missing": missing, "error": reason, "papers": None}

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
    return {"copied": fetched, "missing": missing, "error": None, "papers": papers}
