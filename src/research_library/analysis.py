"""
Library indexing pipeline: fetch all papers → deduplicate → categorise → summarise → cache.
"""
import json
import re
import os
from datetime import datetime
from pathlib import Path

import anthropic
from dotenv import load_dotenv

from .llm import HAIKU, SONNET, response_text

load_dotenv(override=True)

CACHE_PATH = Path(__file__).parent.parent.parent / ".cache" / "library_index.json"


# ── Deduplication ─────────────────────────────────────────────────────────────

def _title_key(title: str) -> str:
    """Normalised title for dedup comparison."""
    return re.sub(r"[^\w\s]", "", title.lower()).strip()[:60]


def _title_keys(title: str) -> list[str]:
    """The keys a title is folded on; two papers sharing either are one paper.

    The first is `_title_key`, left as it is because discovery hashes it into the ids it
    stores. The second is the whole title as letters and digits only, so "Self-Driving",
    "Self Driving" and "Selfdriving" are one title. It is not cut short: long titles that
    part only at the end ("... for Private Equity", "... for Private Real Estate") stay apart.
    """
    return ["60:" + _title_key(title), "all:" + re.sub(r"[\W_]", "", title.lower())]


def deduplicate(papers: list[dict]) -> list[dict]:
    """
    Remove duplicate papers. Strategy:
      1. Exact DOI match → keep the copy with an abstract (or the first seen).
      2. Title match (either of `_title_keys`) → same rule.
    """
    seen_dois: dict[str, int] = {}   # doi → index in `unique`
    seen_titles: dict[str, int] = {} # title key → index in `unique`
    unique: list[dict] = []

    for p in papers:
        doi = p["doi"].strip().lower() if p["doi"] else None
        tkeys = _title_keys(p["title"])

        # Check DOI collision
        if doi and doi in seen_dois:
            existing = unique[seen_dois[doi]]
            # Upgrade to this copy if it has an abstract and the existing one doesn't
            if p["abstract"] and not existing["abstract"]:
                unique[seen_dois[doi]] = p
            continue

        # Check title collision
        hit = next((seen_titles[k] for k in tkeys if k in seen_titles), None)
        if hit is not None:
            if p["abstract"] and not unique[hit]["abstract"]:
                unique[hit] = p
            continue

        # New unique paper
        idx = len(unique)
        unique.append(p)
        if doi:
            seen_dois[doi] = idx
        for k in tkeys:
            seen_titles[k] = idx

    return unique


# ── Categorisation ────────────────────────────────────────────────────────────

def categorize_papers(papers: list[dict]) -> dict[str, list[str]]:
    """
    Use Claude Haiku to assign each paper to a subject category.
    Returns {category_name: [paper_key, ...]}
    """
    client = anthropic.Anthropic()

    # Build a compact listing: key: title | abstract[:150]
    lines = []
    for p in papers:
        abstract_preview = (p["abstract"] or "")[:150].replace("\n", " ")
        lines.append(f'{p["key"]}: {p["title"]} | {abstract_preview}')
    listing = "\n".join(lines)

    prompt = f"""You are organising an academic research library with {len(papers)} papers.

Analyse the titles and abstract previews below and:
1. Identify 12–20 coherent, specific subject categories that capture the main research themes.
   Good categories are specific (e.g. "Regime-Switching & Macro Models") not generic (e.g. "Finance").
   Every paper must fit into exactly one category. Do NOT create an "Uncategorised" category.
2. Assign every single paper key to exactly one category. No paper may be omitted.

Return ONLY valid JSON in this exact structure (no markdown, no explanation):
{{
  "categories": ["Category A", "Category B", ...],
  "assignments": {{"PAPERKEY1": "Category A", "PAPERKEY2": "Category B", ...}}
}}

Papers:
{listing}"""

    # One JSON line per paper outgrew 16K output tokens at ~750 papers, so stream
    # (the SDK requires it for large max_tokens) and keep thinking light.
    with client.messages.stream(
        model=HAIKU,
        max_tokens=64000,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": prompt}],
    ) as stream:
        response = stream.get_final_message()

    raw = response_text(response).strip()
    # Strip markdown fences if present
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-z]*\n?", "", raw)
        raw = re.sub(r"\n?```$", "", raw)

    data = json.loads(raw)
    assignments: dict[str, str] = data["assignments"]

    # Invert: category → [keys]
    categories: dict[str, list[str]] = {}
    for key, cat in assignments.items():
        categories.setdefault(cat, []).append(key)

    # Move any self-labelled "Uncategorised" papers into real categories
    stragglers = categories.pop("Uncategorised", [])

    # Also catch any papers missing from assignments entirely
    assigned_keys = set(assignments.keys())
    stragglers.extend(p["key"] for p in papers if p["key"] not in assigned_keys)

    if stragglers:
        straggler_papers = [p for p in papers if p["key"] in stragglers]
        for key, cat in assign_to_categories(straggler_papers, list(categories)).items():
            categories[cat].append(key)

    return categories


