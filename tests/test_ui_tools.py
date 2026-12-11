import json

import pytest

from ai_models.models import AIModelSpec
from bots.models import SavedRun
from daras_ai_v2 import harness
from functions.base_llm_tool import BaseLLMTool
from functions.ui_tools import (
    AskUserQuestionLLMTool,
    SuggestNextStepLLMTool,
    UpdateTodosLLMTool,
    asked_questions_note,
    summarize_ui_tool_calls,
    with_ui_tools_reminder,
)
from recipes.VideoBots import VideoBotsPage


class UiTool(BaseLLMTool):
    ui = "X"
    ends_turn = True

    def call(self, **kwargs):
        return {"ok": True}


class FailingUiTool(UiTool):
    def call(self, **kwargs):
        return {"error": "invalid"}


class PlainTool(BaseLLMTool):
    def call(self, **kwargs):
        return {"ok": True}


def make_tools() -> dict[str, BaseLLMTool]:
    return {
        "ui_tool": UiTool("ui_tool", "Ui", "d", {}),
        "failing_ui_tool": FailingUiTool("failing_ui_tool", "Ui", "d", {}),
        "plain_tool": PlainTool("plain_tool", "Plain", "d", {}),
        UpdateTodosLLMTool.name: UpdateTodosLLMTool(),
        AskUserQuestionLLMTool.name: AskUserQuestionLLMTool(),
    }


def run_loop(monkeypatch, tool_names: list[str], arguments: dict | None = None):
    """Run llm_loop where the model calls `tool_names` once, then ends.

    Returns (number of model calls, response)."""
    calls = []

    def fake_run_language_model(**kwargs):
        calls.append(kwargs)
        if len(calls) > 1:
            yield [{"content": "done", "finish_reason": "stop"}]
            return
        yield [
            {
                "content": "",
                "finish_reason": "tool_calls",
                "tool_calls": [
                    {
                        "id": f"call_{i}",
                        "type": "function",
                        "function": {
                            "name": name,
                            "arguments": json.dumps((arguments or {}).get(name, {})),
                        },
                    }
                    for i, name in enumerate(tool_names)
                ],
            }
        ]

    monkeypatch.setattr(harness, "run_language_model", fake_run_language_model)

    response = VideoBotsPage.ResponseModel(
        final_prompt=[{"role": "system", "content": ""}]
    )
    list(
        harness.llm_loop(
            request=VideoBotsPage.RequestModel(),
            response=response,
            model=AIModelSpec(name="fake", label="Fake"),
            tools_by_name=make_tools(),
        )
    )
    return len(calls), response


@pytest.mark.parametrize(
    "tool_names, n_model_calls",
    [
        (["ui_tool", "plain_tool"], 1),
        (["failing_ui_tool"], 2),  # a rejected question goes back to the model
        (["plain_tool"], 2),
    ],
)
def test_llm_loop_ends_turn_after_an_accepted_ends_turn_call(
    monkeypatch, tool_names, n_model_calls
):
    n_calls, response = run_loop(monkeypatch, tool_names)
    assert n_calls == n_model_calls
    results = {m["tool_call_id"] for m in response.final_prompt if m["role"] == "tool"}
    assert results == {f"call_{i}" for i in range(len(tool_names))}


def test_llm_loop_tags_ui_only_on_ui_tools(monkeypatch):
    _, response = run_loop(monkeypatch, ["ui_tool", "plain_tool"])
    by_id = {c["id"]: c for c in response.final_prompt[1]["tool_calls"]}
    assert by_id["call_0"]["ui"] == "X"
    assert "ui" not in by_id["call_1"]


TODOS = {
    UpdateTodosLLMTool.name: {
        "todos": [
            {"content": "Save", "status": "completed"},
            {"content": "Report", "status": "in_progress"},
            {"content": "Deploy", "status": "pending"},
        ]
    }
}


def latest_todo_statuses(prompt: list[dict]) -> list[str]:
    calls = [
        c
        for m in prompt
        for c in m.get("tool_calls") or []
        if c["function"]["name"] == UpdateTodosLLMTool.name
    ]
    todos = json.loads(calls[-1]["function"]["arguments"])["todos"]
    return [todo["status"] for todo in todos]


def test_final_reply_completes_the_step_in_progress(monkeypatch):
    """The final reply is the last step's work, and no tool call can follow it."""
    _, response = run_loop(monkeypatch, [UpdateTodosLLMTool.name], TODOS)
    assert latest_todo_statuses(response.final_prompt) == [
        "completed",
        "completed",
        "pending",
    ]


def test_question_turn_leaves_the_step_in_progress(monkeypatch):
    _, response = run_loop(monkeypatch, [UpdateTodosLLMTool.name, "ui_tool"], TODOS)
    assert latest_todo_statuses(response.final_prompt) == [
        "completed",
        "in_progress",
        "pending",
    ]


def question(**overrides) -> dict:
    q = {
        "question": "Which one?",
        "header": "Pick",
        "options": [{"label": "A"}, {"label": "B", "description": "second"}],
    }
    return q | overrides


@pytest.mark.parametrize(
    "kwargs, ok",
    [
        ({"questions": [question()]}, True),
        ({"questions": [question(description="Why it matters")]}, True),
        ({"questions": [question(question="  ")]}, False),
    ],
)
def test_ask_user_question_validation(kwargs, ok):
    assert ("error" not in AskUserQuestionLLMTool().call(**kwargs)) == ok


def todo(status="pending", **overrides) -> dict:
    return {"content": "Do it", "status": status} | overrides


