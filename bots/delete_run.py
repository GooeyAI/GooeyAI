from __future__ import annotations

import datetime
import re
import typing
from collections import defaultdict
from urllib.parse import unquote

from django.db import transaction
from django.db.models import Q
from django.db.models.fields.json import KT
from loguru import logger

from app_users.models import AppUser
from bots.models import (
    BotIntegration,
    BotIntegrationAnalysisRun,
    BotIntegrationScheduledRun,
    MessageThread,
    PublishedRun,
    PublishedRunVersion,
    SavedRun,
    Workflow,
    WorkflowMetadata,
)
from daras_ai_v2 import settings
from daras_ai_v2.exceptions import UserError
from daras_ai_v2.gcs_v2 import GCS_BASE_URL
from daras_ai_v2.preview_img import list_preview_object_names
from files.models import UploadedFile
from files.tasks import purge_deleted_runs
from functions.models import CalledFunction

BotLink = BotIntegration | BotIntegrationAnalysisRun | BotIntegrationScheduledRun


class RunDeleteRefused(UserError):
    pass


@transaction.atomic
def delete_run(sr: SavedRun, *, user: AppUser):
    """
    Empty a run, the rest of its chat, and the runs they started as tool calls. The rows stay
    for billing. Anyone else who uses one of the runs gets their own copy first.

    Raises RunDeleteRefused, and changes nothing, if any run of the chat must stay.
    """
    chat_runs, thread = _lock_runs(sr)
    if not chat_runs:
        return  # already deleted

    runs = _checked_runs(chat_runs, user, thread, lock_tools=True)

    file_ids = [file.id for file in get_output_files(runs)]
    for run in runs:
        _give_others_a_copy(run)

    run_ids = [run.id for run in runs]
    if thread:
        run_ids += _find_title_run_ids(chat_runs)
    # update() and not save(), to keep updated_at
    SavedRun.objects.filter(id__in=run_ids).update(
        is_deleted=True, **SavedRun.DELETED_CONTENT
    )
    if thread:
        # never delete the thread, that cascades to its runs
        thread.title = ""
        thread.save(update_fields=["title"])

    transaction.on_commit(lambda: _start_purge(run_ids, file_ids), robust=True)


def can_show_delete_run(sr: SavedRun, *, user: AppUser) -> bool:
    return _has_delete_permission(sr, user) and not _chat_refusal(sr, sr.message_thread)


class RunDeletePreview(typing.NamedTuple):
    runs: list[SavedRun]
    tool_runs: list[SavedRun]
    files: list[UploadedFile]
    others_get_a_copy: bool
    # the run owner's bots and bot scripts that stop
    stopped: list[BotLink]


def preview_run_delete(sr: SavedRun, *, user: AppUser) -> RunDeletePreview:
    """What delete_run() would do, or refuse, without locking or writing."""
    thread = sr.message_thread
    runs = [sr]
    if thread:
        runs = list(
            thread.saved_runs.filter(is_deleted=False).defer("state").order_by("id")
        )
    others_get_a_copy = False
    stopped = []
    checked_runs = _checked_runs(runs, user, thread, lock_tools=False)
    for run in checked_runs:
        # the run can't be deleted if one of these is its owner's
        if _get_published_runs(run):
            others_get_a_copy = True
        for link in _get_bot_links(run):
            if _get_owner(link)[0] not in (None, run.uid) and _can_owner_open(
                link, run
            ):
                others_get_a_copy = True
            # a published workflow takes precedence over a linked run
            elif not link.published_run_id:
                stopped.append(link)
    return RunDeletePreview(
        runs=runs,
        tool_runs=checked_runs[len(runs) :],
        files=get_output_files(checked_runs),
        others_get_a_copy=others_get_a_copy,
        stopped=stopped,
    )


