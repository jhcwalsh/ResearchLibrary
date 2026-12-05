"""Search inside the PDFs.

Reads each paper's text from Zotero's own full-text index (no PDF download), drops the reference list
and anything that is not prose (tables, garbled extraction), cuts the rest into passages, embeds each passage, and keeps them in two files under .cache: the vectors
(fulltext.npz) and the passages (fulltext_chunks.json). A build only reads papers it has not
seen, so the first run does the whole library and later runs only the new papers.
"""
import json
import re
import time
from pathlib import Path

import numpy as np

from .analysis import CACHE_PATH

FULLTEXT_PATH = CACHE_PATH.parent / "fulltext.npz"
FULLTEXT_TEXT_PATH = CACHE_PATH.parent / "fulltext_chunks.json"

CHUNK_CHARS = 3000      # about 750 tokens: a page or so
MAX_CHARS = 120_000     # per paper, so a book does not swamp the store
EMBED_BATCH = 64        # passages per Voyage request, well inside its token limit
SAVE_EVERY = 25         # papers between saves, so a stopped build keeps its work


def chunk_text(text: str, size: int = CHUNK_CHARS) -> list[str]:
    """Cut text into passages of at most `size` characters, breaking at sentence ends."""
    flat = " ".join(str(text or "").split())
    pieces = []
    for sentence in re.split(r"(?<=[.!?])\s+", flat):
        while len(sentence) > size:
            pieces.append(sentence[:size])
            sentence = sentence[size:]
        if sentence:
            pieces.append(sentence)
    chunks, current = [], ""
    for piece in pieces:
        if current and len(current) + 1 + len(piece) > size:
            chunks.append(current)
            current = piece
        else:
            current = f"{current} {piece}" if current else piece
    if current:
        chunks.append(current)
    return chunks


_REFS = re.compile(r"(?<!\w)(References|REFERENCES|Bibliography|BIBLIOGRAPHY|Works Cited|WORKS CITED)(?=\s+[\[\(A-Z0-9])")


def strip_references(text: str) -> str:
    """The text up to its reference list, so the titles a paper cites do not match searches.

    The list is taken to start at the first "References" (or "Bibliography") heading in the
    back 60% of the paper; an appendix after it is lost with it.
    """
    flat = " ".join(str(text or "").split())
    heading = _REFS.search(flat, int(0.4 * len(flat)))
    return flat[:heading.start()].rstrip() if heading else flat


def is_prose(chunk: str) -> bool:
    """False for tables, number dumps and garbled extraction, which match queries at random."""
    words = chunk.split()
    if not words:
        return False
    lettered = sum(c.isalpha() or c == " " for c in chunk) / len(chunk)
    return lettered >= 0.75 and len(chunk) / len(words) <= 13 and len(set(words)) / len(words) >= 0.3


def pdf_attachments(items: list[dict]) -> dict[str, str]:
    """Paper key -> the key of its first PDF attachment."""
    out: dict[str, str] = {}
    for i in items:
        data = i["data"]
        if data.get("contentType") == "application/pdf" and data.get("parentItem"):
            out.setdefault(data["parentItem"], data["key"])
    return out


def _fetch_zotero_text(att_key: str) -> str:
    from pyzotero.zotero_errors import ResourceNotFoundError
    from .zotero_client import get_client
    try:
        return get_client().fulltext_item(att_key).get("content", "") or ""
    except ResourceNotFoundError:  # Zotero has not indexed this PDF: no text, not a failure
        return ""


def _embed_documents(texts: list[str]) -> np.ndarray:
    from .embeddings import _embed_batch
    out = []
    for i in range(0, len(texts), EMBED_BATCH):
        for attempt in range(4):
            try:
                out.append(_embed_batch(texts[i:i + EMBED_BATCH], input_type="document"))
                break
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(20 * (attempt + 1))  # rate limits clear within a minute
    return np.vstack(out)


def _empty() -> dict:
    return {"done": {}, "keys": [], "texts": [], "vectors": None}


def _read(path: Path, text_path: Path) -> dict:
    if not (path.exists() and text_path.exists()):
        return _empty()
    meta = json.loads(text_path.read_text(encoding="utf-8"))
    vectors = np.load(path, allow_pickle=False)["vectors"].astype(np.float32)
    if len(meta["keys"]) != vectors.shape[0]:  # the two files disagree: start again
        return _empty()
    return {"done": meta["done"], "keys": meta["keys"], "texts": meta["texts"], "vectors": vectors}


