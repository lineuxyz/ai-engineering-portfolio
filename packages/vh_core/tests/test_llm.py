from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from vh_core.config import Settings
from vh_core.llm.anthropic_client import AnthropicLLM
from vh_core.llm.base import LLMError, LLMOutputError, LLMRefusalError, ToolCall, Usage
from vh_core.llm.factory import build_llm
from vh_core.llm.fake import FakeLLM
from vh_core.llm.pricing import UnknownModelPriceError, cost_usd

USER = [{"role": "user", "content": "oi"}]


class Label(BaseModel):
    value: str


def _response(stop_reason="end_turn", content=None, parsed=None):
    return SimpleNamespace(
        stop_reason=stop_reason,
        content=content if content is not None else [SimpleNamespace(type="text", text="olá")],
        parsed_output=parsed,
        usage=SimpleNamespace(
            input_tokens=1_000_000,
            output_tokens=1_000_000,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
        ),
    )


class StubMessages:
    def __init__(self, response):
        self._response = response
        self.create_kwargs = None
        self.parse_kwargs = None

    def create(self, **kwargs):
        self.create_kwargs = kwargs
        return self._response

    def parse(self, **kwargs):
        self.parse_kwargs = kwargs
        return self._response


def _llm(response):
    messages = StubMessages(response)
    return AnthropicLLM(client=SimpleNamespace(messages=messages)), messages


def test_cost_usd_applies_input_and_output_prices():
    usage = Usage(input_tokens=1_000_000, output_tokens=1_000_000)

    assert cost_usd("claude-haiku-5-5", usage) == pytest.approx(0.60)
    assert cost_usd("claude-opus-5-5", usage) == pytest.approx(24.0)


def test_cost_usd_prices_cache_reads_and_writes():
    usage = Usage(cache_read_tokens=1_000_000, cache_write_tokens=1_000_000)

    assert cost_usd("claude-opus-5-5", usage) == pytest.approx(0.20 + 4.00 * 1.25)


def test_cost_usd_refuses_to_guess_an_unknown_model():
    with pytest.raises(UnknownModelPriceError, match="No price registered"):
        cost_usd("mystery-model", Usage(input_tokens=1))


def test_anthropic_text_call_returns_text_cost_and_latency():
    llm, messages = _llm(_response())

    result = llm.complete(model="claude-haiku-5-5", messages=USER, system="sys", effort="low")

    assert result.text == "olá"
    assert result.cost_usd == pytest.approx(0.60)
    assert result.latency_ms >= 0
    assert messages.create_kwargs["system"] == "sys"
    assert messages.create_kwargs["output_config"] == {"effort": "low"}
    assert "temperature" not in messages.create_kwargs
    assert "thinking" not in messages.create_kwargs


def test_anthropic_structured_call_uses_parse_and_returns_the_validated_object():
    llm, messages = _llm(_response(parsed=Label(value="x")))

    result = llm.complete(model="claude-haiku-5-5", messages=USER, schema=Label)

    assert result.parsed == Label(value="x")
    assert messages.parse_kwargs["output_format"] is Label


def test_anthropic_extracts_tool_calls():
    block = SimpleNamespace(type="tool_use", id="t1", name="buscar_pedido", input={"order_id": "a"})
    llm, _ = _llm(_response(stop_reason="tool_use", content=[block]))

    result = llm.complete(model="claude-haiku-5-5", messages=USER, tools=[{"name": "x"}])

    assert result.tool_calls == (ToolCall("t1", "buscar_pedido", {"order_id": "a"}),)
    assert result.raw_content == [block]


def test_anthropic_raises_refusal_error_instead_of_returning_empty_text():
    llm, _ = _llm(_response(stop_reason="refusal", content=[]))

    with pytest.raises(LLMRefusalError):
        llm.complete(model="claude-haiku-5-5", messages=USER)


def test_anthropic_raises_output_error_when_truncated():
    llm, _ = _llm(_response(stop_reason="max_tokens"))

    with pytest.raises(LLMOutputError, match="max_tokens"):
        llm.complete(model="claude-haiku-5-5", messages=USER)


def test_anthropic_raises_output_error_when_schema_did_not_parse():
    llm, _ = _llm(_response(parsed=None))

    with pytest.raises(LLMOutputError, match="schema"):
        llm.complete(model="claude-haiku-5-5", messages=USER, schema=Label)


def test_anthropic_maps_a_truncated_unparseable_structured_answer_to_output_error():
    class TruncatingMessages:
        def parse(self, **kwargs):
            # What the SDK does when the JSON was cut off by max_tokens.
            Label.model_validate_json('{"value": "cut of')

    llm = AnthropicLLM(client=SimpleNamespace(messages=TruncatingMessages()))

    with pytest.raises(LLMOutputError, match="could not be parsed"):
        llm.complete(model="claude-haiku-5-5", messages=USER, schema=Label)


def test_fake_llm_replays_script_in_order_and_records_calls():
    fake = FakeLLM(script=["first", Label(value="second")])

    first = fake.complete(messages=USER)
    second = fake.complete(messages=USER, schema=Label)

    assert first.text == "first"
    assert second.parsed == Label(value="second")
    assert len(fake.calls) == 2


def test_fake_llm_raises_scripted_exceptions():
    fake = FakeLLM(script=[LLMError("down")])

    with pytest.raises(LLMError, match="down"):
        fake.complete(messages=USER)


def test_fake_llm_returns_tool_calls_with_replayable_raw_content():
    call = ToolCall("t1", "listar_casos", {"limit": 5})
    fake = FakeLLM(handler=lambda request: [call])

    result = fake.complete(messages=USER)

    assert result.stop_reason == "tool_use"
    assert result.raw_content[0]["name"] == "listar_casos"


def test_fake_llm_fails_loudly_when_script_runs_out():
    fake = FakeLLM(script=[])

    with pytest.raises(AssertionError, match="script exhausted"):
        fake.complete(messages=USER)


def test_fake_llm_needs_exactly_one_source():
    with pytest.raises(ValueError, match="exactly one"):
        FakeLLM()


def test_build_llm_rejects_unknown_provider():
    with pytest.raises(ValueError, match="Unsupported VH_LLM_PROVIDER"):
        build_llm(Settings(llm_provider="nope"))
