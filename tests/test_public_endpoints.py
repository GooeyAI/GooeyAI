import json
from pathlib import Path
from unittest.mock import patch

import pytest
import requests
from starlette.routing import Route
from starlette.testclient import TestClient

from bots.models import (
    CHATML_ROLE_ASSISTANT,
    CHATML_ROLE_USER,
    BotIntegration,
    Conversation,
    Message,
    Platform,
    get_default_published_run_workspace,
)
from daras_ai_v2.all_pages import all_test_pages
from daras_ai_v2.fastapi_tricks import get_route_path
from daras_ai_v2.layout_v2 import can_use_layout_v2
from recipes.VideoBots import VideoBotsPage
from routers import facebook_api
from routers.root import RecipeTabs, integrations_stats_route
from routers.slack_api import slack_connect_redirect, slack_connect_redirect_shortcuts
from server import app
from tests.workflow_cases import CASES, WorkflowCase, create_case_data

client = TestClient(app)

excluded_endpoints = [
    facebook_api.fb_webhook_verify.__name__,  # gives 403
    slack_connect_redirect.__name__,
    slack_connect_redirect_shortcuts.__name__,
    "get_run_status",  # needs query params
    "get_balance",  # needs authentication
]

route_paths = [
    route.path
    for route in app.routes
    if (
        isinstance(route, Route)
        and "GET" in route.methods
        and not route.param_convertors
        and route.endpoint.__name__ not in excluded_endpoints
    )
]


def test_all_get(transactional_db, subtests):
    for path in route_paths:
        with subtests.test(path):
            r = client.get(path, follow_redirects=False)
            assert r.is_success or r.is_redirect, r.content


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.id)
def test_workflow_pages(case: WorkflowCase, workflow_page, make_example, subtests):
    create_case_data(make_example)
    pr = make_example(case.page_cls, case.inputs | case.outputs)
    slug = case.page_cls.canonical_slug()
    for tab in RecipeTabs:
        # the Usage tab only exists on recipes forked to layout v2; every other recipe 404s it
        if tab == RecipeTabs.usage and not can_use_layout_v2(slug):
            continue
        with subtests.test(tab.name):
            page = _load_page(tab.url_path(slug, "test-run-slug", pr.published_run_id))
            assert pr.title in page
            if tab == RecipeTabs.run:
                for field in case.outputs.keys() - set(case.not_shown):
                    for text in _get_texts(case.outputs[field]):
                        # citations are shown as links
                        assert text.split(" [1]")[0] in page, field


def _get_texts(value) -> list[str]:
    """Every string in the output, however deeply nested."""
    match value:
        case str():
            return [value]
        case dict():
            return [text for item in value.values() for text in _get_texts(item)]
        case list():
            return [text for item in value for text in _get_texts(item)]
        case _:
            return []


def test_new_run_page(workflow_page, subtests):
    """The page of a workflow that nobody has saved an example of yet, on every slug."""
    for page_cls in all_test_pages:
        for slug in page_cls.slug_versions:
            # the "tools" slug collides with the /tools/{toolkit_slug}/{tool_slug} tool_page route
            if slug == "tools":
                continue
            with subtests.test(slug):
                _load_page(f"/{slug}/")


def test_integration_stats_route(transactional_db, force_authentication, make_example):
    bi = BotIntegration.objects.create(
        name="test bot",
        platform=Platform.WEB,
        published_run=make_example(VideoBotsPage, {}),
        created_by=force_authentication,
        workspace_id=get_default_published_run_workspace(),
    )
    for i in range(5):
        convo = Conversation.objects.create(
            bot_integration=bi, web_user_id=f"test-user-id-{i % 2}"
        )
        for _ in range(10):
            for role in (CHATML_ROLE_USER, CHATML_ROLE_ASSISTANT):
                Message.objects.create(
                    conversation=convo, role=role, content="test-message"
                )
    page = _load_page(
        get_route_path(
            integrations_stats_route,
            path_params=dict(
                page_slug="test-slug", integration_id=bi.api_integration_id()
            ),
        )
    )
    for text in ("2 Active Users", "5 Conversations", "100 Total Messages"):
        assert text in page


def test_inbuilt_tool_page_get(transactional_db):
    from functions.inbuilt_tools import GooeyToolkit, UpdateConversationTitleLLMTool
    from routers.root import tool_page

    url = get_route_path(
        tool_page,
        path_params=dict(
            toolkit_slug=GooeyToolkit.inbuilt.name,
            tool_slug=UpdateConversationTitleLLMTool.name,
        ),
    )
    r = client.get(url, follow_redirects=True)
    assert r.is_success, r.content
    assert UpdateConversationTitleLLMTool.label in r.text


def _load_page(url: str) -> str:
    for _ in range(10):
        r = client.post(url, json={}, follow_redirects=False)
        if r.is_redirect:
            url = r.headers["Location"]
            continue
        assert r.is_success, r.content
        # leave out the session state, which has all the text of a run even if it isn't shown
        return json.dumps(r.json()["children"])
    raise AssertionError(f"Too many redirects: {url}")


@pytest.fixture
def workflow_page(transactional_db, make_example):
    """What a workflow page needs besides the run: the Gooey Builder and provider options."""
    builder = BotIntegration.objects.create(
        name="builder",
        platform=Platform.WEB,
        published_run=make_example(VideoBotsPage, {}),
    )
    with (
        patch.object(requests.Session, "request", _mock_example_files),
        patch("daras_ai_v2.settings.GOOEY_BUILDER_INTEGRATION_ID", builder.id),
        patch(
            "recipes.DocExtract.azure_document_intelligence_models",
            return_value={"azure-prebuilt-layout": "Layout"},
        ),
        patch(
            "daras_ai_v2.text_to_speech_settings_widgets.fetch_elevenlabs_voices",
            return_value={"21m00Tcm4TlvDq8ikWAM": "Rachel"},
        ),
    ):
        yield


real_request = requests.Session.request


def _mock_example_files(self, method, url, **kwargs):
    """Pages download some of their inputs, to preview an image or count the rows of a sheet."""
    if not url.startswith("https://example.com/"):
        return real_request(self, method, url, **kwargs)
    r = requests.Response()
    r.status_code = 200
    r.url = url
    if url.endswith(".csv"):
        r.headers["Content-Type"] = "text/csv"
        r._content = b"question,answer\nWhen do I transplant rice?,After 25 days\n"
    else:
        r.headers["Content-Type"] = "image/png"
        r._content = Path("static/face.png").read_bytes()
    return r