def get_output_files(
    runs: list[SavedRun], *, state: dict | None = None
) -> list[UploadedFile]:
    """
    Files that these runs made and returned as output, to delete with them.

    A run also gets linked to files that others go on using, e.g. the cached copy of a
    Google Drive document that it was the first to read. Those are not in its output.

    `state` replaces the saved one, for a worker that finishes after the delete.
    """
    files_by_run = defaultdict(list)
    for file in (
        UploadedFile.objects.filter(
            saved_run__in=runs,
            is_user_uploaded=False,
            bucket_name=settings.GCS_PUBLIC_BUCKET_NAME,
        )
        .select_related("metadata")
        .order_by("id")
    ):
        files_by_run[file.saved_run_id].append(file)
    if not files_by_run:
        return []

    # staff can use the output of a test run on a recipe page, and delete the run later
    kept = _get_recipe_page_object_names()
    ret = []
    for run in runs:
        if not files_by_run[run.id]:
            continue
        # one at a time, a state can be large
        run_state = state or SavedRun.objects.values_list("state", flat=True).get(
            id=run.id
        )
        urls = _find_output_urls(run, run_state)
        for file in files_by_run[run.id]:
            names = {file.object_name, *list_preview_object_names(file.object_name)}
            if unquote(file.f_url) in urls and names.isdisjoint(kept):
                ret.append(file)
    return ret


def _find_output_urls(run: SavedRun, state: dict) -> set[str]:
    response_model = Workflow(run.workflow).page_cls.ResponseModel
    output = {k: v for k, v in state.items() if k in response_model.model_fields}
    # a tool can return a document that the run has read. These links end in #page=1
    read = {url.split("#")[0] for url in _find_output_strings(state.get("references"))}
    return {unquote(url) for url in _find_output_strings(output) if url not in read}


def _find_output_strings(value: typing.Any) -> typing.Iterator[str]:
    match value:
        case dict():
            for key, item in value.items():
                if key not in NOT_OUTPUT_FILES:
                    yield from _find_output_strings(item)
        case list():
            for item in value:
                yield from _find_output_strings(item)
        case str():
            yield value


# response fields that can hold a link to a file the run only read
NOT_OUTPUT_FILES = {
    "final_prompt",
    "input_image",
    "output_text",
    "raw_input_text",
    "raw_output_text",
    "references",
}


def _lock_runs(sr: SavedRun) -> tuple[list[SavedRun], MessageThread | None]:
    thread = None
    query = Q(id=sr.id)
    thread_id = SavedRun.objects.values_list("message_thread_id", flat=True).get(
        id=sr.id
    )
    if thread_id:
        # thread first, like the bots do. This also holds off new runs in the chat
        thread = MessageThread.objects.select_for_update().get(id=thread_id)
        query |= Q(message_thread_id=thread_id)
    # each turn of a chat holds all the earlier ones, so don't load every state at once
    runs = list(
        SavedRun.objects.select_for_update().filter(query).defer("state").order_by("id")
    )
    if any(run.id == sr.id and run.is_deleted for run in runs):
        return [], thread
    return [run for run in runs if not run.is_deleted], thread


def _checked_runs(
    runs: list[SavedRun],
    user: AppUser,
    thread: MessageThread | None,
    *,
    lock_tools: bool,
) -> list[SavedRun]:
    for run in runs:
        if refusal := _get_refusal(run, user, thread):
            raise refusal
    return runs + _deletable_tool_runs(runs, user, lock=lock_tools)


def _deletable_tool_runs(
    runs: list[SavedRun], user: AppUser, *, lock: bool
) -> list[SavedRun]:
    """Runs that these runs started as tool calls, one level deep.

    One that can't be deleted is skipped: the user asked to delete the run they see, and
    a tool run they saved as a workflow is a separate thing that they chose to keep.
    """
    run_ids = [run.id for run in runs]
    tool_run_ids = CalledFunction.objects.filter(saved_run__in=run_ids).values(
        "function_run_id"
    )
    tool_runs = (
        SavedRun.objects.filter(
            id__in=tool_run_ids,
            is_deleted=False,
            # part of another chat, which can only be deleted as a whole
            message_thread=None,
        )
        .exclude(id__in=run_ids)
        .defer("state")
        .order_by("id")
    )
    if lock:
        tool_runs = tool_runs.select_for_update()
    ret = []
    for run in tool_runs:
        if run.run_status and not user.is_admin():
            raise RunDeleteRefused(
                "A tool is still running. Wait for it to finish, then try again.",
                status_code=400,
            )
        if refusal := _get_refusal(run, user, None):
            logger.info(f"keeping tool run {run.id}: {refusal}")
        else:
            ret.append(run)
    return ret


