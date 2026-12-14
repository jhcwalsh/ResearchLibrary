"""Fill in the abstracts that Zotero records lack.

Each paper with a blank abstract is tried in two places, in order:

  1. The published record. Crossref is asked by DOI, by SSRN id, or by title; a title hit is
     used only when `same_paper` says it is this paper. Where Crossref knows the paper but
     holds no abstract, OpenAlex is asked for it by DOI.
  2. The paper's own PDF, read from the full-text store. Haiku copies out the abstract the
     paper prints, and the copy is kept only if `copied_from` finds it in the PDF's opening
     pages. Where the paper prints none, Haiku writes a short summary, which is labelled as
     a summary and is only written to Zotero when asked for.

`build_plan` reads and writes nothing but a plan file. `apply_plan` writes that plan to
Zotero, fills only fields that are still blank, and logs what it set. Neither touches the
cached index: `research-admin refresh --force` then `embed --force` picks the changes up.
"""
import html
import json
import re
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlencode

from .analysis import CACHE_PATH, deduplicate
from .briefings.verify import normalise

PLAN_PATH = CACHE_PATH.parent / "abstract-backfill-plan.json"

MIN_ABSTRACT_CHARS = 150   # shorter than this is a teaser or a stub, not an abstract
OPENING_CHARS = 6000       # about two pages: where a paper prints its abstract
MIN_TITLE_WORDS = 5        # a title this long can stand in for a missing author list
PREFIX_WORDS = 6           # a cut-off subtitle: the shorter title must be at least this long
YEAR_SLACK = 3             # working paper to journal version
PAUSE = 1.0                # seconds between papers: Crossref allows one search a second
RETRY_STATUS = {429, 500, 502, 503, 504}  # busy, not broken: wait and ask again
SUMMARY_LABEL = "[Summary written from the PDF; the paper prints no abstract] "
DOI_TYPES = {"journalArticle", "conferencePaper", "preprint"}  # the Zotero types with a DOI field
CROSSREF_SELECT = "DOI,title,subtitle,author,issued,abstract,container-title"

OPENING_SCHEMA = {
    "type": "object",
    "properties": {"kind": {"type": "string", "enum": ["abstract", "summary", "none"]},
                   "text": {"type": "string"}},
    "required": ["kind", "text"],
    "additionalProperties": False,
}
SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {"kind": {"type": "string", "enum": ["summary", "unreadable"]},
                   "text": {"type": "string"}},
    "required": ["kind", "text"],
    "additionalProperties": False,
}


# ── Is it the same paper? ─────────────────────────────────────────────────────

def title_words(title: str | None) -> list[str]:
    """A title as lower-case words: tags (Zotero's <i>), entities, accents and punctuation gone."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", title or ""))
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.findall(r"[a-z0-9]+", text.lower())


def surnames(authors: list[str] | None) -> set[str]:
    """Surnames from 'Last, First' names (a name with no comma gives its last word)."""
    out = set()
    for name in authors or []:
        last = name.split(",")[0] if "," in name else (name.split() or [""])[-1]
        words = title_words(last)
        if words:
            out.add("".join(words))
    return out


def _year(paper: dict) -> int | None:
    match = re.search(r"\b(19|20)\d{2}\b", str(paper.get("year") or ""))
    return int(match.group()) if match else None


def _titles(cand: dict) -> list[list[str]]:
    """A record's title as words, and title plus subtitle where Crossref holds them apart."""
    title, sub = title_words(cand.get("title")), title_words(cand.get("subtitle"))
    return [title, title + sub] if sub else [title]


def same_title(paper: dict, cand: dict) -> bool:
    """True when the two titles are the same words (with or without the record's subtitle)."""
    ours = title_words(paper.get("title"))
    return bool(ours) and ours in _titles(cand)


def same_paper(paper: dict, cand: dict) -> bool:
    """True when a looked-up record is this paper, judged on title, then authors, then year.

    The titles must be the same words. One may be the other cut short (a dropped subtitle),
    but only when both list authors. With authors on both sides one surname must be shared;
    with none to compare, the title must be long enough to be distinctive and the years
    within three (a working paper and its journal version).
    """
    ours = title_words(paper.get("title"))
    if not ours or not title_words(cand.get("title")):
        return False
    mine, yours = surnames(paper.get("authors")), surnames(cand.get("authors"))
    if not same_title(paper, cand):
        def cut(theirs):
            short, long = sorted((ours, theirs), key=len)
            return len(short) >= PREFIX_WORDS and long[:len(short)] == short
        if not (mine and yours and any(cut(t) for t in _titles(cand))):
            return False
    if mine and yours:
        return bool(mine & yours)
    if len(ours) < MIN_TITLE_WORDS:
        return False
    a, b = _year(paper), _year(cand)
    return a is None or b is None or abs(a - b) <= YEAR_SLACK


