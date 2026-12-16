import json
from unittest.mock import patch

import pytest

from ai_models.models import AIModelSpec
from daras_ai_v2.exceptions import UserError
from recipes.BulkEval import (
    MAX_JUDGE_SUBMISSIONS,
    CandidateEvaluationTool,
    TaskResult,
    _run_evaluation_job,
)

VALID = {
    "scores": [
        {"column": "Output Text", "candidates": [{"candidate": "A", "score": 0.5}]}
    ]
}
INVALID = {"scores": []}
LOAD_TOOLS = {"tool_names": ["submit_evaluation"]}


def test_judge_stops_once_scores_are_accepted():
    result, rounds = run_judge([VALID] * 50)
    assert result.evaluation_result["scores"] == VALID["scores"]
    assert rounds == 1


def test_judge_can_correct_rejected_scores():
    result, rounds = run_judge([INVALID, VALID])
    assert result.evaluation_result["scores"] == VALID["scores"]
    assert rounds == 2


def test_judge_gives_up_when_scores_are_never_valid():
    with pytest.raises(UserError):
        run_judge([INVALID] * MAX_JUDGE_SUBMISSIONS)


def test_loading_tools_does_not_use_up_a_submission():
    replies = [INVALID] * (MAX_JUDGE_SUBMISSIONS - 1) + [VALID]
    # large schemas make the harness hide submit_evaluation behind load_tools
    with patch("functions.workflow_tools.DYNAMIC_TOOL_SEARCH_THRESHOLD", 0):
        result, _ = run_judge([LOAD_TOOLS] + replies)
    assert result.evaluation_result["scores"] == VALID["scores"]


def run_judge(submissions: list[dict]) -> tuple[TaskResult, int]:
    """Run one job against a fake judge; it fails if asked for more submissions."""
    spec = {
        "output_columns": ["Output Text"],
        "workflow_title_by_candidate": {"A": "Agent A"},
    }
    result = TaskResult(
        evaluation_result={},
        doc_ix=0,
        prompt_idx=0,
        current_rec={},
        input_cols=set(),
        out_df_recs=[],
        ep={"name": "Compare", "prompt": "Score"},
        candidate_spec=spec,
        evaluation_tool=CandidateEvaluationTool(spec),
    )
    streaming = [{"role": "assistant", "content": ""}]
    with patch(
        "daras_ai_v2.harness.run_language_model",
        side_effect=[iter([streaming, [judge_reply(s)]]) for s in submissions],
    ) as run_language_model:
        _run_evaluation_job(AIModelSpec(name="judge", label="Judge"), "Score", result)
    return result, run_language_model.call_count


def judge_reply(submission: dict) -> dict:
    return {
        "role": "assistant",
        "content": "",
        "finish_reason": "stop",
        "tool_calls": [
            {
                "id": "call_1",
                "type": "function",
                "function": {
                    "name": (
                        "load_tools"
                        if submission is LOAD_TOOLS
                        else "submit_evaluation"
                    ),
                    "arguments": json.dumps(submission),
                },
            }
        ],
    }