def _get_refusal(
    run: SavedRun, user: AppUser, thread: MessageThread | None
) -> RunDeleteRefused | None:
    noun = "chat" if thread else "run"
    if not _has_delete_permission(run, user):
        message = "You don't have permission to delete this run."
        if thread:
            message = (
                "This chat has messages from someone else, so you can't delete it."
            )
        return RunDeleteRefused(message, status_code=403)

    published_runs = _get_published_runs(run)
    if any(pr.is_root() for pr in published_runs):
        return RunDeleteRefused(
            f"This {noun} is used by a Gooey.AI recipe page, so it can't be deleted.",
            status_code=400,
        )
    if refusal := _chat_refusal(run, thread):
        return refusal
    is_gooey_admin = user.is_admin()
    if run.is_flagged and not is_gooey_admin:
        return RunDeleteRefused(
            f"Our support team is reviewing this {noun}, so it can't be deleted.",
            status_code=403,
        )
    if run.run_status and not is_gooey_admin:
        return RunDeleteRefused(
            f"This {noun} is still running. Wait for it to finish, then delete it.",
            status_code=400,
        )

    for pr in published_runs:
        if _get_owner(pr)[0] not in (None, run.uid):
            continue
        # an admin can delete a run that someone else saved
        whose = "your" if run.uid == user.uid else "the"
        name = f"{whose} workflow '{pr.title or 'Untitled'}'"
        if not can_see_name(pr, user):
            name = "a private workflow of its creator"
        return RunDeleteRefused(
            f"This {noun} is saved in {name}. Delete that workflow first, then delete "
            f"this {noun}.",
            status_code=400,
        )


def can_see_name(link: PublishedRun | BotIntegration, user: AppUser) -> bool:
    """A team admin can delete a run that a member uses in their personal workspace."""
    return user.is_admin() or link.workspace in user.cached_workspaces


def _has_delete_permission(run: SavedRun, user: AppUser) -> bool:
    return bool(
        user.is_admin()
        or (run.uid and run.uid == user.uid)
        or (run.workspace and run.workspace.get_admins().filter(id=user.id).exists())
    )


def _chat_refusal(
    run: SavedRun, thread: MessageThread | None
) -> RunDeleteRefused | None:
    # both save the text in the Message table of a bot as well
    if run.surface == SavedRun.Surface.builder_prompt:
        return RunDeleteRefused(
            "Ask Gooey chats can't be deleted yet.", status_code=400
        )
    if (
        run.surface in (SavedRun.Surface.deployment, SavedRun.Surface.analysis)
        or (thread and thread.bot_conversation_id)
        or run.messages.exists()
        or run.analysis_messages.exists()
    ):
        return RunDeleteRefused(
            "This came from a deployed bot, so it can't be deleted.", status_code=400
        )


def _give_others_a_copy(run: SavedRun):
    links_by_owner = defaultdict(list)
    bot_links = [link for link in _get_bot_links(run) if _can_owner_open(link, run)]
    for link in [*_get_published_runs(run), *bot_links]:
        uid, workspace_id = _get_owner(link)
        if uid not in (None, run.uid):
            links_by_owner[uid, workspace_id].append(link)

    for (uid, workspace_id), links in links_by_owner.items():
        copy = run.clone(
            uid=uid,
            surface=run.surface,
            is_flagged=run.is_flagged,
        )
        # the original keeps the price, so usage is not counted twice
        copy.price = 0
        # clone() replaces None with the workspace of the original
        copy.workspace_id = workspace_id
        copy.save()
        # auto_now and auto_now_add ignore what we pass. The same created_at as its parent
        # also tells a copy from a rerun
        SavedRun.objects.filter(id=copy.id).update(
            created_at=run.created_at, updated_at=run.updated_at
        )
        for link in links:
            type(link).objects.filter(id=link.id, saved_run=run).update(saved_run=copy)
            if isinstance(link, PublishedRun):
                link.versions.filter(saved_run=run).update(saved_run=copy)


def _get_published_runs(run: SavedRun) -> list[PublishedRun]:
    """Workflows that use the run, in their current or any old version."""
    pr_ids = {
        *run.published_runs.values_list("id", flat=True),
        *PublishedRunVersion.objects.filter(saved_run=run).values_list(
            "published_run_id", flat=True
        ),
    }
    return list(
        PublishedRun.objects.filter(id__in=pr_ids).select_related(
            "created_by", "workspace__created_by"
        )
    )


