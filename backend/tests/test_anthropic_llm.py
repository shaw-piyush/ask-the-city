from types import SimpleNamespace
from unittest.mock import MagicMock

import anthropic
import httpx2
import pytest

from app.llm import (
    ANSWER_TOOL_NAME,
    AnthropicLLM,
    LLMAnswer,
    LLMOutputError,
    LLMUnavailable,
    RepairContext,
    TokenUsage,
)
from app.prompt import build_system_prompt, build_user_message

SCHEMA_CARD = "Table requests_311: request_type VARCHAR, created_at TIMESTAMP"
MODEL = "test-model"

VALID_INPUT = {
    "sql": "SELECT count(*) AS n FROM requests_311",
    "chart_type": "number",
    "x": None,
    "y": "n",
    "series": None,
    "title": "Total requests",
    "explanation": "Counts all rows.",
    "cannot_answer": None,
}


def _response(content, input_tokens=120, output_tokens=45, **cache_fields):
    return SimpleNamespace(
        content=content,
        usage=SimpleNamespace(
            input_tokens=input_tokens, output_tokens=output_tokens, **cache_fields
        ),
    )


def _tool_block(tool_input, name=ANSWER_TOOL_NAME):
    return SimpleNamespace(type="tool_use", id="toolu_1", name=name, input=tool_input)


def _client(response=None, error=None):
    client = MagicMock()
    if error is not None:
        client.messages.create.side_effect = error
    else:
        client.messages.create.return_value = response
    return client


def _request():
    return httpx2.Request("POST", "https://example.invalid/v1/messages")


def test_success_sends_expected_request():
    client = _client(_response([_tool_block(VALID_INPUT)]))
    llm = AnthropicLLM(client, MODEL)

    result = llm.answer("How many requests are there?", SCHEMA_CARD)

    assert result.answer == LLMAnswer.model_validate(VALID_INPUT)
    client.messages.create.assert_called_once()
    kwargs = client.messages.create.call_args.kwargs
    assert kwargs["model"] == MODEL
    assert kwargs["max_tokens"] == 1500
    assert kwargs["timeout"] == 20.0
    assert kwargs["tool_choice"] == {"type": "tool", "name": ANSWER_TOOL_NAME}
    assert kwargs["tools"] == [
        {
            "name": ANSWER_TOOL_NAME,
            "description": kwargs["tools"][0]["description"],
            "input_schema": LLMAnswer.model_json_schema(),
        }
    ]
    assert kwargs["messages"] == [
        {"role": "user", "content": build_user_message("How many requests are there?", None)}
    ]
    system = kwargs["system"]
    assert len(system) == 1
    assert system[0]["type"] == "text"
    assert system[0]["text"] == build_system_prompt(SCHEMA_CARD)


def test_system_prompt_has_cache_breakpoint():
    client = _client(_response([_tool_block(VALID_INPUT)]))
    AnthropicLLM(client, MODEL).answer("q", SCHEMA_CARD)

    system = client.messages.create.call_args.kwargs["system"]
    assert system[-1]["cache_control"] == {"type": "ephemeral"}


def test_custom_limits_are_passed_through():
    client = _client(_response([_tool_block(VALID_INPUT)]))
    AnthropicLLM(client, MODEL, max_tokens=300, timeout_s=5.0).answer("q", SCHEMA_CARD)

    kwargs = client.messages.create.call_args.kwargs
    assert kwargs["max_tokens"] == 300
    assert kwargs["timeout"] == 5.0


def test_repair_context_goes_into_user_message():
    client = _client(_response([_tool_block(VALID_INPUT)]))
    repair = RepairContext(previous_sql="SELECT nope FROM requests_311", error="column nope not found")

    AnthropicLLM(client, MODEL).answer("q", SCHEMA_CARD, repair)

    content = client.messages.create.call_args.kwargs["messages"][0]["content"]
    assert content == build_user_message("q", repair)
    assert "SELECT nope FROM requests_311" in content
    assert "column nope not found" in content


def test_usage_is_mapped_from_response():
    client = _client(_response([_tool_block(VALID_INPUT)], input_tokens=1234, output_tokens=56))

    result = AnthropicLLM(client, MODEL).answer("q", SCHEMA_CARD)

    assert result.usage == TokenUsage(input_tokens=1234, output_tokens=56)
    assert result.usage.cache_read_input_tokens == 0
    assert result.usage.cache_creation_input_tokens == 0


def test_usage_maps_cache_token_counts_separately():
    client = _client(
        _response(
            [_tool_block(VALID_INPUT)],
            input_tokens=30,
            output_tokens=56,
            cache_read_input_tokens=2000,
            cache_creation_input_tokens=150,
        )
    )

    result = AnthropicLLM(client, MODEL).answer("q", SCHEMA_CARD)

    assert result.usage == TokenUsage(
        input_tokens=30,
        output_tokens=56,
        cache_read_input_tokens=2000,
        cache_creation_input_tokens=150,
    )


def test_usage_treats_none_cache_counts_as_zero():
    client = _client(
        _response(
            [_tool_block(VALID_INPUT)],
            input_tokens=30,
            output_tokens=56,
            cache_read_input_tokens=None,
            cache_creation_input_tokens=None,
        )
    )

    result = AnthropicLLM(client, MODEL).answer("q", SCHEMA_CARD)

    assert result.usage.input_tokens == 30
    assert result.usage.cache_read_input_tokens == 0
    assert result.usage.cache_creation_input_tokens == 0


