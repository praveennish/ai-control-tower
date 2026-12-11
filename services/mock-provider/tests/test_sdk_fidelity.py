"""Fidelity: the official Anthropic Python SDK (a dev-only dependency) talks to the mock.

If the SDK can parse every reply into its typed models and maps every error to the right
exception class, the mock is close enough to the real API for the gateway's provider adapter.
"""

from __future__ import annotations

from typing import Any

import anthropic
import pytest
from fastapi.testclient import TestClient

from act_mock_provider.app import create_app
from act_mock_provider.settings import MockSettings

from .conftest import FakeSleep

TOOL: anthropic.types.ToolParam = {
    "name": "lookup_policy",
    "description": "Find a synthetic policy document.",
    "input_schema": {
        "type": "object",
        "properties": {"topic": {"type": "string"}},
        "required": ["topic"],
    },
}


@pytest.fixture
def sdk() -> anthropic.Anthropic:
    app = create_app(MockSettings(), sleep=FakeSleep())
    return anthropic.Anthropic(
        api_key="test-key",
        base_url="http://testserver",
        http_client=TestClient(app),
        max_retries=0,
    )


def test_sdk_parses_a_text_reply(sdk: anthropic.Anthropic) -> None:
    message = sdk.messages.create(
        model="claude-opus-5-5",
        max_tokens=128,
        messages=[{"role": "user", "content": "Hello"}],
    )
    assert message.stop_reason == "end_turn"
    assert [block.type for block in message.content] == ["thinking", "text"]
    text = message.content[1]
    assert isinstance(text, anthropic.types.TextBlock)
    assert text.text.startswith("Mock response to: Hello")
    assert message.usage.output_tokens > 0
    assert message._request_id is not None
    assert message._request_id.startswith("req_")


def test_sdk_tool_loop(sdk: anthropic.Anthropic) -> None:
    messages: list[anthropic.types.MessageParam] = [
        {"role": "user", "content": "Which policy covers data retention?"}
    ]
    first = sdk.messages.create(
        model="claude-sonnet-5-5", max_tokens=256, tools=[TOOL], messages=messages
    )
    assert first.stop_reason == "tool_use"
    call = next(block for block in first.content if block.type == "tool_use")
    assert call.name == "lookup_policy"
    assert call.input == {"topic": "mock-topic"}

    messages += [
        {"role": "assistant", "content": first.content},
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": call.id, "content": "Policy DR-7"}],
        },
    ]
    second = sdk.messages.create(
        model="claude-sonnet-5-5", max_tokens=256, tools=[TOOL], messages=messages
    )
    assert second.stop_reason == "end_turn"
    assert "Policy DR-7" in "".join(b.text for b in second.content if b.type == "text")


@pytest.mark.parametrize(
    ("kwargs", "error_class"),
    [
        ({"model": "claude-unknown"}, anthropic.NotFoundError),
        # SDK 2.x dropped the temperature argument; send it raw to check the 400.
        ({"extra_body": {"temperature": 0.5}}, anthropic.BadRequestError),
        ({"tools": [TOOL], "tool_choice": {"type": "any"}}, anthropic.BadRequestError),
        ({"content": "x [mock:status=529]"}, anthropic.OverloadedError),
        ({"content": "x [mock:status=500]"}, anthropic.InternalServerError),
        ({"content": "x [mock:status=429]"}, anthropic.RateLimitError),
    ],
)
def test_sdk_maps_errors_to_its_exception_classes(
    sdk: anthropic.Anthropic, kwargs: dict[str, Any], error_class: type[Exception]
) -> None:
    content = kwargs.pop("content", "Hello")
    request: dict[str, Any] = {
        "model": "claude-opus-5-5",
        "max_tokens": 64,
        "messages": [{"role": "user", "content": content}],
        **kwargs,
    }
    with pytest.raises(error_class) as caught:
        sdk.messages.create(**request)
    assert isinstance(caught.value, anthropic.APIStatusError)
    assert caught.value.request_id is not None


def test_sdk_rejects_a_bad_key_as_authentication_error() -> None:
    app = create_app(MockSettings(api_key="right"), sleep=FakeSleep())
    client = anthropic.Anthropic(
        api_key="wrong", base_url="http://testserver", http_client=TestClient(app), max_retries=0
    )
    with pytest.raises(anthropic.AuthenticationError):
        client.messages.create(
            model="claude-haiku-5-5", max_tokens=8, messages=[{"role": "user", "content": "x"}]
        )
