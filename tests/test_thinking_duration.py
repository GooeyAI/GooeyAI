"""How the chat shows the model thinking, and how long it says it thought for."""

import re
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from anthropic.types import Message, TextBlock, Usage

from ai_models.models import AIModelSpec
from daras_ai_v2.base import StateKeys
from daras_ai_v2.harness import llm_loop
from daras_ai_v2.language_model import _stream_openai_responses
from daras_ai_v2.language_model_anthropic import _stream_anthropic_chat
from daras_ai_v2.web_widget_embed import get_chat_widget_messages
from functions.base_llm_tool import BaseLLMTool
from recipes.VideoBots import VideoBotsPage

CLOSED = "<think>\n\nhmm\n\n</think>\n\nIt's 42."
OPEN = "<think>\n\nhmm"
# waiting for a tool, before there's any answer
PAUSED = "<think>\n\nhmm\n\n</think>\n\n"
CHUNK_SIZES = dict(start_chunk_size=1, stop_chunk_size=1, step_chunk_size=0)

# when each thought starts and ends, and how long that adds up to
thinking_blocks = pytest.mark.parametrize(
    "blocks, times, duration",
    [
        (["start", "end", "start", "end"], [10, 10.4, 20, 20.3], 0.7),
        # an end without a start isn't timed
        (["end"], [], None),
        (["end", "start", "end"], [10, 10.4], 0.4),
        (["start", "end", "end"], [10, 10.4], 0.4),
    ],
)


@pytest.mark.parametrize(
    "metrics, label",
    [
        ({"thinking_duration_sec": 12}, "Thought for 12s"),
        ({"thinking_duration_sec": 2.6}, "Thought for 3s"),
        ({"thinking_duration_sec": 1.0}, "Thought for 1s"),
        ({"thinking_duration_sec": 0.97}, "Thought for 1s"),
        ({"thinking_duration_sec": 59.4}, "Thought for 59s"),
        ({"thinking_duration_sec": 59.7}, "Thought for 1m 0s"),
        ({"thinking_duration_sec": 418}, "Thought for 6m 58s"),
        # saved before it was unrounded
        ({"thinking_duration_sec": 0}, "Thought for 1s"),
        ({}, "Thought"),
        (None, "Thought"),
    ],
)
def test_finished_run_says_how_long_it_thought(metrics, label):
    state = {"output_text": [CLOSED], "metrics": metrics, StateKeys.run_time: 5}
    text = _render(state)
    assert f"<span>{label}</span></summary>" in text
    assert not _is_open(text)


@pytest.mark.parametrize(
    "text, label, shimmers, is_open",
    [
        (OPEN, "Thinking", True, True),
        (PAUSED, "Thinking", False, True),
        (PAUSED + OPEN, "Thinking", True, True),
        # folds once the answer starts, and stays folded if it thinks again
        (CLOSED, "Thought for 3s", False, False),
        (f"{CLOSED}\n\n{OPEN}", "Thinking", True, False),
    ],
)
def test_running_run_shows_its_thinking_live(text, label, shimmers, is_open):
    state = {"output_text": [text], "metrics": {"thinking_duration_sec": 3}}
    running = _render(state | {StateKeys.run_status: "Streaming..."})
    assert f">{label}</span></summary>" in running
    assert _shimmers(running) == shimmers
    assert _is_open(running) == is_open

    # over, whichever way, even if it was cut off in the middle of a thought
    for ended in (
        {StateKeys.error_msg: "Something broke"},
        {StateKeys.run_time: 5},
        # stopped
        {},
    ):
        text = _render(state | ended)
        assert "<span>Thought for 3s</span></summary>" in text
        assert not _shimmers(text)
        assert not _is_open(text)


@pytest.mark.parametrize("status", [{StateKeys.run_status: "Streaming..."}, {}])
def test_blank_thinking_is_not_shown(status):
    text = _render({"output_text": ["<think>\n\n</think>\n\nIt's 42."]} | status)
    assert text.strip() == "It's 42."


@pytest.mark.parametrize("status", [{StateKeys.run_status: "Streaming..."}, {}])
@pytest.mark.parametrize(
    "duration, label",
    [(3.94, "Thought for 4s"), (0.5, "Thought for 1s")],
)
def test_blank_thinking_only_says_how_long_it_took(duration, label, status):
    state = {"metrics": {"thinking_duration_sec": duration}} | status
    text = _render(state | {"output_text": ["<think>\n\n</think>\n\n**42**"]})
    assert f"<span>{label}</span></div>" in text
    assert "<details" not in text
    # the blank line keeps the answer markdown
    assert re.search(r"</div>\n\n+\*\*42\*\*$", text)

    # nothing until the answer starts
    for blank in ("<think>\n\n", "<think>\n\n</think>\n\n"):
        messages = get_chat_widget_messages(
            {"input_prompt": "hi", "output_text": [blank]} | state
        )
        assert "gooey-thinking" not in str(messages)


