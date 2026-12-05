"""A measured check of the search ranking.

Haiku writes one search question per sampled paper, half from the abstract and half from a
passage in the body of the PDF. Each question is then searched twice, on abstracts only and
with the PDF passages, and we record where the paper it came from lands. The questions are
saved (eval/search_questions.json) so a ranking change can be re-scored on the same set.
"""
import json
import random
from pathlib import Path

from .search import library_search

QUESTIONS_PATH = Path(__file__).parent.parent.parent / "eval" / "search_questions.json"
RANK_DEPTH = 50        # a paper below this counts as not found
MIN_ABSTRACT = 400     # characters; shorter abstracts make vague questions
MIN_PASSAGES = 6       # a paper needs a body to draw a passage from

PROMPT = ("Below is an excerpt from a finance research paper. Write one question that an investor might type "
          "into a search box and that this excerpt answers. Use your own words: do not copy distinctive "
          "phrases, names or numbers from the excerpt. At most 20 words. Reply with the question only.\n\n")


def ask_haiku(text: str, client=None) -> str:
    from .llm import HAIKU, response_text
    if client is None:
        import anthropic
        client = anthropic.Anthropic()
    response = client.messages.create(model=HAIKU, max_tokens=1000, output_config={"effort": "low"},
                                      messages=[{"role": "user", "content": PROMPT + text[:3000]}])
    return " ".join(response_text(response).split())


def make_questions(index: dict, fulltext: dict, ask, n: int = 60, seed: int = 0) -> list[dict]:
    """n questions, one per paper: half from abstracts, half from a passage in the body of a PDF."""
    rng = random.Random(seed)
    papers = {p["key"]: p for c in index["categories"].values() for p in c["papers"]}
    passages: dict[str, list[str]] = {}
    for key, text in zip(fulltext["keys"], fulltext["texts"]):
        passages.setdefault(key, []).append(text)

    with_body = sorted(k for k, v in passages.items() if k in papers and len(v) >= MIN_PASSAGES)
    from_pdf = rng.sample(with_body, min(n // 2, len(with_body)))
    with_abstract = sorted(k for k, p in papers.items()
                           if len(p.get("abstract") or "") >= MIN_ABSTRACT and k not in from_pdf)
    from_abstract = rng.sample(with_abstract, min(n - len(from_pdf), len(with_abstract)))

    out = []
    for key in from_abstract:
        out.append({"question": ask(papers[key]["abstract"]), "key": key, "source": "abstract",
                    "title": papers[key]["title"]})
    for key in from_pdf:
        body = passages[key][1:-1]  # not the first page (title, abstract) or the last
        out.append({"question": ask(rng.choice(body)), "key": key, "source": "pdf", "title": papers[key]["title"]})
    return out


def _rank(results: list[dict], key: str) -> int | None:
    return next((i for i, r in enumerate(results, 1) if r["paper"]["key"] == key), None)


def evaluate(questions: list[dict], index: dict, emb: dict, fulltext: dict | None, embed_query=None) -> list[dict]:
    """Each question with the rank of its paper on abstracts only and with the PDF text."""
    if embed_query is None:
        from .embeddings import _embed_query as embed_query
    rows = []
    for q in questions:
        vec = embed_query(q["question"])
        once = lambda _query, vec=vec: vec  # one embedding, used for both searches
        plain = library_search(q["question"], index, emb, embed_query=once, limit=RANK_DEPTH)["results"]
        deep = library_search(q["question"], index, emb, embed_query=once, limit=RANK_DEPTH,
                              fulltext=fulltext)["results"]
        rows.append({**q, "rank_abstract": _rank(plain, q["key"]), "rank_pdf": _rank(deep, q["key"])})
    return rows


def summarise(ranks: list[int | None]) -> dict:
    """Hits in the top 1, 5 and 10, and the mean reciprocal rank (1.0 = always first)."""
    found = [r for r in ranks if r]
    return {"questions": len(ranks), "top1": sum(r == 1 for r in found), "top5": sum(r <= 5 for r in found),
            "top10": sum(r <= 10 for r in found),
            "mrr": round(sum(1 / r for r in found) / len(ranks), 3) if ranks else 0.0}


def save_questions(questions: list[dict], path: Path | None = None) -> None:
    path = path or QUESTIONS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(questions, indent=1, ensure_ascii=False), encoding="utf-8")


def load_questions(path: Path | None = None) -> list[dict] | None:
    path = path or QUESTIONS_PATH
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
