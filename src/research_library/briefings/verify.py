"""Checking a drafted briefing claim by claim.

Two checks, both needed for a claim to stand. The passage check uses no model: a quoted
passage must appear word for word in the text the cited paper supplied. The support check
asks a model (the `judge`) whether that text supports the claim.
"""
import copy
import re

MIN_PASSAGE_WORDS = 8

_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                         "–": "-", "—": "-", "−": "-", " ": " "})


def normalise(text: str) -> str:
    """Text reduced to what must match: straight quotes and dashes, words split across a
    line rejoined, one space between words, lower case."""
    text = (text or "").translate(_QUOTES)
    text = re.sub(r"-\s+", "", text)  # "vari-\nance" and "vari- ance" both become "variance"
    return " ".join(text.split()).lower()


def passage_ok(passage: str, source: str) -> bool:
    """True when `passage` is at least 8 words and sits word for word in `source`."""
    flat = normalise(passage)
    return len(flat.split()) >= MIN_PASSAGE_WORDS and flat in normalise(source)


def check_claim(claim: dict, sources: dict[str, str], judge) -> dict:
    """{"verdict": "ok" | "partial" | "unsupported", "support": [{key, passage}], "reason": str}.

    `judge(claim_text, source_text)` returns {"verdict": "supported" | "partial" |
    "unsupported", "passage": str, "reason": str}. A claim is "ok" only when, for at least one
    cited paper, the judge says supported and a passage (the judge's or the draft's) passes
    the passage check against that paper.
    """
    keys = [k for k in claim.get("keys") or [] if k in sources]
    if not keys:
        return {"verdict": "unsupported", "support": [], "reason": "cites a paper that was not read for this briefing"}
    support, partial, reasons = [], False, []
    for key in keys:
        try:
            verdict = judge(claim.get("text", ""), sources[key]) or {}
        except Exception as exc:
            reasons.append(f"check failed: {exc}")
            continue
        if verdict.get("reason"):
            reasons.append(verdict["reason"])
        if verdict.get("verdict") == "partial":
            partial = True
        if verdict.get("verdict") != "supported":
            continue
        candidates = [verdict.get("passage") or ""] + [s.get("passage") or "" for s in claim.get("support") or []
                                                         if s.get("key") == key]
        found = next((p for p in candidates if passage_ok(p, sources[key])), None)
        if found:
            support.append({"key": key, "passage": found})
        else:
            reasons.append("no supporting passage could be found word for word in the paper")
    if support:
        return {"verdict": "ok", "support": support, "reason": ""}
    return {"verdict": "partial" if partial else "unsupported", "support": [],
            "reason": "; ".join(dict.fromkeys(reasons)) or "not supported by the cited paper"}


def claim_lists(draft: dict) -> list[tuple[str, list]]:
    """Every list of claims in a briefing with a name saying where it sits."""
    quick = draft.setdefault("quick", {})
    out = [("quick.what_we_know", quick.setdefault("what_we_know", [])),
           ("quick.thin_or_contested", quick.setdefault("thin_or_contested", []))]
    for i, section in enumerate(draft.setdefault("detail", {}).setdefault("sections", [])):
        out.append((f"detail.sections.{i}", section.setdefault("claims", [])))
    return out


def check_all(draft: dict, sources: dict[str, str], judge) -> tuple[dict, list[dict], list[dict]]:
    """(the draft with only standing claims, the partial claims, the removed claims).

    Partial entries are {"where", "claim", "reason"}; removed entries are
    {"text", "keys", "verdict", "reason"}.
    """
    kept = copy.deepcopy(draft)
    partial, removed = [], []
    for where, claims in claim_lists(kept):
        standing = []
        for claim in claims:
            result = check_claim(claim, sources, judge)
            if result["verdict"] == "ok":
                standing.append({"text": claim.get("text", ""), "keys": [s["key"] for s in result["support"]],
                                 "support": result["support"]})
            elif result["verdict"] == "partial":
                partial.append({"where": where, "claim": claim, "reason": result["reason"]})
            else:
                removed.append({"text": claim.get("text", ""), "keys": claim.get("keys") or [],
                                "verdict": "unsupported", "reason": result["reason"]})
        claims[:] = standing
    return kept, partial, removed
