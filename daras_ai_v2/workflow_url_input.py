import typing

import yarl

import gooey_gui as gui
from django.db.models import Q

from app_users.models import AppUser
from bots.models import PublishedRun, SavedRun, SavedRunDeleted, Workflow
from daras_ai_v2.base import BasePage
from daras_ai_v2.breadcrumbs import get_title_breadcrumbs
from daras_ai_v2.enum_selector_widget import BLANK_OPTION
from daras_ai_v2.exceptions import UserError
from daras_ai_v2.fastapi_tricks import resolve_url
from daras_ai_v2.query_params_util import extract_query_params


def workflow_url_input(
    *,
    page_cls: typing.Type[BasePage],
    key: str,
    internal_state: dict,
    del_key: str = None,
    current_user: AppUser | None = None,
    allow_none: bool = False,
    include_root: bool = True,
) -> tuple[typing.Type[BasePage], SavedRun, PublishedRun | None] | None:
    init_workflow_selector(internal_state, key)

    with gui.div(className="d-flex align-items-center"):
        if not internal_state.get("workflow") and internal_state.get("url"):
            with gui.div(className="flex-grow-1"):
                url = gui.text_input(
                    "",
                    key=key,
                    value=internal_state.get("url"),
                    placeholder="https://gooey.ai/.../?run_id=...",
                )
            edit_done_button(key)
        else:
            internal_state["workflow"] = page_cls.workflow
            with gui.div(className="flex-grow-1"):
                options = get_published_run_options(
                    page_cls, current_user=current_user, include_root=include_root
                )
                options.update(internal_state.get("--added_workflows", {}))
                with gui.div(className="pt-1"):
                    url = gui.selectbox(
                        "",
                        key=key,
                        options=options,
                        value=internal_state.get("url"),
                        format_func=lambda x: options[x] if x else BLANK_OPTION,
                        allow_none=allow_none,
                    )
                    if not url:
                        return
            edit_button(key)
        gui.url_button(url)
        if del_key:
            del_button(del_key)

    try:
        ret = url_to_runs(url)
    except Exception as e:
        ret = None
        render_workflow_url_error(e)
    internal_state["url"] = url
    return ret


def render_workflow_url_error(e: Exception):
    if isinstance(e, UserError):
        gui.error(e.message)
    else:
        gui.error(repr(e))


def edit_done_button(key: str):
    gui.button(
        '<i class="fa-regular fa-square-check text-success"></i>',
        key=key + ":edit-done",
        type="tertiary",
    )


def edit_button(key: str):
    gui.button(
        '<i class="fa-regular fa-pencil text-warning"></i>',
        key=key + ":edit-mode",
        type="tertiary",
    )


def del_button(key: str):
    gui.button(
        '<i class="fa-regular fa-trash text-danger"></i>',
        key=key,
        type="tertiary",
    )


def init_workflow_selector(
    internal_state: dict,
    key: str,
) -> dict:
    if gui.session_state.get(key + ":edit-done"):
        gui.session_state.pop(key + ":edit-mode", None)
        gui.session_state.pop(key + ":edit-done", None)
        gui.session_state.pop(key, None)

    if gui.session_state.get(key + ":edit-mode"):
        internal_state.pop("workflow", None)

    elif not internal_state.get("workflow") and internal_state.get("url"):
        try:
            _, sr, pr = url_to_runs(str(internal_state["url"]))
        except Exception:
            return

        workflow = sr.workflow
        page_cls = Workflow(workflow).page_cls
        if pr and pr.saved_run_id == sr.id:
            url = pr.get_app_url()
        else:
            url = sr.get_app_url()
        title = get_title_breadcrumbs(page_cls, sr, pr).title_with_prefix()

        internal_state["workflow"] = workflow
        internal_state["url"] = url

        internal_state.setdefault("--added_workflows", {})[url] = title


def url_to_runs(
    url: str,
) -> tuple[typing.Type[BasePage], SavedRun, PublishedRun]:
    page_cls, query_params = resolve_workflow_url(url)
    try:
        sr, pr = page_cls.get_sr_pr_from_query_params(**query_params)
    except SavedRunDeleted as e:
        raise LinkedRunNotFound(e.message, status_code=400) from e
    except SavedRun.DoesNotExist as e:
        raise LinkedRunNotFound(
            "This run was deleted or does not exist.", status_code=400
        ) from e
    except PublishedRun.DoesNotExist as e:
        raise LinkedWorkflowNotFound(
            "This workflow was deleted or does not exist.", status_code=400
        ) from e
    return page_cls, sr, pr


class LinkedRunNotFound(UserError, SavedRun.DoesNotExist):
    """Also a `DoesNotExist`, so callers that already handle a missing run still do."""


class LinkedWorkflowNotFound(UserError, PublishedRun.DoesNotExist):
    """Also a `DoesNotExist`, so callers that already handle a missing workflow still do."""


def resolve_workflow_url(url: str) -> tuple[type[BasePage], dict]:
    from daras_ai_v2.all_pages import page_slug_map, normalize_slug

    assert url, "URL is required"
    match = resolve_url(url)
    assert match, "Not a valid Gooey.AI URL"
    page_cls = page_slug_map[normalize_slug(match.matched_params["page_slug"])]
    example_id, run_id, uid = extract_query_params(yarl.URL(url).query)
    example_id = example_id or match.matched_params.get("example_id") or ""
    query_params = dict(example_id=example_id, run_id=run_id, uid=uid)
    return page_cls, query_params


@gui.cache_in_session_state
def get_published_run_options(
    page_cls: typing.Type[BasePage],
    current_user: AppUser | None = None,
    include_root: bool = True,
) -> dict[str, str]:
    # approved examples
    pr_query = PublishedRun.approved_example_q()
    if current_user:
        # user's saved runs
        pr_query |= Q(created_by=current_user)
    saved_runs_and_examples = PublishedRun.objects.select_related(
        "saved_run__workflow_metadata"
    ).filter(
        pr_query,
        workflow=page_cls.workflow,
    )
    saved_runs_and_examples = sorted(
        saved_runs_and_examples,
        reverse=True,
        key=lambda pr: (
            # user's saved first
            int(bool(current_user and pr.created_by_id == current_user.id)),
            pr.example_priority,  # higher priority first
            pr.updated_at,  # newer first
        ),
    )
    options_dict = {
        pr.get_app_url(): get_title_breadcrumbs(
            page_cls, pr.saved_run, pr
        ).title_with_prefix()
        for pr in saved_runs_and_examples
    }

    if include_root:
        # include root recipe if requested
        options_dict = {
            page_cls.get_root_pr().get_app_url(): "Default",
        } | options_dict

    return options_dict
