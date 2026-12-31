"""The chat's "Thinking" spinner, and how long it says the model thought for."""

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
CHUNK_SIZES = dict(start_chunk_size=1, stop_chunk_size=1, step_chunk_size=0)


@pytest.mark.parametrize(
    "metrics, label",
    [
        ({"thinking_duration_sec": 12}, "Thought for 12s"),
        ({"thinking_duration_sec": 2.6}, "Thought for 3s"),
        ({"thinking_duration_sec": 1.0}, "Thought for 1s"),
        ({"thinking_duration_sec": 0.97}, "Thought for less than a second"),
        # saved before it was unrounded
        ({"thinking_duration_sec": 0}, "Thought for less than a second"),
        ({}, "Thought"),
        (None, "Thought"),
    ],
)
def test_finished_run_says_how_long_it_thought(metrics, label):
    state = {"output_text": [CLOSED], "metrics": metrics, StateKeys.run_time: 5}
    assert _summary(state) == f"🧠 {label}"


@pytest.mark.parametrize(
    "text, spins",
    [
        (OPEN, True),
        (CLOSED, False),
        # after a tool call, thinking again
        (f"{CLOSED}\n\n{OPEN}", True),
        (f"{CLOSED}\n\n{CLOSED}", False),
    ],
)
@pytest.mark.parametrize("metrics", [None, {"thinking_duration_sec": 3}])
def test_running_run_spins_only_while_thinking(text, spins, metrics):
    state = {"output_text": [text], "metrics": metrics}
    running = _summary(state | {StateKeys.run_status: "Streaming..."})
    assert ("gooey-spinner" in running) == spins

    # over, whichever way, even if it was cut off in the middle of a thought
    for ended in (
        {StateKeys.error_msg: "Something broke"},
        {StateKeys.run_time: 5},
        # stopped
        {},
    ):
        assert "Thought" in _summary(state | ended)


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
            patch("daras_ai_v2.harness.get_tool_from_call", return_value=(tool, "{}")),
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


def test_openai_adds_up_its_reasoning_blocks():
    def item(type: str, item_type: str):
        return SimpleNamespace(type=type, item=SimpleNamespace(type=item_type))

    added, done = "response.output_item.added", "response.output_item.done"
    events = [item(added, "reasoning"), item(done, "reasoning")] * 2
    with patch("daras_ai_v2.language_model.time", side_effect=[0, 10, 10.4, 20, 20.3]):
        *_, (entry,) = _stream_openai_responses(iter(events), "m", [], **CHUNK_SIZES)
    assert entry["metrics"] == {"thinking_duration_sec": pytest.approx(0.7)}


def test_anthropic_adds_up_its_thinking_blocks():
    def block(type: str):
        return SimpleNamespace(
            type=type, content_block=SimpleNamespace(type="thinking")
        )

    stream = MagicMock()
    stream.__enter__.return_value = stream
    stream.__iter__.return_value = iter(
        [block("content_block_start"), block("content_block_stop")] * 2
    )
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
        patch(f"{module}.time", side_effect=[0, 10, 10.4, 20, 20.3]),
        patch(f"{module}.record_anthropic_llm_usage"),
    ):
        *_, (entry,) = _stream_anthropic_chat(
            stream, "m", response_format_type=None, **CHUNK_SIZES
        )
    assert entry["metrics"] == {"thinking_duration_sec": pytest.approx(0.7)}


def _summary(state: dict) -> str:
    """What the last answer's thinking is folded under."""
    text = get_chat_widget_messages({"input_prompt": "hi"} | state)[-1]["text"]
    return text.split("<summary>")[1].split("</summary>")[0]