# ── The published record ──────────────────────────────────────────────────────

# What some sources hold in place of an abstract: numbered author notes ("1. Jane Doe 1. is a
# professor of...", with "{at}" for the @ of an email address) and the reprint-order line.
_NOT_AN_ABSTRACT = re.compile(r"^\d+\.\s|\{at\}|to order reprints", re.IGNORECASE)


def clean_abstract(text: str | None) -> str:
    """An abstract on one line; "" when the text is too short to be one or is not one at all.

    Tags, a leading "Abstract" label, a trailing "TOPICS: ..." list (Portfolio Management
    Research's tags) and a trailing copyright line are removed.
    """
    flat = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text or "")).split())
    flat = re.sub(r"^(?:abstract\b\s*[:.\-–—]?|summary\s*[:.\-–—])\s*", "", flat, flags=re.IGNORECASE)
    flat = re.sub(r"\s*\bTOPICS:.*$", "", flat)
    flat = re.sub(r"\s*(?:Copyright\s*)?©\s*\d{4}[^.]{0,80}\.?$", "", flat)
    if len(flat) < MIN_ABSTRACT_CHARS or _NOT_AN_ABSTRACT.search(flat):
        return ""
    return flat


def _patient(get, sleep, tries: int = 4):
    """`get` that waits and asks again when a service says it is busy (429 or a 5xx)."""
    def fetch(url: str) -> bytes:
        for attempt in range(tries):
            try:
                return get(url)
            except Exception as exc:
                response = getattr(exc, "response", None)
                if getattr(response, "status_code", None) not in RETRY_STATUS or attempt == tries - 1:
                    raise
                wait = str((getattr(response, "headers", None) or {}).get("Retry-After", ""))
                sleep(float(wait) if wait.isdigit() else 2.0 * (attempt + 1))
    return fetch


def _status(exc: Exception) -> int | None:
    return getattr(getattr(exc, "response", None), "status_code", None)


def _mail(mailto: str) -> dict:
    return {"mailto": mailto} if mailto else {}


def _crossref(message: dict) -> dict:
    from .discovery.sources import _clean, _parse_crossref
    cand = _parse_crossref(message)
    cand["subtitle"] = _clean((message.get("subtitle") or [""])[0])
    return cand


def _crossref_by_doi(doi: str, mailto: str, get) -> dict | None:
    """Crossref's record for a DOI; None when it has none (or cannot be reached)."""
    from .discovery.sources import CROSSREF_WORKS
    url = CROSSREF_WORKS + quote(doi, safe="/") + ("?" + urlencode(_mail(mailto)) if mailto else "")
    try:
        return _crossref(json.loads(get(url))["message"])
    except Exception:
        return None


def _crossref_by_title(paper: dict, mailto: str, get) -> list[dict]:
    """The Crossref records that `same_paper` accepts, the one nearest this record first. Errors raise.

    A paper often has two: the working paper (an SSRN DOI) and the journal version. Nearest
    means closest in year, then the journal version, then Crossref's own order.
    """
    from .discovery.sources import SSRN_DOI
    params = {"query.bibliographic": " ".join(title_words(paper.get("title"))), "rows": 5,
              "select": CROSSREF_SELECT, **_mail(mailto)}
    first = sorted(surnames(paper.get("authors")))[:1]
    if first:
        params["query.author"] = first[0]
    items = json.loads(get("https://api.crossref.org/works?" + urlencode(params)))["message"]["items"]
    cands = [c for c in map(_crossref, items) if same_paper(paper, c)]
    year = _year(paper)

    def distance(c):
        theirs = _year(c)
        return (abs(year - theirs) if year and theirs else 0, c["doi"].startswith(SSRN_DOI))

    return sorted(cands, key=distance)  # stable, so ties keep Crossref's order


