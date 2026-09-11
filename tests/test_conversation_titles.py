from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from bots.models import Platform, SavedRun, Workflow
from daras_ai_v2.breadcrumbs import get_title_breadcrumbs
from recipes.VideoBots import VideoBotsPage
from recipes.VideoBots_v2 import VideoBotsPageV2
from routers.root import RecipeTabs
from widgets import base_header, workflow_cards
from widgets.navigation_sidebar import _sr_to_nav_workflow


@pytest.mark.parametrize("title", ["Relevant tech news", "", "  ", None])
def test_conversation_title_in_header_history_and_sidebar(title, monkeypatch):
    sr, pr = _run(title)
    monkeypatch.setattr(workflow_cards, "_sr_preview", lambda **kwargs: None)
    monkeypatch.setattr(workflow_cards, "run_status_from_run", lambda sr: None)

    expected = title if title and title.strip() else "Run: Company Bot"
    breadcrumbs = get_title_breadcrumbs(VideoBotsPage, sr, pr, RecipeTabs.run)
    assert breadcrumbs.title_with_prefix() == expected
    assert breadcrumbs.h1_title.url == pr.get_app_url()
    assert workflow_cards.history_card(sr, author=None).title == expected
    nav = _sr_to_nav_workflow(sr)
    assert nav.title == expected
    assert nav.image_url == pr.photo_url
    assert nav.href == sr.get_app_url()


def test_published_workflow_does_not_use_conversation_title():
    sr, pr = _run("Conversation title")
    pr.saved_run = sr
    pr.saved_run_id = sr.pk
    assert (
        get_title_breadcrumbs(VideoBotsPage, sr, pr, RecipeTabs.run).h1_title.title
        == "Company Bot"
    )
    assert _author_label(sr, pr) is None


def test_agent_attribution_uses_runner_and_current_prompt_in_both_layouts(monkeypatch):
    sr, pr = _run("Conversation title")
    expected = "Sean ran Company Bot: What's new?"
    labels = []
    monkeypatch.setattr(
        base_header.gui, "html", lambda text, **kwargs: labels.append(text)
    )
    links = []
    monkeypatch.setattr(base_header.gui, "div", lambda **kwargs: nullcontext())
    monkeypatch.setattr(base_header.gui, "dummy", nullcontext)
    monkeypatch.setattr(
        base_header.gui, "link", lambda to: links.append(to) or nullcontext()
    )
    base_header.render_breadcrumbs_with_author(None, sr=sr, pr=pr)
    assert "".join(labels) == "Sean ran Company Bot: What&#x27;s new?"
    assert links == ["https://example.com/Sean/", pr.get_app_url()]

    page = object.__new__(VideoBotsPageV2)
    page.current_sr = sr
    page.current_pr = pr
    page.tab = RecipeTabs.run
    page.request = SimpleNamespace(user=None)
    page.current_workspace = None
    parts = page._top_bar_author()
    assert "".join(part.label for part in parts) == expected
    assert parts[0].href == "https://example.com/Sean/"
    assert parts[2].href == pr.get_app_url()


def test_runner_without_profile_is_not_linked_to_workspace():
    sr, pr = _run("Conversation title")
    sr.created_by.get_handle = lambda: None
    parts = base_header.get_run_author_parts(sr, pr)
    assert parts[0].href is None


def test_runner_without_profile_links_to_own_personal_workspace():
    from daras_ai_v2.fastapi_tricks import get_app_route_url
    from routers.root import explore_page
    from widgets.workflow_search import SearchFilters

    sr, pr = _run("Conversation title")
    sr.created_by.uid = "runner"
    sr.created_by.get_handle = lambda: None
    sr.created_by.get_or_create_personal_workspace = lambda: (
        SimpleNamespace(id=42, handle_id=None),
        False,
    )
    parts = base_header.get_run_author_parts(sr, pr, current_user=sr.created_by)
    assert parts[0].href == get_app_route_url(
        explore_page, query_params=SearchFilters(workspace="42").get_query_params()
    )
    parts = base_header.get_run_author_parts(
        sr, pr, current_user=SimpleNamespace(uid="other")
    )
    assert parts[0].href is None


@pytest.mark.parametrize(
    "platform,call_sid,verb",
    [
        (Platform.WHATSAPP, "", "WhatsApp’d"),
        (Platform.SLACK, "", "Slacked"),
        (Platform.WEB, "", "via Web"),
        (Platform.FACEBOOK, "", "via Messenger"),
        (Platform.INSTAGRAM, "", "via Instagram"),
        (Platform.TELEGRAM, "", "via Telegram"),
        (Platform.TWILIO, "call-1", "Called"),
        (Platform.TWILIO, "", "via SMS"),
    ],
)
def test_deployment_attribution_uses_masked_sender(platform, call_sid, verb):
    sr, pr = _run("Conversation title")
    sr.surface = SavedRun.Surface.deployment
    sr.platform = platform
    sr.message_thread.bot_conversation = SimpleNamespace(
        get_display_name=lambda: "+919876547616", twilio_call_sid=call_sid
    )
    assert _author_label(sr, pr) == (f"+91xxx7616 {verb} Company Bot: What's new?")


def test_deployment_without_conversation_or_prompt():
    sr, pr = _run(None)
    sr.surface = SavedRun.Surface.deployment
    sr.platform = Platform.WHATSAPP
    sr.state = {}
    assert _author_label(sr, pr) == "Unknown sender WhatsApp’d Company Bot"


def test_non_agent_attribution_uses_charged_workspace():
    sr, pr = _run("Should not be used")
    sr.workflow = Workflow.TEXT_TO_SPEECH
    assert _author_label(sr, pr) == "Sean (Charged team) ran 🤖 Copilot"


def _run(title):
    metadata = SimpleNamespace(emoji="🤖", short_title="Copilot", fa_icon="")
    pr = SimpleNamespace(
        title="Company Bot",
        notes="",
        photo_url="https://example.com/bot.png",
        saved_run_id=1,
        saved_run=object(),
        is_root=lambda: False,
        get_app_url=lambda: "https://example.com/agent/company/",
    )
    sr = SimpleNamespace(
        pk=2,
        id=2,
        workflow=Workflow.VIDEO_BOTS,
        surface=SavedRun.Surface.run,
        platform=None,
        message_thread=(
            SimpleNamespace(title=title, bot_conversation=None)
            if title is not None
            else None
        ),
        created_by=SimpleNamespace(
            full_name=lambda: "Sean",
            get_handle=lambda: SimpleNamespace(
                get_app_url=lambda: "https://example.com/Sean/"
            ),
        ),
        workspace=SimpleNamespace(
            display_name=lambda: "Charged team",
            handle_id=1,
            handle=SimpleNamespace(get_app_url=lambda: "https://example.com/team/"),
        ),
        state={"input_prompt": "What's new?"},
        updated_at=None,
        get_workflow_metadata=lambda: metadata,
        get_surface_display=lambda: "Run",
        get_app_url=lambda: "https://example.com/agent/?run_id=2",
        parent_published_run=lambda: pr,
    )
    return sr, pr


def _author_label(sr, pr):
    parts = base_header.get_run_author_parts(sr, pr)
    return "".join(part.label for part in parts) if parts else None
