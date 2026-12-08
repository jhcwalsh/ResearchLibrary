"""The model calls behind a briefing: which papers bear on the question, the draft, the
claim check and the one rewrite. Every function takes `ask(model, prompt, max_tokens=,
effort=) -> str`, so tests pass a fake and the real one (`Asker`) counts what was spent.
"""
import json

from ..contents import short_cite
from ..llm import HAIKU, SONNET, response_text

# US dollars per million tokens (input, output), from the Claude API price list, Nov 2026.
PRICES = {SONNET: (2.00, 10.00), HAIKU: (0.10, 0.50)}
# One briefing: a ~50k-token Sonnet draft with ~8k out, an optional small rewrite, and about
# 30 Haiku checks of ~4k tokens each. Shown beside the Build button.
ESTIMATE_USD = 0.30


class Asker:
    """Calls Claude and keeps a running total of tokens and cost in `usage`."""

    def __init__(self, client=None):
        if client is None:
            import anthropic
            client = anthropic.Anthropic()
        self.client = client
        self.usage = {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "calls": 0}

    def __call__(self, model: str, prompt: str, max_tokens: int = 16000, effort: str = "medium") -> str:
        # Streamed so a long draft cannot hit the HTTP timeout; thinking counts toward max_tokens.
        with self.client.messages.stream(model=model, max_tokens=max_tokens, output_config={"effort": effort},
                                         messages=[{"role": "user", "content": prompt}]) as stream:
            message = stream.get_final_message()
        used = message.usage
        price_in, price_out = PRICES[model]
        self.usage["input_tokens"] += used.input_tokens
        self.usage["output_tokens"] += used.output_tokens
        self.usage["cost_usd"] += (used.input_tokens * price_in + used.output_tokens * price_out) / 1_000_000
        self.usage["calls"] += 1
        if message.stop_reason == "max_tokens":
            raise RuntimeError(f"the model's reply was cut off at {max_tokens} tokens")
        return response_text(message)


def parse_json(text: str) -> dict:
    """The JSON object in a model reply, with or without a code fence or words around it."""
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            pass
    raise ValueError(f"the model's reply was not JSON: {text[:200]!r}")


def screen(topic: str, keys: list[str], papers: dict, ask) -> list[str]:
    """The keys, in the order given, of the papers that bear on the question."""
    listing = "\n".join(f"[{k}] {papers[k].get('title', '')}\n    {(papers[k].get('abstract') or 'No abstract.')[:700]}"
                        for k in keys)
    prompt = (f"An investor asks: what do we know about \"{topic}\"?\n\n"
              "Below are papers from their library. List the ones that bear on the question: a paper counts if a "
              "careful answer could cite it for a specific point. A paper on a neighbouring subject that never "
              "addresses the question does not count.\n\n"
              f"{listing}\n\n"
              'Reply with JSON only: {"relevant": ["KEY", ...]}')
    wanted = set(parse_json(ask(HAIKU, prompt, max_tokens=2000, effort="low")).get("relevant") or [])
    return [k for k in keys if k in wanted]


_CLAIM = '{"text": "one sentence", "keys": ["KEY"], "support": [{"key": "KEY", "passage": "exact quote"}]}'