def assign_to_categories(papers: list[dict], category_names: list[str]) -> dict[str, str]:
    """
    Use Claude Haiku to put each paper into one of an existing list of categories.
    Returns {paper_key: category_name}; every paper gets a name from the list.
    """
    if not papers:
        return {}
    client = anthropic.Anthropic()
    paper_lines = "\n".join(
        f'{p["key"]}: {p["title"]} | {(p["abstract"] or "")[:150].replace(chr(10), " ")}'
        for p in papers
    )
    cats_list = "\n".join(f"- {c}" for c in category_names)
    prompt = f"""Assign each paper below to the single best-matching category from this list.
Use the category names exactly as written. Do not invent new categories.
Return ONLY valid JSON: {{"PAPERKEY": "Category Name", ...}}

Categories:
{cats_list}

Papers:
{paper_lines}"""
    with client.messages.stream(
        model=HAIKU,
        max_tokens=64000,  # one JSON line per paper, plus room for thinking
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": prompt}],
    ) as stream:
        response = stream.get_final_message()
    raw = response_text(response).strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-z]*\n?", "", raw)
        raw = re.sub(r"\n?```$", "", raw)
    answer = json.loads(raw)

    known = set(category_names)
    fallback = category_names[0]  # last resort for a missing or invented name
    return {
        p["key"]: answer.get(p["key"]) if answer.get(p["key"]) in known else fallback
        for p in papers
    }


def carry_over_topics(cached: dict | None, papers: list[dict]) -> tuple[dict[str, list[str]], list[dict]]:
    """
    Keep the cached index's topics: each paper already in it stays in its topic.
    Returns ({topic: [keys of papers still in the library]}, [papers new since the cache]).
    Every cached topic is listed, even one whose papers have all gone.
    """
    current = {p["key"] for p in papers}
    categories: dict[str, list[str]] = {}
    seen: set[str] = set()
    for name, cat in ((cached or {}).get("categories") or {}).items():
        keys = [p["key"] for p in cat.get("papers", []) if p["key"] in current and p["key"] not in seen]
        seen.update(keys)
        categories[name] = keys
    new_papers = [p for p in papers if p["key"] not in seen]
    return categories, new_papers


# ── Subcategorisation ─────────────────────────────────────────────────────────

SUBCATEGORY_THRESHOLD = 20


def _subcategorize(cat_name: str, papers: list[dict]) -> dict[str, list[str]]:
    """
    Ask Claude Sonnet to cluster a large category into 3–6 subcategories.
    Returns {subcategory_name: [paper_key, ...]}. Adapted from the standalone
    suggest_subcategories.py script.
    """
    client = anthropic.Anthropic()

    lines = []
    for p in papers:
        abstract = (p.get("abstract") or "")[:120].replace("\n", " ")
        lines.append(f'{p["key"]}: {p["title"]} | {abstract}')

    prompt = f"""You are sub-categorising a group of {len(papers)} academic papers \
that all belong to the parent category "{cat_name}".

Identify 3–6 specific, meaningful subcategories that carve this group into coherent clusters.
Then assign every paper key to exactly one subcategory.

Rules:
- Subcategory names should be specific and descriptive (not generic like "Other" or "Miscellaneous")
- Every paper must be assigned — no paper left out
- Subcategory names should be shorter than the parent category name where possible

Return ONLY valid JSON:
{{
  "subcategories": ["Sub A", "Sub B", ...],
  "assignments": {{"PAPERKEY": "Sub A", ...}}
}}

Papers:
{chr(10).join(lines)}"""

    response = client.messages.create(
        model=SONNET,
        max_tokens=16000,
        output_config={"effort": "medium"},
        messages=[{"role": "user", "content": prompt}],
    )

    raw = response_text(response).strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-z]*\n?", "", raw)
        raw = re.sub(r"\n?```$", "", raw)
    raw = raw.strip()

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if not m:
            return {}
        data = json.loads(m.group(0))

    assignments = data.get("assignments", {})
    subcats: dict[str, list[str]] = {}
    for key, sub in assignments.items():
        subcats.setdefault(sub, []).append(key)

    # Rescue any unassigned paper into the largest subcategory so no paper is lost.
    assigned = set(assignments.keys())
    unassigned = [p["key"] for p in papers if p["key"] not in assigned]
    if unassigned and subcats:
        biggest = max(subcats, key=lambda s: len(subcats[s]))
        subcats[biggest].extend(unassigned)

    return subcats


# ── Summarisation ─────────────────────────────────────────────────────────────

