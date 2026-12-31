"""The logs a function's result gives the model."""

from unittest.mock import MagicMock, patch

import pytest

from bots.models import SavedRun, Workflow
from functions.inbuilt_tools import BashLLMTool
from functions.models import FunctionTrigger
from recipes.Functions import FunctionsPage
from recipes.VideoBots import VideoBotsPage


@pytest.mark.parametrize(
    "logs, merged",
    [
        # bash, a line each
        ([("log", "a\n"), ("log", "b\n")], [("log", "a\nb")]),
        # the last line of a file without a newline at its end
        ([("log", "a\n"), ("log", "b")], [("log", "a\nb")]),
        # javascript's have none, and may have several lines, or be empty
        (
            [("log", "a"), ("log", ""), ("log", "b\n\nc"), ("log", "d")],
            [("log", "a\n\nb\n\nc\nd")],
        ),
        # trailing spaces and blank lines stay
        (
            [("log", "a  \n"), ("log", "b\n\n"), ("log", "c")],
            [("log", "a  \nb\n\nc")],
        ),
        # only neighbours, in order
        (
            [("log", "a"), ("log", "b"), ("error", "c"), ("log", "d")],
            [("log", "a\nb"), ("error", "c"), ("log", "d")],
        ),
        (
            [("log", "a\n"), ("error", "Output too large, truncated.")],
            [("log", "a"), ("error", "Output too large, truncated.")],
        ),
        ([("warn", " a ")], [("warn", " a ")]),
        ([], []),
        (None, None),
    ],
)
def test_bash_tool_returns_merged_logs(logs, merged):
    state = dict(return_value=1, error="oops", logs=_to_dicts(logs))
    fn_sr = SavedRun(workflow=Workflow.FUNCTIONS, state=state)
    fn_sr.wait_for_celery_result = MagicMock()
    with patch.object(FunctionsPage, "get_root_pr"):
        tool = BashLLMTool(None, {})
    tool.fn_sr.submit_api_call.return_value = (None, fn_sr)
    tool.bind(
        saved_run=SavedRun(),
        workspace=None,
        current_user=None,
        request_model=VideoBotsPage.RequestModel,
        response_model=VideoBotsPage.ResponseModel,
        state={},
        trigger=FunctionTrigger.prompt,
    )

    assert tool.call(command="ls") == dict(
        return_value=1, error="oops", logs=_to_dicts(merged)
    )
    # the run itself keeps an entry for each line
    assert fn_sr.state["logs"] == _to_dicts(logs)


def _to_dicts(entries: list[tuple[str, str]] | None) -> list[dict] | None:
    if entries is None:
        return None
    return [dict(level=level, message=message) for level, message in entries]
