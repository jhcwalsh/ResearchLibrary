"""Tests for the model-facing side of briefings: prompts, JSON reading and cost counting. No model is called."""
import json
from types import SimpleNamespace

import pytest

from research_library import llm
from research_library.briefings import write

PAPERS = {"A": {"key": "A", "title": "Momentum Crashes", "authors": ["Daniel, Kent", "Moskowitz, Tobias"], "year": "2016",
                "abstract": "Momentum strategies crash."},
          "B": {"key": "B", "title": "Volatility-Managed Portfolios", "authors": ["Moreira, Alan"], "year": "2017",
                "abstract": "Scaling by volatility helps."}}
SOURCES = {"A": "Momentum Crashes\n\nMomentum strategies crash.", "B": "Volatility-Managed Portfolios\n\nScaling helps."}


def test_parse_json_reads_plain_fenced_and_prefaced_json():
    assert write.parse_json('{"a": 1}') == {"a": 1}
    assert write.parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert write.parse_json('Here it is:\n{"a": {"b": 2}}\nDone.') == {"a": {"b": 2}}


def test_parse_json_raises_on_garbage_with_the_start_of_the_text():
    with pytest.raises(ValueError, match="not JSON.*I cannot"):
        write.parse_json("I cannot do that")


def test_screen_keeps_only_keys_that_were_offered_in_rank_order():
    seen = {}

    def ask(model, prompt, **kw):
        seen.update(model=model, prompt=prompt)
        return json.dumps({"relevant": ["B", "ZZ", "A"]})

    assert write.screen("momentum crashes", ["A", "B"], PAPERS, ask) == ["A", "B"]
    assert seen["model"] == llm.HAIKU and "[A]" in seen["prompt"] and "Momentum strategies crash." in seen["prompt"]


def test_draft_sends_every_source_and_the_length_rule_and_shapes_the_reply():
    seen = {}
    reply = {"headline": "H", "what_we_know": [{"text": "T", "keys": ["A"], "support": [{"key": "A", "passage": "p"}]}],
             "thin_or_contested": [], "papers_to_name": [{"key": "A", "why": "the source"}, {"key": "ZZ", "why": "x"}],
             "sections": [{"title": "S", "claims": []}]}

    def ask(model, prompt, **kw):
        seen.update(model=model, prompt=prompt)
        return json.dumps(reply)

    out = write.draft("momentum crashes", SOURCES, PAPERS, ask)
    assert seen["model"] == llm.SONNET and "250 to 400 words" in seen["prompt"]
    assert all(text in seen["prompt"] for text in SOURCES.values()) and "[A] Daniel & Moskowitz 2016" in seen["prompt"]
    assert out["quick"]["headline"] == "H" and out["quick"]["what_we_know"][0]["keys"] == ["A"]
    assert out["quick"]["papers_to_name"] == [{"key": "A", "why": "the source"}]  # unknown keys dropped
    assert out["detail"]["sections"] == [{"title": "S", "claims": []}]


def test_judge_returns_the_models_verdict_and_treats_nonsense_as_unsupported():
    judge = write.judge_with(lambda model, prompt, **kw: json.dumps({"verdict": "supported", "passage": "q", "reason": ""}))
    assert judge("claim", "source")["verdict"] == "supported"
    odd = write.judge_with(lambda model, prompt, **kw: json.dumps({"verdict": "maybe"}))
    assert odd("claim", "source")["verdict"] == "unsupported"


def test_rewrite_returns_claims_by_position_and_skips_the_ones_the_model_left_out():
    partials = [{"where": "quick.what_we_know", "claim": {"text": "Always doubles.", "keys": ["A"]}, "reason": "roughly"},
                {"where": "detail.sections.0", "claim": {"text": "Other.", "keys": ["B"]}, "reason": "vague"}]
    ask = lambda model, prompt, **kw: json.dumps({"claims": [{"index": 1, "text": "Other, fixed.", "keys": ["B"], "support": []}]})
    assert write.rewrite(partials, SOURCES, ask) == {1: {"text": "Other, fixed.", "keys": ["B"], "support": []}}


class _FakeStream:
    def __init__(self, message):
        self.message = message

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.message


class _FakeClient:
    def __init__(self):
        self.calls = []
        self.messages = SimpleNamespace(stream=self._stream)

    def _stream(self, **kwargs):
        self.calls.append(kwargs)
        block = SimpleNamespace(type="text", text="hello")
        return _FakeStream(SimpleNamespace(stop_reason="end_turn", content=[block],
                                           usage=SimpleNamespace(input_tokens=1_000_000, output_tokens=100_000)))


def test_asker_adds_up_tokens_and_cost_across_calls():
    client = _FakeClient()
    ask = write.Asker(client)
    assert ask(llm.SONNET, "p1") == "hello" and ask(llm.HAIKU, "p2", max_tokens=500, effort="low") == "hello"
    assert ask.usage["input_tokens"] == 2_000_000 and ask.usage["output_tokens"] == 200_000 and ask.usage["calls"] == 2
    assert ask.usage["cost_usd"] == pytest.approx(2.00 + 1.00 + 0.10 + 0.05)
    assert client.calls[1]["max_tokens"] == 500 and client.calls[1]["output_config"] == {"effort": "low"}
    assert "thinking" not in client.calls[0] and "temperature" not in client.calls[0]


def test_asker_says_so_when_the_reply_was_cut_off():
    client = _FakeClient()
    client.messages.stream = lambda **kw: _FakeStream(SimpleNamespace(
        stop_reason="max_tokens", content=[SimpleNamespace(type="text", text='{"half":')],
        usage=SimpleNamespace(input_tokens=10, output_tokens=10)))
    with pytest.raises(RuntimeError, match="cut off"):
        write.Asker(client)(llm.SONNET, "p")