def summarize_category(category: str, papers: list[dict]) -> str:
    """Write a 2–3 sentence summary of a category using paper titles and abstracts."""
    client = anthropic.Anthropic()

    paper_lines = []
    for p in papers:
        authors = ", ".join(p["authors"][:2]) + (" et al." if len(p["authors"]) > 2 else "")
        abstract = (p["abstract"] or "")[:300].replace("\n", " ")
        paper_lines.append(f'- {p["title"]} ({authors}, {p["year"] or "n.d."}): {abstract}')

    listing = "\n".join(paper_lines)

    prompt = f"""Write a 2–3 sentence academic summary of the following group of {len(papers)} papers \
in the category "{category}".

Focus on: what unifies them, the main methodological approaches, and the key research questions addressed.
Be specific and informative, not generic.

Papers:
{listing}"""

    response = client.messages.create(
        model=SONNET,
        max_tokens=4000,  # room for thinking; the prompt keeps the summary to 2-3 sentences
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": prompt}],
    )
    return response_text(response).strip()


# ── Full pipeline ─────────────────────────────────────────────────────────────

def build_index(progress_callback=None, retopic: bool = False) -> dict:
    """
    Full pipeline: fetch → deduplicate → categorise → summarise → cache.

    With a cached index and retopic False, the topic list stays fixed: papers keep
    their topics, only new papers are sorted (into the existing topics), and a topic
    whose papers did not change keeps its summary and subtopics. retopic=True, or
    no cache, works out the topic list from scratch.
    progress_callback(message: str) is called at each stage if provided.
    Returns the index dict.
    """
    from .zotero_client import get_all_papers

    def progress(msg):
        if progress_callback:
            progress_callback(msg)

    progress("Fetching all papers from Zotero...")
    all_papers = get_all_papers()
    progress(f"Fetched {len(all_papers)} items. Deduplicating...")

    unique = deduplicate(all_papers)
    duplicates_removed = len(all_papers) - len(unique)
    progress(f"{len(unique)} unique papers ({duplicates_removed} duplicates removed). Categorising...")

    cached = None if retopic else load_cached_index()
    cached_cats = (cached or {}).get("categories") or {}
    if cached_cats:
        categories, new_papers = carry_over_topics(cached, unique)
        progress(f"Keeping the {len(categories)} existing topics; sorting {len(new_papers)} new papers into them...")
        for key, cat in assign_to_categories(new_papers, sorted(categories)).items():
            categories[cat].append(key)
        emptied = [c for c, keys in categories.items() if not keys]
        for c in emptied:
            del categories[c]
            progress(f"Dropping topic '{c}': none of its papers are left.")
    else:
        categories = categorize_papers(unique)
        progress(f"Identified {len(categories)} categories.")

    # Build a key→paper lookup
    paper_by_key = {p["key"]: p for p in unique}

    index_categories = {}
    for i, (cat_name, keys) in enumerate(sorted(categories.items())):
        cat_papers = [paper_by_key[k] for k in keys if k in paper_by_key]
        old = cached_cats.get(cat_name)
        if old and {p["key"] for p in old.get("papers", [])} == set(keys):
            progress(f"Unchanged '{cat_name}' ({i+1}/{len(categories)}): keeping its summary.")
            summary = old.get("summary", "")
            subcategories = old.get("subcategories") or {}
        else:
            progress(f"Summarising '{cat_name}' ({i+1}/{len(categories)})...")
            summary = summarize_category(cat_name, cat_papers)
            subcategories = {}
            if len(cat_papers) >= SUBCATEGORY_THRESHOLD:
                progress(f"  Subcategorising '{cat_name}' ({len(cat_papers)} papers)...")
                subcategories = _subcategorize(cat_name, cat_papers)

        index_categories[cat_name] = {
            "summary": summary,
            "subcategories": subcategories,
            "papers": [
                {
                    "key": p["key"],
                    "title": p["title"],
                    "authors": p["authors"],
                    "year": p["year"],
                    "abstract": p["abstract"],
                    "doi": p["doi"],
                }
                for p in sorted(cat_papers, key=lambda x: x["year"] or "0000", reverse=True)
            ],
        }

    index = {
        "generated_at": datetime.now().isoformat(),
        "total_fetched": len(all_papers),
        "unique_papers": len(unique),
        "duplicates_removed": duplicates_removed,
        "categories": index_categories,
    }

    write_index_file(index, CACHE_PATH)
    progress("Index saved to cache.")
    return index


def write_index_file(index: dict, path: Path) -> None:
    """Write the index to a temp file beside it and rename, so a reader never sees half of it.

    A rebuild takes a while and the app may load the index, or a keep may rewrite it,
    at any point; with a plain write either could meet a partial file.
    """
    import tempfile

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(index, indent=2))
        os.replace(tmp_name, path)
    except Exception:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def load_cached_index() -> dict | None:
    """Load index from cache if it exists."""
    if CACHE_PATH.exists():
        return json.loads(CACHE_PATH.read_text())
    return None