@pytest.mark.parametrize(
    "kwargs, ok",
    [
        ({"todos": [todo("completed"), todo("in_progress"), todo()]}, True),
        ({"title": "Building your bot", "todos": [todo()]}, True),
        ({"todos": [todo("in_progress")] * 2}, False),
        ({"todos": [todo(content=" ")]}, False),
    ],
)
def test_update_todos_validation(kwargs, ok):
    assert ("error" not in UpdateTodosLLMTool().call(**kwargs)) == ok


NEXT_STEP = {"summary": "Saved it.", "question": "Deploy it?", "actions": ["Deploy"]}


@pytest.mark.parametrize(
    "kwargs, ok",
    [
        (NEXT_STEP | {"actions": ["Deploy", "Edit", "Not now"]}, True),
        (NEXT_STEP | {"actions": []}, False),
        (NEXT_STEP | {"actions": ["A", "B", "C", "D"]}, False),
    ],
)
def test_suggest_next_step_validation(kwargs, ok):
    assert ("error" not in SuggestNextStepLLMTool().call(**kwargs)) == ok


def test_ui_tools_reminder_only_when_offered_and_never_saved():
    messages = [{"role": "user", "content": "hi"}]

    reminded = with_ui_tools_reminder(messages, make_tools())

    assert reminded[:-1] == messages and reminded[-1]["role"] == "system"
    assert messages == [{"role": "user", "content": "hi"}]
    assert with_ui_tools_reminder(messages, {}) == messages


def call(name: str, args: dict) -> dict:
    return {"function": {"name": name, "arguments": json.dumps(args)}}


def test_summary_and_note_use_latest_call_that_parsed():
    entries = [
        {"role": "assistant", "tool_calls": [call("update_todos", {"todos": []})]},
        {
            "role": "assistant",
            "tool_calls": [
                call("update_todos", {"todos": [todo("in_progress")]}),
                call("ask_user_question", {"questions": [question()]}),
                call("suggest_next_step", NEXT_STEP),
            ],
        },
        {"role": "assistant", "tool_calls": [call("update_todos", {"todos": "x"})]},
        {"role": "assistant", "tool_calls": [call("ask_user_question", {})]},
        {"role": "assistant", "tool_calls": [call("suggest_next_step", {})]},
    ]

    assert summarize_ui_tool_calls(entries) == (
        "Plan:\n- [in_progress] Do it\n\n"
        "Summary: Saved it.\nAsked: Deploy it?\nOptions: Deploy"
    )
    assert asked_questions_note(entries) == "Asked questions:\n1. Which one?"


def test_summary_skips_empty_plan():
    entries = [
        {"role": "assistant", "tool_calls": [call("update_todos", {"todos": []})]}
    ]
    assert summarize_ui_tool_calls(entries) == ""


def test_ui_tool_schemas_have_no_refs():
    for tool in (
        AskUserQuestionLLMTool(),
        UpdateTodosLLMTool(),
        SuggestNextStepLLMTool(),
    ):
        assert "$defs" not in json.dumps(tool.spec_parameters)
        assert "$ref" not in json.dumps(tool.spec_parameters)


@pytest.mark.parametrize(
    "current_sr, expected",
    [
        (SavedRun(surface=SavedRun.Surface.builder_prompt), "Done."),
        (SavedRun(surface=SavedRun.Surface.deployment), "<think>x</think>Done."),
        (None, "<think>x</think>Done."),
    ],
)
def test_only_ask_gooey_replies_drop_thinking(current_sr, expected):
    entry = {"content": "<think>x</think>Done."}
    assert harness._reply_text(entry, current_sr) == expected


def card_call(arguments: dict) -> dict:
    return {
        "id": "card",
        "type": "function",
        "function": {
            "name": SuggestNextStepLLMTool.name,
            "arguments": json.dumps(arguments),
        },
    }


@pytest.mark.parametrize(
    "offered, fallback_calls, shows_card",
    [
        (True, [card_call(NEXT_STEP)], True),
        (True, [], False),  # after a thanks the model may skip the card
        (True, [card_call({})], False),  # a card that doesn't validate stays out
        (False, None, False),  # no card on offer, so no extra call
    ],
)
def test_reply_without_the_card_asks_for_it_once(
    monkeypatch, offered, fallback_calls, shows_card
):
    requests = []

    def fake_run_language_model(**kwargs):
        requests.append(kwargs)
        if len(requests) == 1:
            yield [{"content": "Saved it.", "finish_reason": "stop"}]
            return
        yield [
            {
                "content": "dropped",
                "finish_reason": "stop",
                "tool_calls": fallback_calls,
            }
        ]

    monkeypatch.setattr(harness, "run_language_model", fake_run_language_model)
    tools = {SuggestNextStepLLMTool.name: SuggestNextStepLLMTool()} if offered else {}
    response = VideoBotsPage.ResponseModel(
        final_prompt=[{"role": "system", "content": ""}]
    )
    list(
        harness.llm_loop(
            request=VideoBotsPage.RequestModel(),
            response=response,
            model=AIModelSpec(name="fake", label="Fake"),
            tools_by_name=tools,
        )
    )

    assert len(requests) == (2 if offered else 1)
    if offered:
        assert [t.name for t in requests[1]["tools"]] == [SuggestNextStepLLMTool.name]
    cards = [c for m in response.final_prompt for c in m.get("tool_calls") or []]
    assert bool(cards) == shows_card
    assert response.output_text == ["Saved it."]
