import json

import pytest
from anthropic.types import Message, TextBlock, ToolUseBlock, Usage

from daras_ai_v2.exceptions import UserError
from daras_ai_v2.language_model_anthropic import (
    ANTHROPIC_CONTENT_KEY,
    anthropic_message_to_entry,
    to_anthropic_messages,
)

SAVED_CONTENT = [
    {"type": "thinking", "thinking": "", "signature": "sig"},
    {"type": "tool_use", "id": "call_1", "name": "get_weather", "input": {"q": 1}},
]


def test_system_and_user_messages():
    system, msgs = to_anthropic_messages(
        [
            {"role": "system", "content": "be terse", "tools": [{"name": "x"}]},
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": "https://x/a.png"}},
                    {"type": "text", "text": "what is this?"},
                ],
            },
        ]
    )
    assert system == [{"type": "text", "text": "be terse"}]
    assert msgs == [
        {
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "url", "url": "https://x/a.png"}},
                {"type": "text", "text": "what is this?"},
            ],
        }
    ]


def test_tool_loop_replays_saved_content_and_merges_tool_results():
    _, msgs = to_anthropic_messages(
        [
            {"role": "user", "content": "weather?"},
            _assistant_tool_call_entry(),
            {"role": "tool", "tool_call_id": "call_1", "content": "sunny"},
            {"role": "tool", "tool_call_id": "call_2", "content": "rainy"},
        ]
    )
    assert msgs[1] == {"role": "assistant", "content": SAVED_CONTENT}
    assert msgs[2] == {
        "role": "user",
        "content": [
            {"type": "tool_result", "tool_use_id": "call_1", "content": "sunny"},
            {"type": "tool_result", "tool_use_id": "call_2", "content": "rainy"},
        ],
    }


def test_earlier_turns_drop_thinking():
    _, msgs = to_anthropic_messages(
        [
            {"role": "user", "content": "weather?"},
            _assistant_tool_call_entry(content="<think>hmm</think>\n\nchecking"),
            {"role": "tool", "tool_call_id": "call_1", "content": "sunny"},
            {"role": "assistant", "content": "<think>ok</think>\n\nIt's sunny."},
            {"role": "user", "content": "thanks"},
        ]
    )
    assert msgs[1] == {
        "role": "assistant",
        "content": [
            {"type": "text", "text": "checking"},
            {
                "type": "tool_use",
                "id": "call_1",
                "name": "get_weather",
                "input": {"q": 1},
            },
        ],
    }
    assert msgs[3] == {
        "role": "assistant",
        "content": [{"type": "text", "text": "It's sunny."}],
    }


def test_empty_assistant_entries_are_skipped():
    _, msgs = to_anthropic_messages(
        [{"role": "user", "content": "hi"}, {"role": "assistant", "content": ""}]
    )
    assert msgs == [{"role": "user", "content": [{"type": "text", "text": "hi"}]}]


def _assistant_tool_call_entry(content: str = "") -> dict:
    return {
        "role": "assistant",
        "content": content,
        "tool_calls": [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "get_weather", "arguments": json.dumps({"q": 1})},
                "extra_content": {ANTHROPIC_CONTENT_KEY: SAVED_CONTENT},
            }
        ],
    }


def test_json_answer_comes_from_json_output_tool():
    message = _message(
        "tool_use",
        [
            TextBlock(type="text", text="here you go"),
            ToolUseBlock(
                type="tool_use",
                id="toolu_1",
                name="json_output",
                input={"response": {"query": "weather"}},
            ),
        ],
    )
    entry = anthropic_message_to_entry(message, "json_object")
    assert json.loads(entry["chunk"]) == {"query": "weather"}
    assert "tool_calls" not in entry


def test_json_answer_falls_back_to_fenced_text():
    message = _message(
        "end_turn", [TextBlock(type="text", text='```json\n{"query": "weather"}\n```')]
    )
    entry = anthropic_message_to_entry(message, "json_object")
    assert json.loads(entry["chunk"]) == {"query": "weather"}


@pytest.mark.parametrize(
    "stop_reason, text", [("end_turn", "not json"), ("max_tokens", '{"query": ')]
)
def test_json_answer_errors(stop_reason, text):
    message = _message(stop_reason, [TextBlock(type="text", text=text)])
    with pytest.raises(UserError):
        anthropic_message_to_entry(message, "json_object")


def _message(stop_reason: str, content: list) -> Message:
    return Message(
        id="msg_1",
        type="message",
        role="assistant",
        model="claude-test",
        content=content,
        stop_reason=stop_reason,
        usage=Usage(input_tokens=1, output_tokens=1),
    )


@pytest.mark.parametrize("version,expected", [(5.6, True), (5.1, True), (5, False)])
def test_thinking_models_drop_blocks_that_fail_the_prefix_check(version, expected):
    from unittest import mock

    from daras_ai_v2 import language_model_anthropic as lma

    model = mock.Mock(
        model_id="claude-test",
        version=version,
        llm_is_thinking_model=True,
        llm_max_output_tokens=0,
    )
    with mock.patch("anthropic.Anthropic") as client_cls:
        lma.run_anthropic_chat(
            model=model,
            messages=[{"role": "user", "content": "hi"}],
            max_tokens=100,
            temperature=None,
            stop=None,
            tools=None,
            response_format_type=None,
            reasoning_effort=None,
            stream=True,
            start_chunk_size=0,
            stop_chunk_size=0,
            step_chunk_size=0,
        )
    kwargs = client_cls.return_value.messages.stream.call_args.kwargs
    assert kwargs["thinking"]["type"] == "adaptive"
    assert (
        kwargs["thinking"].get("block_binding")
        == {"prefix_mismatch_behavior": "drop_block"}
    ) is expected
    assert (
        kwargs.get("extra_headers") == {"anthropic-beta": lma.THINKING_BINDING_BETA}
    ) is expected
