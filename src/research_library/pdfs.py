"""Which papers have a PDF in Zotero.

The library index does not record attachments, so this keeps its own small file: the keys of
the papers with at least one PDF. One paged Zotero call rebuilds it; the nightly job does that,
and the app's search reads it for the "has a PDF" filter.
"""
import json
from pathlib import Path

from .analysis import CACHE_PATH

PDF_KEYS_PATH = CACHE_PATH.parent / "pdf_keys.json"


def pdf_parent_keys(items: list[dict]) -> list[str]:
    """The keys of the papers that own a PDF among Zotero attachment items, sorted, no repeats."""
    return sorted({i["data"]["parentItem"] for i in items
                   if i["data"].get("contentType") == "application/pdf" and i["data"].get("parentItem")})


def _fetch_attachments() -> list[dict]:
    from .zotero_client import get_client
    zot = get_client()
    return zot.everything(zot.items(itemType="attachment"))


def refresh_pdf_keys(fetch=None, path: Path | None = None) -> int:
    """Rebuild the record from Zotero and return how many papers have a PDF."""
    keys = pdf_parent_keys((fetch or _fetch_attachments)())
    path = path or PDF_KEYS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(keys))
    return len(keys)


def load_pdf_keys(path: Path | None = None) -> set[str] | None:
    """The recorded keys, or None when the record has never been built."""
    path = path or PDF_KEYS_PATH
    return set(json.loads(path.read_text())) if path.exists() else None