def _openalex_abstract(doi: str, mailto: str, get) -> str:
    """OpenAlex's abstract for a DOI; "" when it does not know the paper. Other errors raise."""
    from .discovery.sources import OPENALEX_WORKS, rebuild_abstract
    params = {"select": "abstract_inverted_index", **_mail(mailto)}
    try:
        work = json.loads(get(f"{OPENALEX_WORKS}/https://doi.org/{quote(doi, safe='/')}?{urlencode(params)}"))
    except Exception as exc:
        if _status(exc) == 404:
            return ""
        raise
    return rebuild_abstract(work.get("abstract_inverted_index"))


def find_published(paper: dict, mailto: str = "", get=None, sleep=None) -> dict:
    """{"abstract", "doi", "source", "flag", "note"} from the published record; blanks where nothing was found.

    `flag` is set when the DOI on the Zotero record leads to a different title: that record
    is worth a look, and nothing is taken from it. `note` says when OpenAlex could not be
    asked. Errors on the title search raise.
    """
    from .discovery.sources import SSRN_DOI, _SSRN_RE, _http_get
    from .zotero_client import _normalize_doi
    get = _patient(get or _http_get, sleep or time.sleep)
    out = {"abstract": "", "doi": "", "source": "", "flag": "", "note": ""}

    doi = _normalize_doi(paper.get("doi"))
    ssrn = _SSRN_RE.search(paper.get("url") or "")
    cand = None
    if doi:
        cand = _crossref_by_doi(doi, mailto, get)
        if cand and not (same_title(paper, cand) or same_paper(paper, cand)):
            if cand["title"]:  # a record with no title cannot be checked either way
                out["flag"] = f"its DOI {doi} leads to a different title: {cand['title'][:90]!r}"
            cand = None
    elif ssrn:
        cand = _crossref_by_doi(SSRN_DOI + (ssrn.group(1) or ssrn.group(2)), mailto, get)
        if cand and not same_paper(paper, cand):
            cand = None
    cands = [cand] if cand else []
    if not cands and not out["flag"]:
        cands = _crossref_by_title(paper, mailto, get)
    if not cands:
        return out

    out["doi"] = "" if doi else cands[0]["doi"]  # the record nearest this one; its abstract may come from a twin
    for c in cands:
        abstract = clean_abstract(c["abstract"])
        if abstract:
            out["abstract"], out["source"] = abstract, "crossref"
            return out
    for c in cands[:2]:
        if not c["doi"]:
            continue
        try:
            abstract = clean_abstract(_openalex_abstract(c["doi"], mailto, get))
        except Exception as exc:
            abstract, out["note"] = "", f"OpenAlex did not answer ({type(exc).__name__})"
        if abstract:
            out["abstract"], out["source"] = abstract, "openalex"
            return out
    return out


# ── The paper's own PDF ───────────────────────────────────────────────────────

def load_openings(text_path: Path | None = None, chars: int = OPENING_CHARS) -> dict[str, str]:
    """Paper key -> the first `chars` characters of its PDF text, from the full-text store."""
    from .fulltext import FULLTEXT_TEXT_PATH
    path = text_path or FULLTEXT_TEXT_PATH
    if not path.exists():
        return {}
    store = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for key, text in zip(store["keys"], store["texts"]):
        have = out.get(key, "")
        if len(have) < chars:
            out[key] = f"{have} {text}".strip()[:chars]
    return out


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", normalise(text))


def copied_from(text: str, source: str, run: int = 4, floor: float = 0.85) -> bool:
    """True when `text` was copied out of `source`.

    The two are lined up word by word, and at least 85% of the text's words must sit in runs
    of four or more that the source has in the same order. Stricter than "says the same
    thing", looser than word for word, because a PDF's text has merged words and stray
    page headers that a careful copy repairs or steps over.
    """
    from difflib import SequenceMatcher
    words, origin = _tokens(text), _tokens(source)
    if len(words) < 2 * run:
        return False
    blocks = SequenceMatcher(None, words, origin, autojunk=False).get_matching_blocks()
    return sum(b.size for b in blocks if b.size >= run) / len(words) >= floor


