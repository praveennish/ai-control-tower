"""Deterministic reply generation: the same request always gets the same reply text.

Rules, in order:
1. The last message carries tool results  -> a text answer that quotes the result.
2. Tools are offered, tool_choice is not "none", and there is no [mock:no-tool] directive
   -> a tool_use block for the named tool (tool_choice "tool") or else the first tool, with
   arguments generated from its input_schema. stop_reason "tool_use".
3. Otherwise -> a text answer that quotes the user's question.
Text answers respect stop_sequences (stop_reason "stop_sequence") and max_tokens
(stop_reason "max_tokens"). Token counts are estimated at about 4 characters per token.
"""

from __future__ import annotations

import json
import math
import secrets
from typing import Any

from act_mock_provider.schemas import (
    Message,
    MessagesRequest,
    TextBlock,
    Tool,
    ToolResultBlock,
    ToolUseBlock,
)

CHARS_PER_TOKEN = 4
_FILLER = (
    "This is a synthetic answer from the AI Control Tower mock provider. "
    "It is deterministic, contains no real data, and exists for development and demos."
)


def new_id(prefix: str) -> str:
    return f"{prefix}_mock_{secrets.token_hex(12)}"


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / CHARS_PER_TOKEN) if text else 0


def message_text(message: Message) -> str:
    """All text in a message: text blocks, tool results and tool calls."""
    if isinstance(message.content, str):
        return message.content
    parts: list[str] = []
    for block in message.content:
        if isinstance(block, TextBlock):
            parts.append(block.text)
        elif isinstance(block, ToolResultBlock):
            parts.append(_tool_result_text(block))
        elif isinstance(block, ToolUseBlock):
            parts.append(json.dumps(block.input, sort_keys=True))
    return "\n".join(parts)


def count_input_tokens(request: MessagesRequest) -> int:
    text = ""
    if isinstance(request.system, str):
        text += request.system
    elif request.system:
        text += "\n".join(block.text for block in request.system)
    text += "\n".join(message_text(message) for message in request.messages)
    if request.tools:
        text += json.dumps([tool.model_dump(exclude_none=True) for tool in request.tools])
    return max(1, estimate_tokens(text))


def build_reply(
    request: MessagesRequest, *, reply_tokens: int, emit_thinking: bool, no_tool: bool
) -> dict[str, Any]:
    """Build a Messages API response body for a validated request."""
    last = request.messages[-1]
    content: list[dict[str, Any]] = []
    if emit_thinking:
        # Current models return thinking blocks with empty text by default (display "omitted").
        content.append({"type": "thinking", "thinking": "", "signature": new_id("sig")})

    tool = _tool_to_call(request, last, no_tool)
    if tool is not None:
        arguments = _object_from_schema(tool.input_schema, depth=0)
        content.append(
            {"type": "tool_use", "id": new_id("toolu"), "name": tool.name, "input": arguments}
        )
        output_tokens = min(request.max_tokens, 8 + estimate_tokens(json.dumps(arguments)))
        stop_reason, stop_sequence = "tool_use", None
    else:
        text, stop_reason, stop_sequence = _text_answer(request, last, reply_tokens)
        content.append({"type": "text", "text": text})
        output_tokens = min(request.max_tokens, max(1, estimate_tokens(text)))

    return {
        "id": new_id("msg"),
        "type": "message",
        "role": "assistant",
        "model": request.model,
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": stop_sequence,
        "stop_details": None,
        "usage": {
            "input_tokens": count_input_tokens(request),
            "output_tokens": output_tokens,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
        },
    }


def _tool_to_call(request: MessagesRequest, last: Message, no_tool: bool) -> Tool | None:
    if not request.tools or no_tool or _has_tool_results(last):
        return None
    choice = request.tool_choice
    if choice is not None and choice.type == "none":
        return None
    if choice is not None and choice.type == "tool":
        return next(tool for tool in request.tools if tool.name == choice.name)
    return request.tools[0]


def _text_answer(
    request: MessagesRequest, last: Message, reply_tokens: int
) -> tuple[str, str, str | None]:
    if _has_tool_results(last):
        lead = f"Based on the tool result: {_snippet(message_text(last))}"
    else:
        lead = f"Mock response to: {_snippet(message_text(last))}"
    text = lead
    while estimate_tokens(text) < reply_tokens:
        text = f"{text} {_FILLER}"
    budget = reply_tokens * CHARS_PER_TOKEN
    if len(text) > budget:
        text = text[:budget].rsplit(" ", 1)[0] if " " in text[len(lead) : budget] else text[:budget]

    hits = [(text.find(seq), seq) for seq in request.stop_sequences or [] if seq and seq in text]
    if hits:
        position, sequence = min(hits)
        return text[:position], "stop_sequence", sequence

    limit = request.max_tokens * CHARS_PER_TOKEN
    if len(text) > limit:
        return text[:limit], "max_tokens", None
    return text, "end_turn", None


def _has_tool_results(message: Message) -> bool:
    return isinstance(message.content, list) and any(
        isinstance(block, ToolResultBlock) for block in message.content
    )


def _tool_result_text(block: ToolResultBlock) -> str:
    if isinstance(block.content, str):
        return block.content
    return "\n".join(part.text for part in block.content)


def _snippet(text: str, limit: int = 80) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else f"{flat[: limit - 3]}..."


def _object_from_schema(schema: dict[str, Any], depth: int) -> dict[str, Any]:
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return {}
    required = schema.get("required", [])
    names = [name for name in required if name in properties] if isinstance(required, list) else []
    return {name: _value_from_schema(name, properties[name], depth + 1) for name in names}


def _value_from_schema(name: str, schema: Any, depth: int) -> Any:
    if not isinstance(schema, dict):
        return f"mock-{name}"
    if "const" in schema:
        return schema["const"]
    enum = schema.get("enum")
    if isinstance(enum, list) and enum:
        return enum[0]
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((item for item in kind if item != "null"), "null")
    if kind == "integer" or kind == "number":
        return 1
    if kind == "boolean":
        return True
    if kind == "null":
        return None
    if kind == "array":
        items = schema.get("items")
        return [_value_from_schema(name, items, depth + 1)] if depth < 4 and items else []
    if kind == "object":
        return _object_from_schema(schema, depth) if depth < 4 else {}
    return f"mock-{name}"
