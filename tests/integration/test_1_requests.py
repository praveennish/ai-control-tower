"""UC-1 end to end: an OpenAI SDK calls the real gateway, which calls the real mock provider."""

from __future__ import annotations

import json

import openai
import pytest
from itkit import World, http


def test_text_completion_through_the_sdk(world: World) -> None:
    reply = world.client().chat.completions.create(
        model=world.standard,
        messages=[{"role": "user", "content": "Summarise the dispute policy."}],
    )
    assert reply.model == world.standard  # the alias, never the physical model (C7)
    assert reply.choices[0].finish_reason == "stop"
    assert reply.choices[0].message.content
    assert reply.usage is not None and reply.usage.total_tokens > 0


def test_governance_headers(world: World) -> None:
    response = world.chat()
    assert response.status == 200
    assert response.headers["X-Act-Route"] == f"{world.standard}@v1"
    assert response.headers["X-Act-Profile"] == "dev"
    assert response.headers["X-Act-Policy-Version"].isdigit()
    assert response.body["id"] == "chatcmpl-" + response.headers["X-Request-Id"]


def test_tool_loop_through_the_sdk(world: World) -> None:
    client = world.client()
    tools: list[openai.types.chat.ChatCompletionToolParam] = [
        {
            "type": "function",
            "function": {
                "name": "get_dispute_status",
                "parameters": {
                    "type": "object",
                    "properties": {"case_id": {"type": "string"}},
                    "required": ["case_id"],
                },
            },
        }
    ]
    messages: list[openai.types.chat.ChatCompletionMessageParam] = [
        {"role": "user", "content": "Status of dispute D-1042?"}
    ]
    first = client.chat.completions.create(model=world.standard, messages=messages, tools=tools)
    assert first.choices[0].finish_reason == "tool_calls"
    message = first.choices[0].message
    assert message.tool_calls
    call = message.tool_calls[0]
    assert call.type == "function"
    assert json.loads(call.function.arguments) == {"case_id": "mock-case_id"}
    messages += [message, {"role": "tool", "tool_call_id": call.id, "content": "under review"}]  # type: ignore[list-item]
    second = client.chat.completions.create(model=world.standard, messages=messages, tools=tools)
    assert second.choices[0].finish_reason == "stop"
    assert "under review" in (second.choices[0].message.content or "")


def test_forced_tool_choice_follows_route_capabilities(world: World) -> None:
    client = world.client()
    tools: list[openai.types.chat.ChatCompletionToolParam] = [
        {"type": "function", "function": {"name": "f"}}
    ]
    messages: list[openai.types.chat.ChatCompletionMessageParam] = [
        {"role": "user", "content": "x"}
    ]
    ok = client.chat.completions.create(
        model=world.fast, messages=messages, tools=tools, tool_choice="required"
    )
    assert ok.choices[0].finish_reason == "tool_calls"
    with pytest.raises(openai.BadRequestError) as err:
        client.chat.completions.create(
            model=world.standard, messages=messages, tools=tools, tool_choice="required"
        )
    assert err.value.body["param"] == "tool_choice"  # type: ignore[index]


@pytest.mark.parametrize(
    ("extra", "status", "code", "param"),
    [
        ({"temperature": 0.2}, 400, "invalid_request", "temperature"),
        ({"logprobs": True}, 400, "invalid_request", "logprobs"),
        ({"max_tokens": 4000}, 400, "invalid_request", "max_tokens"),
        ({"model": "it-not-a-model"}, 404, "model_not_found", "model"),
    ],
)
def test_refusals_reach_the_client_with_the_contract_codes(
    world: World, extra: dict[str, object], status: int, code: str, param: str
) -> None:
    body = {"model": world.standard, "messages": [{"role": "user", "content": "x"}]} | extra
    response = http(
        "POST",
        f"{world.stack.gateway}/v1/chat/completions",
        body,
        {"Authorization": f"Bearer {world.keys['disputes']}"},
    )
    assert response.status == status
    assert (response.body["error"]["code"], response.body["error"]["param"]) == (code, param)


def test_consumer_sees_only_entitled_models(world: World) -> None:
    faq = [m.id for m in world.client("faq").models.list()]
    assert world.fast in faq and world.standard not in faq
    response = world.chat(consumer="faq", model=world.standard)
    assert response.status == 404  # not entitled looks exactly like not existing (C10)


@pytest.mark.parametrize(
    ("directive", "status", "code"),
    [
        ("[mock:status=529]", 502, "upstream_error"),
        ("[mock:status=500]", 502, "upstream_error"),
        ("[mock:latency=5000]", 504, "upstream_timeout"),
    ],
)
def test_provider_failures_are_mapped(world: World, directive: str, status: int, code: str) -> None:
    response = world.chat(content=f"x {directive}")
    assert response.status == status
    assert response.body["error"]["code"] == code
    assert "mock" not in response.body["error"]["message"].lower()  # provider details stay in logs


def test_bad_key_is_refused(world: World) -> None:
    response = http(
        "POST",
        f"{world.stack.gateway}/v1/chat/completions",
        {"model": world.standard},
        {"Authorization": "Bearer act_live_wrong"},
    )
    assert response.status == 401
