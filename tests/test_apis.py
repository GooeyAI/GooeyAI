import json

import pytest
from furl import furl
from starlette.testclient import TestClient

from bots.models import SavedRun
from daras_ai_v2.all_pages import all_test_pages
from daras_ai_v2.base import BasePage
from server import app
from tests.workflow_cases import CASES, WorkflowCase, create_case_data

client = TestClient(app, headers={"Authorization": "Token None"})


def test_every_request_param_is_covered():
    for page_cls in all_test_pages:
        covered = {
            param
            for case in CASES
            if case.page_cls == page_cls
            for param in case.inputs
        }
        missing = (
            page_cls.RequestModel.model_fields.keys()
            - BasePage.RequestModel.model_fields.keys()
            - covered
        )
        assert not missing, f"Add these {page_cls.__name__} params to workflow_cases.py"


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.id)
def test_workflow_api(
    case: WorkflowCase,
    transactional_db,
    force_authentication,
    mock_celery_tasks,
    make_example,
    subtests,
):
    create_case_data(make_example)
    # has only the outputs, so any param found on a new run came from the request
    pr = make_example(case.page_cls, case.outputs)
    slug = case.page_cls.canonical_slug()
    request = dict(
        params=dict(example_id=pr.published_run_id),
        json=case.inputs,
        follow_redirects=False,
    )

    with subtests.test("sync"):
        r = client.post(f"/v2/{slug}/", **request)
        assert r.status_code == 200, r.text
        _assert_run(case, r.json()["id"], r.json()["output"])

    with subtests.test("async"):
        r = client.post(f"/v3/{slug}/async/", **request)
        assert r.status_code == 202, r.text
        r = client.get(furl(r.json()["status_url"]).set(origin=None).url)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "completed", r.text
        _assert_run(case, r.json()["run_id"], r.json()["output"])


def _assert_run(case: WorkflowCase, run_id: str, output: dict):
    state = SavedRun.objects.get(run_id=run_id).state
    for param, value in case.inputs.items():
        assert state[param] == value, param
    # the status API also returns the optional fields that a run left out, so compare the models
    ResponseModel = case.page_cls.ResponseModel
    assert ResponseModel.model_validate(output) == ResponseModel.model_validate(
        case.outputs
    )


def test_api_rejects_missing_and_invalid_params(
    transactional_db, force_authentication, subtests
):
    for page_cls in all_test_pages:
        with subtests.test(page_cls.__name__):
            _test_api_rejects_missing_and_invalid_params(page_cls)
    assert not SavedRun.objects.filter(is_api_call=True).exists()


def _test_api_rejects_missing_and_invalid_params(page_cls: type[BasePage]):
    url = f"/v2/{page_cls.canonical_slug()}/"
    required = {
        name
        for name, field in page_cls.RequestModel.model_fields.items()
        if field.is_required()
    }
    if required:
        r = client.post(url, json={})
        assert r.status_code == 422, r.text
        assert {error["loc"][-1] for error in r.json()["detail"]} == required

    r = client.post(url, json={"settings": {"retention_policy": "forever"}})
    assert r.status_code == 422, r.text
    assert ["body", "settings", "retention_policy"] in [
        error["loc"] for error in r.json()["detail"]
    ]


def test_every_slug_has_an_api():
    paths = {route.path for route in app.routes}
    for page_cls in all_test_pages:
        for slug in page_cls.slug_versions:
            assert {
                f"/v2/{slug}/",
                f"/v2/{slug}/form/",
                f"/v3/{slug}/async/",
                f"/v3/{slug}/async/form/",
                f"/v3/{slug}/status/",
            } <= paths


def test_form_api_uploads_files(
    transactional_db, force_authentication, mock_celery_tasks, monkeypatch
):
    monkeypatch.setattr(
        "routers.api.upload_file_from_bytes",
        lambda filename, *args, **kwargs: f"https://example.com/{filename}",
    )
    r = client.post(
        "/v2/copilot/form/",
        data={"json": json.dumps({"input_prompt": "What is this?"})},
        files=[
            ("input_images", ("a.png", b"a", "image/png")),
            ("input_images", ("b.png", b"b", "image/png")),
            ("input_audio", ("c.wav", b"c", "audio/wav")),
        ],
    )
    assert r.status_code == 200, r.text
    state = SavedRun.objects.get(run_id=r.json()["id"]).state
    assert state["input_prompt"] == "What is this?"
    assert state["input_images"] == [
        "https://example.com/a.png",
        "https://example.com/b.png",
    ]
    assert state["input_audio"] == "https://example.com/c.wav"


def test_get_balance(transactional_db, force_authentication):
    r = client.get("/v1/balance/", follow_redirects=False)
    assert r.status_code == 200, r.text