def read_opening(client, title: str, opening: str) -> dict:
    """{"kind": "abstract" | "summary" | "none", "text"} from the opening pages of a paper's PDF.

    An "abstract" is the paper's own, copied out and checked against the opening; a copy
    that fails the check is dropped (kind "none"), never kept as if it were the paper's words.

    Haiku is asked twice at most. Its first answer is often "none" for an article it can
    read but that prints no abstract, so on "none" it is asked again for a summary alone
    (`summarise_opening`). The first question is not reworded to stop that: every rewording
    tried turned real abstracts into summaries as well.
    """
    from .discovery.summaries import _ask
    prompt = f"""Below is the opening of a paper or article titled "{title}", as text taken from its PDF.
It may include page headers, author details, download notices and broken words.

If the paper prints an abstract, copy it out exactly, word for word, and stop where it ends.
An abstract is one or two paragraphs near the top that say what the whole paper does and finds.
It is often labelled "Abstract" or "Summary"; practitioner journals print it unlabelled under
the title. Leave out the label, keywords, JEL codes and author notes. Set kind to "abstract".

If the paper prints no abstract but the text shows what it is about, write two to four plain
sentences on what it does and what it finds, using only what this text says. Set kind to "summary".

If the text is not the body of the paper (a cover sheet, a contents page, a garbled scan),
set kind to "none" and leave text empty.

<opening>
{opening}
</opening>"""
    data = _ask(client, prompt, OPENING_SCHEMA)
    kind, text = data.get("kind"), " ".join((data.get("text") or "").split())
    if kind == "abstract":
        text = clean_abstract(text)
        return {"kind": "abstract", "text": text} if text and copied_from(text, opening) else {"kind": "none", "text": ""}
    if kind == "summary":
        return {"kind": "summary", "text": text} if len(text) >= MIN_ABSTRACT_CHARS else {"kind": "none", "text": ""}
    return summarise_opening(client, title, opening)


def summarise_opening(client, title: str, opening: str) -> dict:
    """{"kind": "summary" | "none", "text"}: a summary of a paper from its opening pages."""
    from .discovery.summaries import _ask
    prompt = f"""Below is the opening of a paper or article titled "{title}", as text taken from its PDF.
It may include page headers, author details, download notices and broken words.

Write two to four plain sentences on what it does and what it finds, using only what this
text says. Set kind to "summary".

Set kind to "unreadable", and leave text empty, only when the text cannot be read as the
paper at all: a garbled scan, or nothing but a cover sheet or a contents page.

<opening>
{opening}
</opening>"""
    data = _ask(client, prompt, SUMMARY_SCHEMA)
    text = " ".join((data.get("text") or "").split())
    if data.get("kind") == "summary" and len(text) >= MIN_ABSTRACT_CHARS:
        return {"kind": "summary", "text": text}
    return {"kind": "none", "text": ""}


# ── The plan ──────────────────────────────────────────────────────────────────

def blank_abstracts(papers: list[dict]) -> list[dict]:
    """Papers with no abstract on any copy, one record each.

    Duplicates are folded first, the way the index folds them, so a blank copy whose twin
    has an abstract is left alone: filling it would change which copy the index keeps.
    """
    return [p for p in deduplicate(papers) if not (p.get("abstract") or "").strip()]


def build_plan(papers: list[dict], openings: dict[str, str], client=None, mailto: str = "", get=None,
               limit: int | None = None, progress=None, sleep=None) -> dict:
    """What would be written, and from where. Makes lookups and model calls; writes nothing.

    `client` is an Anthropic client; without one the PDF step is skipped. Returns
    {"generated_at", "entries": [{key, title, kind, source, abstract, doi}], "skipped":
    [{key, title, reason}], "flags": [{key, title, flag}], "openalex_unanswered": n}. An entry's
    kind is "published", "pdf-abstract", "pdf-summary" or "doi" (a DOI was found but no abstract).
    """
    sleep = sleep or time.sleep
    todo = blank_abstracts(papers)
    if limit is not None:
        todo = todo[:limit]
    entries, skipped, flags, unanswered = [], [], [], 0
    for n, p in enumerate(todo, 1):
        entry = {"key": p["key"], "title": p["title"], "kind": "", "source": "", "abstract": "", "doi": ""}
        reason = ""
        try:
            found = find_published(p, mailto, get, sleep)
        except Exception as exc:
            found = {"abstract": "", "doi": "", "source": "", "flag": "", "note": ""}
            reason = f"lookup failed: {type(exc).__name__}"
        sleep(PAUSE)
        if found["flag"]:
            flags.append({"key": p["key"], "title": p["title"], "flag": found["flag"]})
        unanswered += 1 if found["note"] else 0
        entry["doi"] = found["doi"]
        if found["abstract"]:
            entry.update(kind="published", source=found["source"], abstract=found["abstract"])
        elif client is not None and openings.get(p["key"]):
            try:
                read = read_opening(client, p["title"], openings[p["key"]])
            except Exception as exc:
                read, reason = {"kind": "none", "text": ""}, f"could not read the PDF text: {type(exc).__name__}"
            if read["kind"] == "abstract":
                entry.update(kind="pdf-abstract", source="pdf", abstract=read["text"])
            elif read["kind"] == "summary":
                entry.update(kind="pdf-summary", source="pdf", abstract=SUMMARY_LABEL + read["text"])
            else:
                reason = reason or "no published abstract found, and none in the PDF"
        else:
            reason = reason or ("no published abstract found and no PDF text to read" if not openings.get(p["key"])
                                else "no published abstract found (PDF step not run)")
        if not entry["kind"] and entry["doi"]:
            entry["kind"], entry["source"] = "doi", "crossref"
        if entry["kind"]:
            entries.append(entry)
        if not entry["abstract"]:
            skipped.append({"key": p["key"], "title": p["title"], "reason": reason})
        if progress and n % 25 == 0:
            progress(f"{n}/{len(todo)} papers looked up...")
    return {"generated_at": datetime.now().isoformat(timespec="seconds"), "entries": entries,
            "skipped": skipped, "flags": flags, "openalex_unanswered": unanswered}


