import json
from types import SimpleNamespace

import pytest
from gooey_gui.core.state import set_session_state

from ai_models.models import AIModelSpec
from daras_ai_v2 import harness
from functions.base_llm_tool import BaseLLMTool
from functions.gooey_builder_tools import get_current_builder_tools
from functions.gooey_builder_workflow_tools import WORKFLOW_URL_KEY
from functions.ui_tools import (
    AskUserQuestionLLMTool,
    UpdateTodosLLMTool,
    asked_questions_note,
    summarize_ui_tool_calls,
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


def test_llm_loop_stops_after_ends_turn_call(monkeypatch):
    n_calls, response = run_loop(monkeypatch, ["ui_tool", "plain_tool"])
    assert n_calls == 1
    tool_msgs = [m for m in response.final_prompt if m["role"] == "tool"]
    assert {m["tool_call_id"] for m in tool_msgs} == {"call_0", "call_1"}


def test_llm_loop_continues_after_failed_ends_turn_call(monkeypatch):
    """A rejected question must go back to the model so it can fix the call."""
    n_calls, _ = run_loop(monkeypatch, ["failing_ui_tool"])
    assert n_calls == 2


def test_llm_loop_tags_ui_only_on_ui_tools(monkeypatch):
    _, response = run_loop(monkeypatch, ["ui_tool", "plain_tool"])
    by_id = {c["id"]: c for c in response.final_prompt[1]["tool_calls"]}
    assert by_id["call_0"]["ui"] == "X"
    assert "ui" not in by_id["call_1"]


def test_llm_loop_continues_after_ordinary_tool(monkeypatch):
    n_calls, _ = run_loop(monkeypatch, ["plain_tool"])
    assert n_calls == 2


TODOS = {
    UpdateTodosLLMTool.name: {
        "todos": [
            {"content": "Save", "active_form": "Saving", "status": "completed"},
            {"content": "Report", "active_form": "Reporting", "status": "in_progress"},
            {"content": "Deploy", "active_form": "Deploying", "status": "pending"},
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
        ({"questions": []}, False),
        ({"questions": [question()] * 5}, False),
        ({"questions": [question(options=[{"label": "A"}])]}, False),
        (
            {"questions": [question(options=[{"label": str(i)} for i in range(5)])]},
            False,
        ),
        ({"questions": [question(header="x" * 13)]}, False),
        ({"questions": [question(question="  ")]}, False),
        ({"questions": [question(header="")]}, False),
        ({"questions": [question(options=[{"label": " "}, {"label": "B"}])]}, False),
        (
            {"questions": [question(options=[{"label": "x" * 201}, {"label": "B"}])]},
            False,
        ),
        (
            {"questions": [{k: v for k, v in question().items() if k != "header"}]},
            False,
        ),
    ],
)
def test_ask_user_question_validation(kwargs, ok):
    result = AskUserQuestionLLMTool().call(**kwargs)
    if ok:
        assert result == {
            "status": "shown",
            "note": "The user's answers will arrive as their next message.",
        }
    else:
        assert "error" in result


def todo(status="pending", **overrides) -> dict:
    return {"content": "Do it", "active_form": "Doing it", "status": status} | overrides


@pytest.mark.parametrize(
    "kwargs, ok",
    [
        ({"todos": [todo("completed"), todo("in_progress"), todo()]}, True),
        ({"todos": [todo()] * 21}, False),
        ({"todos": [todo("done")]}, False),
        ({"todos": [todo("in_progress")] * 2}, False),
        ({"todos": [todo(content="x" * 201)]}, False),
        ({"todos": [todo(content=" ")]}, False),
        ({"todos": [todo(active_form="")]}, False),
    ],
)
def test_update_todos_validation(kwargs, ok):
    result = UpdateTodosLLMTool().call(**kwargs)
    if ok:
        assert result == {"status": "ok"}
    else:
        assert "error" in result


def test_summary_and_note_use_latest_call_that_parsed():
    def call(name: str, args: dict) -> dict:
        return {"function": {"name": name, "arguments": json.dumps(args)}}

    entries = [
        {"role": "assistant", "tool_calls": [call("update_todos", {"todos": []})]},
        {
            "role": "assistant",
            "tool_calls": [
                call("update_todos", {"todos": [todo("in_progress")]}),
                call("ask_user_question", {"questions": [question()]}),
            ],
        },
        {"role": "assistant", "tool_calls": [call("update_todos", {"todos": "x"})]},
        {"role": "assistant", "tool_calls": [call("ask_user_question", {})]},
    ]

    assert summarize_ui_tool_calls(entries) == "Plan:\n- [in_progress] Do it"
    assert asked_questions_note(entries) == "Asked questions:\n1. Which one?"


def test_summary_skips_empty_plan():
    entries = [
        {
            "role": "assistant",
            "tool_calls": [
                {
                    "function": {
                        "name": "update_todos",
                        "arguments": json.dumps({"todos": []}),
                    }
                }
            ],
        }
    ]

    assert summarize_ui_tool_calls(entries) == ""


def test_ui_tool_schemas_have_no_refs():
    for tool in (AskUserQuestionLLMTool(), UpdateTodosLLMTool()):
        assert "$defs" not in json.dumps(tool.spec_parameters)
        assert "$ref" not in json.dumps(tool.spec_parameters)


@pytest.mark.parametrize(
    "variables, expected",
    [
        ({WORKFLOW_URL_KEY: ""}, {"ask_user_question", "update_todos"}),
        ({}, set()),
    ],
)
def test_builder_tools_include_ui_tools_only_for_builder(variables, expected):
    set_session_state({"variables": variables})
    tools = get_current_builder_tools(SimpleNamespace(uid="uid"))
    assert {"ask_user_question", "update_todos"} & set(tools) == expected


@pytest.mark.parametrize(
    "current_sr, expected",
    [
        (SimpleNamespace(), "Done."),
        (None, "<think>\n\nplanning\n\n</think>\n\nDone."),
    ],
)
def test_ask_gooey_reply_drops_thinking(current_sr, expected):
    entry = {"content": "<think>\n\nplanning\n\n</think>\n\nDone."}
    assert harness._reply_text(entry, current_sr) == expected