def _write(store: dict, path: Path, text_path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    vectors = store["vectors"] if store["vectors"] is not None else np.zeros((0, 0), dtype=np.float32)
    np.savez(path, vectors=vectors.astype(np.float16))  # half the size; plenty for ranking
    text_path.write_text(json.dumps({"done": store["done"], "keys": store["keys"], "texts": store["texts"]}),
                         encoding="utf-8")


def _drop(store: dict, gone: set[str]) -> None:
    keep = [i for i, k in enumerate(store["keys"]) if k not in gone]
    store["keys"] = [store["keys"][i] for i in keep]
    store["texts"] = [store["texts"][i] for i in keep]
    if store["vectors"] is not None:
        store["vectors"] = store["vectors"][keep]
    for k in gone:
        store["done"].pop(k, None)


def build_fulltext(paper_keys: list[str], attachments: dict[str, str], fetch_text=None, embed=None,
                   limit: int | None = None, chunk_chars: int = CHUNK_CHARS, path: Path | None = None,
                   text_path: Path | None = None, progress=None) -> dict:
    """Bring the store up to date with the library.

    `attachments` maps paper key to PDF attachment key. Papers already stored with the same
    PDF are left alone; papers that left the library, or whose PDF changed, are dropped.
    `limit` caps how many papers are read this run. Returns counts.
    """
    fetch_text, embed = fetch_text or _fetch_zotero_text, embed or _embed_documents
    path, text_path = path or FULLTEXT_PATH, text_path or FULLTEXT_TEXT_PATH
    store = _read(path, text_path)

    wanted = {k: attachments[k] for k in paper_keys if k in attachments}
    gone = {k for k, att in store["done"].items() if wanted.get(k) != att}
    _drop(store, gone)
    removed = len(gone - set(wanted))  # a replaced PDF is re-read, not "removed"
    todo = [k for k in wanted if k not in store["done"]]
    if limit is not None:
        todo = todo[:limit]

    added = no_text = failed = 0
    for n, key in enumerate(todo, 1):
        try:
            text = strip_references(fetch_text(wanted[key]) or "")[:MAX_CHARS]
            chunks = [c for c in chunk_text(text, chunk_chars) if is_prose(c)]
            if not chunks:
                no_text += 1  # not recorded, so a later run tries again once Zotero has indexed it
                continue
            vectors = np.asarray(embed(chunks), dtype=np.float32)
            norms = np.linalg.norm(vectors, axis=1, keepdims=True)
            vectors = vectors / np.where(norms == 0, 1.0, norms)
        except Exception as e:
            failed += 1
            if progress:
                progress(f"Full text: {key} failed: {type(e).__name__}: {e}")
            continue
        store["keys"] += [key] * len(chunks)
        store["texts"] += chunks
        store["vectors"] = vectors if store["vectors"] is None or not len(store["vectors"]) \
            else np.vstack([store["vectors"], vectors])
        store["done"][key] = wanted[key]
        added += 1
        if n % SAVE_EVERY == 0:
            _write(store, path, text_path)
            if progress:
                progress(f"Full text: {n}/{len(todo)} papers read...")
    _write(store, path, text_path)
    return {"added": added, "no_text": no_text, "failed": failed, "removed": removed,
            "papers": len(store["done"]), "chunks": len(store["keys"])}


_cached: tuple[float, dict | None] | None = None


def cached_fulltext() -> dict | None:
    """load_fulltext, kept in memory until the store on disk changes (the MCP server's use)."""
    global _cached
    if not FULLTEXT_PATH.exists():
        return None
    stamp = FULLTEXT_PATH.stat().st_mtime
    if _cached is None or _cached[0] != stamp:
        _cached = (stamp, load_fulltext())
    return _cached[1]


def load_fulltext(path: Path | None = None, text_path: Path | None = None) -> dict | None:
    """{"keys": paper key per passage, "texts": passages, "vectors": float32}, or None if never built."""
    store = _read(path or FULLTEXT_PATH, text_path or FULLTEXT_TEXT_PATH)
    if not store["keys"]:
        return None
    return {"keys": store["keys"], "texts": store["texts"], "vectors": store["vectors"]}
