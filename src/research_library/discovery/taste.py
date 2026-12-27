"""How likely James is to want a pending paper: points from four rules, a tier, and why.

Three rules are fixed (Haiku's verdict, where the paper is from, its topic). One learns:
a paper that sits among papers he kept scores up, among ones he dismissed scores down.
Pure functions: the callers load the history (`store.decided_candidates`) and the settings.
See docs/superpowers/specs/2026-12-26-inbox-top-picks-design.md for the evidence.
"""
import numpy as np

NEIGHBOURS = 10        # decided papers compared with, in the like rule
LIKE_MULTIPLIER = 8.0  # points per unit of (kept share among neighbours - kept share overall)
LIKE_LIMIT = 2.0       # the like rule never moves a paper by more than this
MIN_DECISIONS = 20     # the like rule waits for this many decisions...
MIN_EACH = 5           # ...with at least this many kept and this many dismissed
BULK_WEIGHT = 0.5      # a "dismiss everything shown" dismissal is half a dismissal
TOP_AT = 3.0
LOW_BELOW = 0.5
TIERS = ("top", "middle", "low")
SEED_DECISIONS = 60    # replay: the first decisions only seed the history and are not scored
MIN_SCORED = 20        # replay: fewer scored decisions than this says nothing
ARXIV_UP = ("q-fin.PM", "cs.AI")
ARXIV_DOWN = ("q-fin.MF", "q-fin.ST", "q-fin.CP", "q-fin.PR")
ARXIV_DOWN_PREFIXES = ("math.", "stat.")
LEAN_UP = ["Asset Allocation", "Private Equity", "Private Credit", "Pension", "Endowment"]
LEAN_DOWN = ["Generative", "Topological", "Crypto", "Reinforcement", "Portfolio Construction"]
VENUE_CHARS = 40


def _unit(vector) -> np.ndarray | None:
    """The vector at length one, or None when there is nothing usable in it."""
    try:
        v = np.asarray(vector, dtype=np.float64)
    except (TypeError, ValueError):
        return None
    if v.ndim != 1 or v.size == 0:
        return None
    norm = float(np.linalg.norm(v))
    return v / norm if norm > 0 and np.isfinite(norm) else None


class History:
    """Past decisions made ready for the like rule: one block of unit vectors per vector length.

    Built once by `prepare` and reused for every paper scored, so the cost of a ranking is one
    pass over the history plus one matrix product per paper.
    """

    def __init__(self, groups: dict):
        self.groups = groups   # vector length -> (unit vectors, kept 0/1, weights, position in the history)


def prepare(decided) -> History:
    """`decided` (oldest first) as a History; a History is returned as it is."""
    if isinstance(decided, History):
        return decided
    rows: dict[int, list] = {}
    for pos, d in enumerate(decided or []):
        u = _unit(d.get("vector"))
        if u is not None:
            kept = bool(d.get("kept"))
            rows.setdefault(u.size, []).append((u, 1.0 if kept else 0.0, BULK_WEIGHT if d.get("bulk") and not kept else 1.0, pos))
    return History({size: (np.vstack([r[0] for r in group]), np.array([r[1] for r in group]),
                           np.array([r[2] for r in group]), np.array([r[3] for r in group]))
                    for size, group in rows.items()})


def _like(cand: dict, decided, upto: int | None = None) -> tuple[float, str]:
    """The like rule. `upto` uses only the first `upto` decisions of the history (for `replay`)."""
    mine = _unit(cand.get("vector"))
    group = prepare(decided).groups.get(mine.size) if mine is not None else None
    if group is None:
        return 0.0, ""
    units, kept, weights, pos = group
    if upto is not None:
        n = int(np.searchsorted(pos, upto))   # positions rise, so the earlier decisions are a prefix
        units, kept, weights = units[:n], kept[:n], weights[:n]
    kept_n = int(kept.sum())
    if len(kept) < MIN_DECISIONS or kept_n < MIN_EACH or len(kept) - kept_n < MIN_EACH:
        return 0.0, ""
    base = float((weights * kept).sum() / weights.sum())
    sims = units @ mine
    near = np.argsort(-sims, kind="stable")[:NEIGHBOURS]
    pull = np.clip(sims[near], 0.0, None) * weights[near]
    if pull.sum() <= 0:
        return 0.0, ""
    share = float((pull * kept[near]).sum() / pull.sum())
    points = max(-LIKE_LIMIT, min(LIKE_LIMIT, LIKE_MULTIPLIER * (share - base)))
    if points >= 0.5:
        return points, f"like {int(kept[near].sum())} of {len(near)} similar papers you kept"
    if points <= -0.5:
        return points, "like papers you dismissed"
    return points, ""


