"""POST /v1/messages: reply shapes, validation and errors."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from .conftest import HEADERS, MakeClient, body

BALANCE_TOOL: dict[str, Any] = {
    "name": "get_balance",
    "description": "Look up a synthetic account balance.",
    "input_schema": {
        "type": "object",
        "properties": {
            "account_id": {"type": "string"},
            "currency": {"type": "string", "enum": ["AED", "USD"]},
            "include_pending": {"type": "boolean"},
            "limit": {"type": "integer"},
            "tags": {"type": "array", "items": {"type": "string"}},
            "optional_note": {"type": "string"},
        },
        "required": ["account_id", "currency", "include_pending", "limit", "tags"],
    },
}


def post(client: TestClient, payload: Any, headers: dict[str, str] | None = None) -> Any:
    return client.post(
        "/v1/messages", json=payload, headers=HEADERS if headers is None else headers
    )


def assert_error(response: Any, status: int, error_type: str, fragment: str = "") -> None:
    assert response.status_code == status, response.text
    payload = response.json()
    assert payload["type"] == "error"
    assert payload["error"]["type"] == error_type
    assert fragment in payload["error"]["message"]
    assert payload["request_id"] == response.headers["request-id"]
    assert payload["request_id"].startswith("req_")


# --- successful replies ---------------------------------------------------------------------


def test_text_reply_has_the_messages_api_shape(client: TestClient) -> None:
    response = post(client, body())
    assert response.status_code == 200
    reply = response.json()
    assert reply["id"].startswith("msg_")
    assert reply["type"] == "message"
    assert reply["role"] == "assistant"
    assert reply["model"] == "claude-haiku-5-5"
    assert reply["stop_reason"] == "end_turn"
    assert reply["stop_sequence"] is None
    assert [block["type"] for block in reply["content"]] == ["text"]
    assert reply["content"][0]["text"].startswith("Mock response to: What is a control tower?")
    usage = reply["usage"]
    assert usage["input_tokens"] > 0
    assert 0 < usage["output_tokens"] <= 256
    assert usage["cache_creation_input_tokens"] == 0
    assert usage["cache_read_input_tokens"] == 0
    assert response.headers["request-id"].startswith("req_")


def test_reply_text_is_deterministic(client: TestClient) -> None:
    first = post(client, body()).json()
    second = post(client, body()).json()
    assert first["content"] == second["content"]
    assert first["usage"] == second["usage"]
    assert first["id"] != second["id"]


def test_thinking_block_comes_first_when_enabled(make_client: MakeClient) -> None:
    reply = post(make_client(), body()).json()
    assert [block["type"] for block in reply["content"]] == ["thinking", "text"]
    assert reply["content"][0]["thinking"] == ""
    assert reply["content"][0]["signature"]


def test_bearer_token_is_accepted(client: TestClient) -> None:
    headers = {"authorization": "Bearer test-key", "anthropic-version": "2023-06-01"}
    assert post(client, body(), headers).status_code == 200


def test_max_tokens_truncates_and_reports_it(client: TestClient) -> None:
    reply = post(client, body(max_tokens=3)).json()
    assert reply["stop_reason"] == "max_tokens"
    assert reply["usage"]["output_tokens"] == 3
    assert len(reply["content"][0]["text"]) <= 12


def test_earliest_stop_sequence_wins(client: TestClient) -> None:
    reply = post(client, body("alpha beta", stop_sequences=["beta", "alpha"])).json()
    assert reply["stop_reason"] == "stop_sequence"
    assert reply["stop_sequence"] == "alpha"
    assert reply["content"][0]["text"] == "Mock response to: "


def test_system_prompt_and_block_content_are_counted(client: TestClient) -> None:
    plain = post(client, body()).json()["usage"]["input_tokens"]
    blocks = body(system=[{"type": "text", "text": "You are a bank assistant. " * 20}])
    blocks["messages"][0]["content"] = [{"type": "text", "text": "What is a control tower?"}]
    assert post(client, blocks).json()["usage"]["input_tokens"] > plain


# --- tool use -------------------------------------------------------------------------------


def test_tools_produce_a_tool_use_block_from_the_schema(client: TestClient) -> None:
    reply = post(client, body(tools=[BALANCE_TOOL])).json()
    assert reply["stop_reason"] == "tool_use"
    [call] = reply["content"]
    assert call["type"] == "tool_use"
    assert call["id"].startswith("toolu_")
    assert call["name"] == "get_balance"
    assert call["input"] == {
        "account_id": "mock-account_id",
        "currency": "AED",
        "include_pending": True,
        "limit": 1,
        "tags": ["mock-tags"],
    }


def test_named_tool_choice_picks_that_tool(client: TestClient) -> None:
    other = {"name": "noop", "input_schema": {"type": "object", "properties": {}}}
    request = body(tools=[other, BALANCE_TOOL], tool_choice={"type": "tool", "name": "get_balance"})
    reply = post(client, request).json()
    assert reply["content"][0]["name"] == "get_balance"


@pytest.mark.parametrize(
    ("tool_choice", "text"),
    [({"type": "none"}, "hello"), ({"type": "auto"}, "hello [mock:no-tool]")],
)
def test_text_reply_when_tools_are_declined(
    client: TestClient, tool_choice: dict[str, str], text: str
) -> None:
    reply = post(client, body(text, tools=[BALANCE_TOOL], tool_choice=tool_choice)).json()
    assert reply["stop_reason"] == "end_turn"
    assert reply["content"][0]["type"] == "text"


def test_tool_result_turn_gets_a_text_answer(client: TestClient) -> None:
    request = body(tools=[BALANCE_TOOL])
    request["messages"] += [
        {
            "role": "assistant",
            "content": [
                {"type": "tool_use", "id": "toolu_1", "name": "get_balance", "input": {}},
            ],
        },
        {
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": "toolu_1", "content": "AED 1,250.00"},
            ],
        },
    ]
    reply = post(client, request).json()
    assert reply["stop_reason"] == "end_turn"
    assert reply["content"][0]["text"].startswith("Based on the tool result: AED 1,250.00")


@pytest.mark.parametrize("choice", [{"type": "any"}, {"type": "tool", "name": "get_balance"}])
@pytest.mark.parametrize("model", ["claude-opus-5-5", "claude-sonnet-5-5"])
def test_forced_tool_choice_is_rejected_on_current_models(
    client: TestClient, choice: dict[str, str], model: str
) -> None:
    request = body(model=model, tools=[BALANCE_TOOL], tool_choice=choice)
    assert_error(post(client, request), 400, "invalid_request_error", "tool_choice")


def test_forced_tool_choice_works_where_supported(client: TestClient) -> None:
    request = body(tools=[BALANCE_TOOL], tool_choice={"type": "any"})
    assert post(client, request).json()["stop_reason"] == "tool_use"


# --- request validation ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "fragment"),
    [
        ({"logprobs": True}, "logprobs: Extra inputs are not permitted"),
        ({"max_tokens": 0}, "max_tokens"),
        ({"messages": []}, "messages"),
        ({"messages": [{"role": "system", "content": "x"}]}, "messages.0.role"),
        ({"tool_choice": {"type": "required"}}, "tool_choice.type"),
        ({"tools": [{"name": "bad name", "input_schema": {}}]}, "tools.0.name"),
        ({"max_tokens": 200_000}, "max_tokens: 200000 > 128000"),
        ({"stream": True}, "stream"),
        ({"temperature": 0.2}, "temperature"),
        ({"top_p": 0.9}, "top_p"),
        ({"top_k": 5}, "top_k"),
        ({"tool_choice": {"type": "auto"}, "tools": [BALANCE_TOOL, BALANCE_TOOL]}, "unique"),
        ({"tool_choice": {"type": "any"}}, "requires at least one tool"),
        ({"tools": [BALANCE_TOOL], "tool_choice": {"type": "tool", "name": "x"}}, "no tool"),
    ],
)
def test_invalid_requests_get_400(
    client: TestClient, change: dict[str, Any], fragment: str
) -> None:
    assert_error(post(client, body(**change)), 400, "invalid_request_error", fragment)


def test_missing_required_field(client: TestClient) -> None:
    request = body()
    del request["max_tokens"]
    assert_error(post(client, request), 400, "invalid_request_error", "max_tokens: Field required")


def test_sampling_parameters_allowed_on_older_api_version(client: TestClient) -> None:
    headers = {**HEADERS, "anthropic-version": "2023-06-01"}
    request = body(temperature=0.2, top_p=0.9, top_k=5)
    assert post(client, request, headers).status_code == 200


def test_accepted_but_ignored_fields(client: TestClient) -> None:
    request = body(
        thinking={"type": "adaptive"},
        output_config={"effort": "low"},
        metadata={"user_id": "consumer-demo"},
        service_tier="auto",
    )
    assert post(client, request).status_code == 200


@pytest.mark.parametrize("raw", [b"not json", b"[1, 2]"])
def test_body_must_be_a_json_object(client: TestClient, raw: bytes) -> None:
    response = client.post("/v1/messages", content=raw, headers=HEADERS)
    assert_error(response, 400, "invalid_request_error")


def test_unknown_model_is_404(client: TestClient) -> None:
    response = post(client, body(model="claude-unknown"))
    assert_error(response, 404, "not_found_error", "model: claude-unknown")


# --- headers --------------------------------------------------------------------------------


def test_missing_api_key_is_401(client: TestClient) -> None:
    response = post(client, body(), {"anthropic-version": "2026-10-21"})
    assert_error(response, 401, "authentication_error", "x-api-key")


def test_configured_api_key_must_match(make_client: MakeClient) -> None:
    client = make_client(api_key="the-right-key")
    assert_error(post(client, body()), 401, "authentication_error", "invalid x-api-key")
    headers = {**HEADERS, "x-api-key": "the-right-key"}
    assert post(client, body(), headers).status_code == 200


@pytest.mark.parametrize(("version", "fragment"), [(None, "required"), ("2020-01-01", "not")])
def test_api_version_header_is_checked(
    client: TestClient, version: str | None, fragment: str
) -> None:
    headers = {"x-api-key": "k"} | ({"anthropic-version": version} if version else {})
    assert_error(post(client, body(), headers), 400, "invalid_request_error", fragment)


# --- other endpoints ------------------------------------------------------------------------


def test_models_endpoint_lists_configured_models(make_client: MakeClient) -> None:
    client = make_client(models=("model-a", "model-b"))
    response = client.get("/v1/models", headers=HEADERS)
    assert response.status_code == 200
    assert [model["id"] for model in response.json()["data"]] == ["model-a", "model-b"]
    assert_error(client.get("/v1/models"), 401, "authentication_error")


def test_unknown_path_and_method_use_the_error_envelope(client: TestClient) -> None:
    assert_error(client.get("/v1/nothing", headers=HEADERS), 404, "not_found_error")
    assert_error(client.get("/v1/messages", headers=HEADERS), 405, "invalid_request_error")