def plan_counts(plan: dict) -> dict[str, int]:
    """How many entries of each kind, how many DOIs, and how many papers got nothing."""
    counts = {"published": 0, "pdf-abstract": 0, "pdf-summary": 0, "doi": 0}
    for e in plan["entries"]:
        counts[e["kind"]] += 1
    counts["dois"] = sum(1 for e in plan["entries"] if e["doi"])
    counts["skipped"] = len(plan["skipped"])
    counts["flags"] = len(plan["flags"])
    counts["openalex_unanswered"] = plan.get("openalex_unanswered", 0)
    return counts


def save_plan(plan: dict, path: Path | None = None) -> Path:
    path = path or PLAN_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(plan, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def load_plan(path: Path | None = None) -> dict | None:
    path = path or PLAN_PATH
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


# ── Writing to Zotero ─────────────────────────────────────────────────────────

def apply_plan(plan: dict, summaries: bool = False, get_paper=None, update=None, log_path: Path | None = None,
               progress=None, sleep=None) -> dict:
    """Write the plan to Zotero. Only blank fields are filled; nothing is overwritten.

    Summaries (kind "pdf-summary") are held back unless `summaries` is true; the DOI found
    for such a paper is written all the same. A DOI is set only on item types that have
    the field. Every field set is logged to `log_path`
    ({key, title, set}) as it happens, so blanking those fields again undoes the run.
    Returns counts and the log's path (None when nothing was written).
    """
    from . import zotero_client
    get_paper, update = get_paper or zotero_client.get_paper, update or zotero_client.update_paper
    sleep = sleep or time.sleep
    log_path = log_path or CACHE_PATH.parent / f"zotero-abstract-backfill-{datetime.now():%Y%m%d-%H%M%S}.json"
    out = {"abstracts": 0, "dois": 0, "held": 0, "unchanged": 0, "failed": 0, "log": None}
    written: list[dict] = []
    for e in plan["entries"]:
        held = e["kind"] == "pdf-summary" and not summaries
        out["held"] += 1 if held else 0
        if held and not e.get("doi"):
            continue
        try:
            current = get_paper(e["key"])
            fields = {}
            if not held and current and e.get("abstract") and not (current.get("abstract") or "").strip():
                fields["abstract"] = e["abstract"]
            if current and e.get("doi") and not (current.get("doi") or "").strip() \
                    and current.get("item_type") in DOI_TYPES:
                fields["doi"] = e["doi"]
            if not fields:
                out["unchanged"] += 0 if held else 1
                continue
            try:
                update(e["key"], **fields)
            except Exception:
                if set(fields) != {"abstract", "doi"}:
                    raise
                del fields["doi"]  # Zotero refused the pair; the abstract matters more
                update(e["key"], **fields)
        except Exception as exc:
            out["failed"] += 1
            if progress:
                progress(f"{e['key']} failed: {type(exc).__name__}: {exc}")
            continue
        out["abstracts"] += 1 if "abstract" in fields else 0
        out["dois"] += 1 if "doi" in fields else 0
        written.append({"key": e["key"], "title": e["title"], "set": fields})
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(json.dumps(written, indent=2, ensure_ascii=False), encoding="utf-8")
        out["log"] = log_path
        if progress and len(written) % 25 == 0:
            progress(f"{len(written)} papers written...")
        sleep(PAUSE)
    return out