def _verdict(cand: dict) -> tuple[float, str]:
    rec = cand.get("recommendation")
    if rec == "keep":
        return 2.0, "Haiku: keep"
    if rec == "skip":
        return -1.0, "Haiku: skip"
    return 0.0, ""


def _source(cand: dict) -> tuple[float, str]:
    venue = str(cand.get("venue") or "").strip()
    if not venue or "ssrn" in venue.lower():
        return 0.0, ""
    if venue.lower().startswith("arxiv"):
        for cat in venue.split()[1:]:
            if cat in ARXIV_UP:
                return 1.0, f"arXiv {cat}"
            if cat in ARXIV_DOWN or cat.startswith(ARXIV_DOWN_PREFIXES):
                return -2.0, "arXiv maths section"
        return 0.0, ""
    return 2.0, venue[:VENUE_CHARS]


def _topic(cand: dict, follow: dict) -> tuple[float, str]:
    topic = str(cand.get("topic") or "").lower()
    up = any(str(p).lower() in topic for p in follow.get("lean_up", LEAN_UP) if p)
    down = any(str(p).lower() in topic for p in follow.get("lean_down", LEAN_DOWN) if p)
    if up and not down:
        return 1.0, "a topic you keep"
    if down and not up:
        return -1.0, "a topic you pass over"
    return 0.0, ""


def tier_of(points: float) -> str:
    return "top" if points >= TOP_AT else ("low" if points < LOW_BELOW else "middle")


def interest(cand: dict, decided, follow: dict, upto: int | None = None) -> dict:
    """Points, tier and reasons (strongest first) for one paper, given the decisions so far.

    `decided` is the list from `store.decided_candidates` or a `History` made from it by `prepare`.
    """
    parts = [_like(cand, decided, upto), _verdict(cand), _source(cand), _topic(cand, follow or {})]
    points = round(sum(p for p, _r in parts), 2)
    reasons = [r for p, r in sorted(parts, key=lambda pr: -abs(pr[0])) if r]   # sorted is stable: ties keep rule order
    return {"points": points, "tier": tier_of(points), "reasons": reasons}


def _fit(cand: dict) -> float:
    try:
        return float(cand.get("fit"))
    except (TypeError, ValueError):
        return 0.0


def rank(cands: list[dict], decided, follow: dict) -> list[dict]:
    """A copy of each paper with its `interest`, best first: points, then newest digest, then fit."""
    decided = prepare(decided)
    out = [{**c, "interest": interest(c, decided, follow)} for c in cands]
    out.sort(key=_fit, reverse=True)
    out.sort(key=lambda c: str(c.get("digest") or ""), reverse=True)
    out.sort(key=lambda c: c["interest"]["points"], reverse=True)
    return out


def replay(decided: list[dict], follow: dict, seed: int = SEED_DECISIONS) -> dict | None:
    """How the tiers would have matched past decisions: each one scored with only the earlier ones.

    `decided` is oldest first. Returns the papers and keeps per tier, or None with too little history.
    """
    if len(decided) < seed + MIN_SCORED:
        return None
    tiers = {t: {"papers": 0, "kept": 0} for t in TIERS}
    history = prepare(decided)
    for i in range(seed, len(decided)):
        row = tiers[interest(decided[i], history, follow, upto=i)["tier"]]
        row["papers"] += 1
        row["kept"] += 1 if decided[i].get("kept") else 0
    return {"scored": len(decided) - seed, "kept": sum(r["kept"] for r in tiers.values()), "tiers": tiers}