def test_tool_block_found_after_text_block():
    text = SimpleNamespace(type="text", text="Here is the answer.")
    client = _client(_response([text, _tool_block(VALID_INPUT)]))

    result = AnthropicLLM(client, MODEL).answer("q", SCHEMA_CARD)

    assert result.answer.sql == VALID_INPUT["sql"]


def test_malformed_tool_input_raises_output_error():
    bad = dict(VALID_INPUT, chart_type="pie")
    client = _client(_response([_tool_block(bad)]))

    with pytest.raises(LLMOutputError, match="chart_type"):
        AnthropicLLM(client, MODEL).answer("q", SCHEMA_CARD)


def test_tool_input_missing_field_raises_output_error():
    bad = {k: v for k, v in VALID_INPUT.items() if k != "title"}
    client = _client(_response([_tool_block(bad)]))

    with pytest.raises(LLMOutputError, match="title"):
        AnthropicLLM(client, MODEL).answer("q", SCHEMA_CARD)


def test_missing_tool_block_raises_output_error():
    text = SimpleNamespace(type="text", text="I think the answer is 42.")
    client = _client(_response([text]))

    with pytest.raises(LLMOutputError, match="no answer tool call"):
        AnthropicLLM(client, MODEL).answer("q", SCHEMA_CARD)


def test_empty_content_raises_output_error():
    client = _client(_response([]))

    with pytest.raises(LLMOutputError):
        AnthropicLLM(client, MODEL).answer("q", SCHEMA_CARD)


def test_other_tool_name_is_not_accepted():
    client = _client(_response([_tool_block(VALID_INPUT, name="something_else")]))

    with pytest.raises(LLMOutputError):
        AnthropicLLM(client, MODEL).answer("q", SCHEMA_CARD)


def test_timeout_raises_unavailable():
    client = _client(error=anthropic.APITimeoutError(request=_request()))

    with pytest.raises(LLMUnavailable, match="20 seconds"):
        AnthropicLLM(client, MODEL).answer("q", SCHEMA_CARD)
    assert client.messages.create.call_count == 1


def test_connection_error_raises_unavailable():
    client = _client(error=anthropic.APIConnectionError(request=_request()))

    with pytest.raises(LLMUnavailable):
        AnthropicLLM(client, MODEL).answer("q", SCHEMA_CARD)
    assert client.messages.create.call_count == 1


def test_status_error_raises_unavailable():
    response = httpx2.Response(529, request=_request())
    error = anthropic.InternalServerError("overloaded", response=response, body=None)
    client = _client(error=error)

    with pytest.raises(LLMUnavailable):
        AnthropicLLM(client, MODEL).answer("q", SCHEMA_CARD)
    assert client.messages.create.call_count == 1


def test_base_api_error_raises_unavailable():
    error = anthropic.APIError("something went wrong", request=_request(), body=None)
    client = _client(error=error)

    with pytest.raises(LLMUnavailable, match="something went wrong"):
        AnthropicLLM(client, MODEL).answer("q", SCHEMA_CARD)


def test_truncated_answer_raises_clear_output_error():
    # A cut-off tool call arrives with stop_reason "max_tokens" and partial input.
    partial = {"sql": "SELECT count(*) FROM requests_311", "chart_type": "number"}
    response = _response([_tool_block(partial)])
    response.stop_reason = "max_tokens"
    client = _client(response)

    with pytest.raises(LLMOutputError, match="cut off at the 1500-token output limit"):
        AnthropicLLM(client, MODEL).answer("q", SCHEMA_CARD)


def test_complete_answer_with_tool_use_stop_reason_passes():
    response = _response([_tool_block(VALID_INPUT)])
    response.stop_reason = "tool_use"
    client = _client(response)

    result = AnthropicLLM(client, MODEL).answer("q", SCHEMA_CARD)
    assert result.answer.sql == VALID_INPUT["sql"]


def test_invalid_answer_error_carries_billed_usage():
    bad = dict(VALID_INPUT, chart_type="pie")
    client = _client(_response([_tool_block(bad)], input_tokens=300, output_tokens=40,
                               cache_read_input_tokens=8000))
    with pytest.raises(LLMOutputError) as info:
        AnthropicLLM(client, MODEL).answer("q", SCHEMA_CARD)
    assert info.value.usage.input_tokens == 300
    assert info.value.usage.output_tokens == 40
    assert info.value.usage.cache_read_input_tokens == 8000


def test_missing_tool_call_error_carries_billed_usage():
    text = SimpleNamespace(type="text", text="hello")
    client = _client(_response([text], input_tokens=50, output_tokens=5))
    with pytest.raises(LLMOutputError, match="no answer tool call") as info:
        AnthropicLLM(client, MODEL).answer("q", SCHEMA_CARD)
    assert info.value.usage.output_tokens == 5


def test_refusal_with_null_chart_fields_from_the_api():
    refusal = {"sql": None, "chart_type": None, "x": None, "y": None, "series": None,
               "title": None, "explanation": None, "cannot_answer": "No weather data."}
    result = AnthropicLLM(_client(_response([_tool_block(refusal)])), MODEL).answer("q", SCHEMA_CARD)
    assert result.answer.cannot_answer == "No weather data."