def draft(topic: str, sources: dict[str, str], papers: dict, ask) -> dict:
    """A first draft as {"quick": {...}, "detail": {"sections": [...]}}, every claim with keys and quotes."""
    texts = "\n\n".join(f"=== [{k}] {short_cite(papers[k])} ===\n{text}" for k, text in sources.items())
    prompt = (
        f"Write a briefing for an investment professional on: \"{topic}\".\n\n"
        "They have about five minutes to refresh before answering a question on it, and may dig deeper after. "
        "Write only from the papers below, which come from their own library. Each paper is marked with its "
        "key in square brackets.\n\n"
        "Rules:\n"
        "- Every claim cites the key of at least one paper that states it. No claim without a key.\n"
        "- For every claim give, per cited key, one supporting passage copied word for word from that paper's "
        "text below (at least 8 words, one continuous run of text, no ellipses, no joining of separate parts).\n"
        "- Say only what the papers say. If they disagree or the evidence is thin, say that in "
        "thin_or_contested; do not smooth it over. Do not use outside knowledge.\n"
        "- The quick layer (headline, what_we_know, thin_or_contested, papers_to_name) should total 250 to 400 "
        "words: a headline of one short paragraph, 3 to 5 things the papers agree on, 1 to 3 points that are "
        "thin or contested, and 3 to 5 papers to name with a few words on why.\n"
        "- The detail layer is 2 to 5 titled sections, each with claims in the same form, for digging deeper.\n\n"
        "Reply with JSON only, in this shape:\n"
        '{"headline": "...", "what_we_know": [' + _CLAIM + '], "thin_or_contested": [' + _CLAIM + '], '
        '"papers_to_name": [{"key": "KEY", "why": "..."}], '
        '"sections": [{"title": "...", "claims": [' + _CLAIM + ']}]}\n\n'
        f"The papers:\n\n{texts}")
    reply = parse_json(ask(SONNET, prompt, max_tokens=16000, effort="medium"))
    return {
        "quick": {"headline": str(reply.get("headline") or ""),
                  "what_we_know": list(reply.get("what_we_know") or []),
                  "thin_or_contested": list(reply.get("thin_or_contested") or []),
                  "papers_to_name": [p for p in reply.get("papers_to_name") or [] if p.get("key") in sources]},
        "detail": {"sections": [{"title": str(s.get("title") or ""), "claims": list(s.get("claims") or [])}
                                for s in reply.get("sections") or []]},
    }


def judge_with(ask):
    """A `judge(claim_text, source_text)` for verify.check_claim, answered by Haiku."""
    def judge(claim_text: str, source_text: str) -> dict:
        prompt = ("Does the paper text below support the claim?\n\n"
                  f"Claim: {claim_text}\n\n"
                  "Answer \"supported\" only if the text states the claim, in substance and in strength. Answer "
                  "\"partial\" if the text supports a weaker or narrower version (say what is overstated). Answer "
                  "\"unsupported\" if the text does not say it. When supported, copy the one passage that best "
                  "supports it word for word from the text (at least 8 words, one continuous run).\n\n"
                  'Reply with JSON only: {"verdict": "supported" | "partial" | "unsupported", "passage": "...", '
                  '"reason": "one sentence"}\n\n'
                  f"Paper text:\n{source_text}")
        reply = parse_json(ask(HAIKU, prompt, max_tokens=2000, effort="low"))
        verdict = reply.get("verdict") if reply.get("verdict") in ("supported", "partial", "unsupported") else "unsupported"
        return {"verdict": verdict, "passage": str(reply.get("passage") or ""), "reason": str(reply.get("reason") or "")}
    return judge


def rewrite(partials: list[dict], sources: dict[str, str], ask) -> dict[int, dict]:
    """New versions of partly supported claims, keyed by their position in `partials`.

    A claim the model leaves out, because the paper cannot carry any version of it, is absent
    from the result.
    """
    keys = [k for p in partials for k in p["claim"].get("keys") or [] if k in sources]
    texts = "\n\n".join(f"=== [{k}] ===\n{sources[k]}" for k in dict.fromkeys(keys))
    listing = "\n".join(f"{i}. {p['claim'].get('text', '')} (cites {', '.join(p['claim'].get('keys') or [])}). "
                        f"Checker: {p['reason']}" for i, p in enumerate(partials))
    prompt = ("These claims from a research briefing were checked against the papers they cite and found only "
              "partly supported. Rewrite each one so that it says no more than its paper says, keeping it one "
              "sentence. Give a supporting passage copied word for word from that paper's text (at least 8 words, "
              "one continuous run). If a paper cannot support any useful version of a claim, leave that claim out.\n\n"
              f"{listing}\n\n"
              'Reply with JSON only: {"claims": [{"index": 0, "text": "...", "keys": ["KEY"], '
              '"support": [{"key": "KEY", "passage": "..."}]}]}\n\n'
              f"The papers:\n\n{texts}")
    out = {}
    for c in parse_json(ask(SONNET, prompt, max_tokens=8000, effort="medium")).get("claims") or []:
        if isinstance(c.get("index"), int) and 0 <= c["index"] < len(partials):
            out[c["index"]] = {"text": str(c.get("text") or ""), "keys": list(c.get("keys") or []),
                               "support": list(c.get("support") or [])}
    return out
