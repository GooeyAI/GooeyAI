from ai_models.models import AIModelSpec
from daras_ai_v2 import harness
from functions.base_llm_tool import BaseLLMTool
from recipes.VideoBots import VideoBotsPage


class UiTool(BaseLLMTool):
    ui = "X"
    ends_turn = True

    def call(self, **kwargs):
        return {"ok": True}


class PlainTool(BaseLLMTool):
    def call(self, **kwargs):
        return {"ok": True}


def make_tools() -> dict[str, BaseLLMTool]:
    return {
        "ui_tool": UiTool("ui_tool", "Ui", "d", {}),
        "plain_tool": PlainTool("plain_tool", "Plain", "d", {}),
    }


def run_loop(monkeypatch, tool_names: list[str]):
    """Run llm_loop where the model calls `tool_names` once, then ends.

    Returns (number of model calls, final_prompt)."""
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
                        "function": {"name": name, "arguments": "{}"},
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
    return len(calls), response.final_prompt


def test_llm_loop_stops_after_ends_turn_call(monkeypatch):
    n_calls, prompt = run_loop(monkeypatch, ["ui_tool", "plain_tool"])
    assert n_calls == 1
    tool_msgs = [m for m in prompt if m["role"] == "tool"]
    assert {m["tool_call_id"] for m in tool_msgs} == {"call_0", "call_1"}


def test_llm_loop_tags_ui_only_on_ui_tools(monkeypatch):
    _, prompt = run_loop(monkeypatch, ["ui_tool", "plain_tool"])
    by_id = {c["id"]: c for c in prompt[1]["tool_calls"]}
    assert by_id["call_0"]["ui"] == "X"
    assert "ui" not in by_id["call_1"]


def test_llm_loop_continues_after_ordinary_tool(monkeypatch):
    n_calls, _ = run_loop(monkeypatch, ["plain_tool"])
    assert n_calls == 2