def _get_bot_links(run: SavedRun) -> list[BotLink]:
    """Bots, analysis scripts and scheduled scripts linked straight to the run."""
    return [
        *run.botintegrations.select_related("created_by", "workspace__created_by"),
        *run.analysis_runs.select_related(
            "bot_integration__created_by", "bot_integration__workspace__created_by"
        ),
        *run.scheduled_runs.select_related(
            "bot_integration__created_by", "bot_integration__workspace__created_by"
        ),
    ]


def _can_owner_open(link: BotLink, run: SavedRun) -> bool:
    """
    A link could be saved without access to the run. A copy would then show the owner of
    the bot a private run, so the bot or script stops instead.
    """
    page_cls = Workflow(run.workflow).page_cls
    pr = run.parent_published_run() or page_cls.get_root_pr()
    return page_cls.is_user_authorized_for_run(_get_owner_user(link), run, pr)


def _get_owner(link: PublishedRun | BotLink) -> tuple[str | None, int | None]:
    owner = _get_owner_user(link)
    if isinstance(link, (BotIntegrationAnalysisRun, BotIntegrationScheduledRun)):
        link = link.bot_integration
    return owner and owner.uid, link.workspace_id


def _get_owner_user(link: PublishedRun | BotLink) -> AppUser | None:
    if isinstance(link, (BotIntegrationAnalysisRun, BotIntegrationScheduledRun)):
        link = link.bot_integration
    # the creator's account may be gone
    return link.created_by or (link.workspace and link.workspace.created_by)


def _find_title_run_ids(runs: list[SavedRun]) -> list[int]:
    """
    The internal runs that wrote the title of a chat, one per message. Each has a copy of the
    chat in its variables. See VideoBots.py:run_conversation_title_generator
    """
    created = Q()
    for run in runs:
        # they start right after the message. This keeps us from reading every state.
        # The uid can differ, if the message was sent before signing in
        end = run.created_at + datetime.timedelta(minutes=1)
        created |= Q(created_at__range=(run.created_at, end))
    title_runs = SavedRun.objects.filter(
        created,
        surface=SavedRun.Surface.internal,
        is_deleted=False,
        # staff can save one as the workflow that writes the titles
        published_runs=None,
        published_run_versions=None,
    ).values_list("id", KT("state__variables__web_url"))
    return [
        id_
        for id_, web_url in title_runs
        # not the whole url, the page's slug can change
        if web_url and any(run.run_id and run.run_id in web_url for run in runs)
    ]


def _get_recipe_page_object_names() -> set[str]:
    pages = PublishedRun.objects.filter(published_run_id="").values_list(
        "saved_run__state", "notes", "photo_url", "banner_url", "video_url"
    )
    images = WorkflowMetadata.objects.values_list("default_image", "meta_image")
    object_names = set()
    for page in [*pages, *images]:
        object_names |= _find_object_names(list(page))
    return object_names


def _start_purge(run_ids: list[int], file_ids: list[int]):
    try:
        purge_deleted_runs.delay(run_ids, file_ids)
    except Exception:
        # nothing starts it again later, so don't leave the files behind
        logger.exception("failed to queue the purge, running it now")
        purge_deleted_runs(run_ids, file_ids)


def _find_object_names(value: typing.Any) -> set[str]:
    """The objects in our public bucket that a run's state, or any other value, links to."""
    prefix = f"{GCS_BASE_URL}/{settings.GCS_PUBLIC_BUCKET_NAME}/"
    names = {
        unquote(re.split(r"[?#]", url)[0].removeprefix(prefix))
        for url in _find_urls(value)
        if url.startswith(prefix)
    }
    # postgres can't look these up
    return {name for name in names if "\0" not in name}


def _find_urls(value: typing.Any) -> typing.Iterator[str]:
    match value:
        case dict():
            for item in value.values():
                yield from _find_urls(item)
        case list():
            for item in value:
                yield from _find_urls(item)
        case str():
            # a file name with spaces is not always encoded
            if value.startswith("http"):
                yield value
            for url in URL_RE.findall(value):
                yield url.rstrip(".,;:!")


# also finds links inside markdown and html
URL_RE = re.compile(r"https?://[^\s\"'<>()\[\]\\]+")
