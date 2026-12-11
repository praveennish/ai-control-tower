"""Edge cases in reply generation: unusual tool argument schemas, and content blocks."""

from __future__ import annotations

from typing import Any

import pytest

from act_mock_provider.engine import _object_from_schema, _value_from_schema, message_text
from act_mock_provider.schemas import Message


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        ({"const": "fixed"}, "fixed"),
        ({"enum": ["AED", "USD"]}, "AED"),
        ({"type": ["null", "integer"]}, 1),
        ({"type": ["null"]}, None),
        ({"type": "null"}, None),
        ({"type": "number"}, 1),
        ({"type": "array"}, []),
        ({"type": "array", "items": {"type": "boolean"}}, [True]),
        (
            {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]},
            {"a": "mock-a"},
        ),
        ({}, "mock-x"),
        ("not a schema", "mock-x"),
    ],
)
def test_values_from_schema(schema: Any, expected: Any) -> None:
    assert _value_from_schema("x", schema, depth=0) == expected


def test_deep_nesting_stops_at_depth_four() -> None:
    deep: dict[str, Any] = {"type": "string"}
    for _ in range(6):
        deep = {"type": "array", "items": deep}
    value = _value_from_schema("x", deep, depth=0)
    depth = 0
    while isinstance(value, list) and value:
        value, depth = value[0], depth + 1
    assert depth <= 4


@pytest.mark.parametrize(
    "schema",
    [
        {"type": "object"},
        {"type": "object", "properties": "oops"},
        {"type": "object", "properties": {"a": {}}, "required": "a"},
        {"type": "object", "properties": {"a": {}}, "required": ["b"]},
    ],
)
def test_odd_object_schemas_give_empty_arguments(schema: dict[str, Any]) -> None:
    assert _object_from_schema(schema, depth=0) == {}


def test_message_text_reads_every_block_kind() -> None:
    message = Message.model_validate(
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "a"},
                {
                    "type": "tool_result",
                    "tool_use_id": "t",
                    "content": [{"type": "text", "text": "b"}],
                },
            ],
        }
    )
    assert message_text(message) == "a\nb"
    assistant = Message.model_validate(
        {
            "role": "assistant",
            "content": [{"type": "tool_use", "id": "t", "name": "f", "input": {"k": 1}}],
        }
    )
    assert message_text(assistant) == '{"k": 1}'