def test_unclosed_code_in_a_thought_does_not_swallow_the_answer():
    thought = "<think>\n\n```python\nprint(42)\n\n</think>\n\nIt's 42."
    text = _render({"output_text": [thought]})
    assert text.count("```") == 2
    assert text.rindex("```") < text.index("</details>")


def test_thinking_time_adds_up_over_a_run():
    """Over its model calls, once each however many chunks they stream."""
    tool = MagicMock(spec=BaseLLMTool)
    tool.name = tool.label = "look_up"
    tool.spec_function = {"name": "look_up"}
    tool.get_icon.return_value = tool.get_url.return_value = ""
    tool.call_json.return_value = "{}"
    call = {"id": "1", "function": {"name": "look_up", "arguments": "{}"}}

    def stream(durations: list[float | None], **final):
        # one entry, changed in place, as the real ones are
        entry = {"role": "assistant", "content": "", "metrics": {}}
        for duration in durations:
            if duration is not None:
                entry["metrics"]["thinking_duration_sec"] = duration
            entry["content"] += "x"
            yield [entry]
        yield [entry | {"finish_reason": "stop"} | final]

    def run() -> tuple[dict, list]:
        response = VideoBotsPage.ResponseModel.model_construct(
            final_prompt=[{"role": "user", "content": "hi"}]
        )
        seen = []
        streams = [
            stream([None, 0.4, 0.4, 0.7], tool_calls=[call]),
            # this one doesn't think
            stream([None, None], tool_calls=[call]),
            stream([None, 0.6, 0.6]),
        ]
        with (
            patch("daras_ai_v2.harness.run_language_model", side_effect=streams),
            patch("daras_ai_v2.harness.parse_tool_call", return_value=(tool, "{}")),
        ):
            for _ in llm_loop(
                request=VideoBotsPage.RequestModel(num_outputs=1),
                response=response,
                model=AIModelSpec(name="m", label="M"),
                tools_by_name={"look_up": tool},
            ):
                seen.append((response.metrics or {}).get("thinking_duration_sec"))
        return response.metrics, seen

    metrics, seen = run()
    assert metrics == {"thinking_duration_sec": pytest.approx(1.3)}
    # it only grows, also while the next call has yet to think
    seen = [duration for duration in seen if duration is not None]
    assert seen == sorted(seen)
    # a new run starts from nothing
    assert run()[0] == metrics


@thinking_blocks
def test_openai_adds_up_its_reasoning_blocks(blocks, times, duration):
    types = {"start": "response.output_item.added", "end": "response.output_item.done"}
    events = [
        SimpleNamespace(type=types[block], item=SimpleNamespace(type="reasoning"))
        for block in blocks
    ]
    with patch("daras_ai_v2.language_model.time", side_effect=times):
        *_, (entry,) = _stream_openai_responses(iter(events), "m", [], **CHUNK_SIZES)
    _assert_thinking(entry, blocks, duration)


@thinking_blocks
def test_anthropic_adds_up_its_thinking_blocks(blocks, times, duration):
    types = {"start": "content_block_start", "end": "content_block_stop"}
    events = [
        SimpleNamespace(
            type=types[block], content_block=SimpleNamespace(type="thinking")
        )
        for block in blocks
    ]
    stream = MagicMock()
    stream.__enter__.return_value = stream
    stream.__iter__.return_value = iter(events)
    stream.get_final_message.return_value = Message(
        id="1",
        type="message",
        role="assistant",
        model="m",
        content=[TextBlock(type="text", text="hi")],
        stop_reason="end_turn",
        usage=Usage(input_tokens=1, output_tokens=1),
    )
    module = "daras_ai_v2.language_model_anthropic"
    with (
        patch(f"{module}.time", side_effect=times),
        patch(f"{module}.record_anthropic_llm_usage"),
    ):
        *_, (entry,) = _stream_anthropic_chat(
            stream, "m", response_format_type=None, **CHUNK_SIZES
        )
    _assert_thinking(entry, blocks, duration)


def _assert_thinking(entry: dict, blocks: list[str], duration: float | None):
    if duration is None:
        assert entry["metrics"] == {}
    else:
        assert entry["metrics"] == {"thinking_duration_sec": pytest.approx(duration)}
    # closed at every end, timed or not
    assert entry["content"].count("</think>") == blocks.count("end")


def _render(state: dict) -> str:
    return get_chat_widget_messages({"input_prompt": "hi"} | state)[-1]["text"]


def _shimmers(text: str) -> bool:
    return '<span class="gooey-thinking-shimmer">' in text


def _is_open(text: str) -> bool:
    return " open>" in text
