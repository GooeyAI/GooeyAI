import mimetypes
import random
import re
import traceback
import typing
from datetime import datetime

import requests
from django.db import IntegrityError, transaction
from django.db.models import Q, QuerySet
from django.utils import timezone
from fastapi import HTTPException
from pydantic import BaseModel, Field
from sentry_sdk import capture_exception

import gooey_gui as gui
from app_users.models import AppUser
from bots.models import (
    BotIntegration,
    Conversation,
    Feedback,
    Message,
    MessageAttachment,
    Platform,
    SavedRun,
    Workflow,
    db_msgs_to_entries,
)
from bots.models.convo_msg import ConvoBlockedStatus
from bots.models.message_thread import MessageThread
from daras_ai_v2 import settings
from daras_ai_v2.asr import run_google_translate, should_translate_lang
from daras_ai_v2.base import BasePage, RecipeRunState, StateKeys
from daras_ai_v2.csv_lines import csv_decode_row, csv_encode_row
from daras_ai_v2.exceptions import UserError, raise_for_status
from daras_ai_v2.language_model import (
    CHATML_ROLE_ASSISTANT,
    CHATML_ROLE_USER,
    ConversationEntry,
    format_chat_entry,
)
from daras_ai_v2.ratelimits import RateLimitExceeded, ensure_bot_rate_limits
from daras_ai_v2.search_ref import SearchReference
from daras_ai_v2.vector_search import doc_url_to_file_metadata
from gooeysite.bg_db_conn import db_middleware
from number_cycling.models import (
    SharedPhoneNumber,
    SharedPhoneNumberBotUser,
)
from number_cycling.utils import parse_extension_number
from recipes.VideoBots import ReplyButton
from routers.api import create_new_run, submit_api_call
from workspaces.models import Workspace

BOT_DISABLED_ERROR = "This integration has been disabled."
BOT_UNAVAILABLE_ERROR = "This bot is unavailable."
PAGE_NOT_CONNECTED_ERROR = (
    "💔 Looks like you haven't connected this page to a gooey.ai workflow. "
    "Please go to the Deploy Tab and connect this page."
)
RESET_KEYWORDS = {"reset", "new", "restart", "clear"}
RESET_MSG = "♻️ OK - Let's start a new chat. What would you like to know?"

DEFAULT_RESPONSE = (
    "🤔🤖 Well that was Unexpected! I seem to be lost. Could you please try again?."
)

INVALID_INPUT_FORMAT = (
    "⚠️ Sorry! I don't understand {} messsages. Please try with text or audio."
)


ERROR_MSG = """
⚠️ Sorry, I ran into an error while processing your request. Please try again, or send "Reset" to start over.

`{}`
""".strip()

FEEDBACK_THUMBS_DOWN_MSGS = [
    "🙏  Thank you. I'd love to know what was off about my answer.",
    "🙏 Thanks for the feedback — anything to be improved?",
    "✅ Noted — feel free to share what didn't work.",
    "🤔 Appreciate the feedback — have any suggestions?",
]
FEEDBACK_CONFIRMED_MSG = (
    "🙏 Thanks! Your feedback helps us make {bot_name} better. How else can I help you?"
)


class ButtonPressed(BaseModel):
    button_id: str = Field(
        description="The ID of the button that was pressed by the user"
    )
    context_msg_id: str = Field(
        description="The message ID of the context message on which the button was pressed"
    )
    button_title: str | None = Field(
        None, description="The title of the button that was pressed by the user"
    )


class BotIntegrationLookupFailed(UserError):
    pass


class BotInterface:
    platform: Platform
    bot_id: str
    user_id: str
    convo: Conversation
    bi: BotIntegration
    saved_run: SavedRun | None = None
    input_type: typing.Literal[
        "text", "audio", "video", "image", "document", "interactive", "location"
    ]
    user_msg_id: str | None = None
    reply_to_msg_id: str | None = None
    can_update_message: bool = False

    page_cls: typing.Type[BasePage] | None = None
    query_params: dict
    user_language: str | None = None
    workspace: Workspace
    current_user: AppUser
    show_feedback_buttons: bool = False
    streaming_enabled: bool = False
    input_glossary: str | None = None
    output_glossary: str | None = None

    recipe_run_state = RecipeRunState.starting
    run_status = "Starting..."

    request_overrides: dict | None = None
    allowed_request_fields: tuple[str, ...] | None = None

    def __init__(self):
        assert self.convo, "A conversation must be set"

        self.bi = self.convo.bot_integration
        if self.bi.published_run:
            self.saved_run = self.bi.published_run.saved_run
            self.page_cls = Workflow(self.bi.published_run.workflow).page_cls
            self.query_params = dict(
                example_id=self.bi.published_run.published_run_id,
            )
        elif self.bi.saved_run:
            self.saved_run = self.bi.saved_run
            self.page_cls = Workflow(self.saved_run.workflow).page_cls
            self.query_params = self.page_cls.clean_query_params(
                example_id=self.saved_run.example_id,
                run_id=self.saved_run.run_id,
                uid=self.saved_run.uid,
            )

        if self.saved_run:
            self.input_glossary = self.saved_run.state.get("input_glossary_document")
            self.output_glossary = self.saved_run.state.get("output_glossary_document")
            user_language = self.saved_run.state.get("user_language")
        else:
            user_language = None

        if should_translate_lang(self.bi.user_language):
            self.user_language = self.bi.user_language
        elif should_translate_lang(user_language):
            self.user_language = user_language

        self.workspace = self.bi.workspace
        self.current_user = self.bi.created_by

        self.show_feedback_buttons = self.bi.show_feedback_buttons
        self.streaming_enabled = self.bi.streaming_enabled

    def lookup_bot_integration(
        self, *, bot_lookup: dict, user_lookup: dict
    ) -> BotIntegration:
        try:
            shared_number = SharedPhoneNumber.objects.get(
                **bot_lookup,
                platform=self.platform,
            )
        except SharedPhoneNumber.DoesNotExist:
            try:
                return BotIntegration.objects.filter(
                    **bot_lookup,
                    shared_phone_number__isnull=True,
                ).latest()
            except BotIntegration.DoesNotExist as e:
                # ideally, send an email to the admin here
                raise UserError(
                    f"phone number {self.bot_id} is not configured for {self.platform.label}"
                ) from e

        if self.platform == Platform.WHATSAPP:
            user_lookup = link_whatsapp_sender_ids(
                shared_number.users.all(), user_lookup
            )

        raw_input_text = self.get_input_text() or ""
        input_text = raw_input_text.strip().lower()

        if input_text.startswith("/disconnect"):
            SharedPhoneNumberBotUser.objects.filter(
                shared_phone_number=shared_number,
                **user_lookup,
            ).delete()
            raise BotIntegrationLookupFailed("Extension disconnected. Bye!")

        extension_number = parse_extension_number(input_text)
        try:
            if not extension_number:
                bi_user = SharedPhoneNumberBotUser.objects.filter(
                    shared_phone_number=shared_number,
                    **user_lookup,
                ).latest()
            else:
                bi_user = None
        except SharedPhoneNumberBotUser.DoesNotExist as e:
            bi_user = None
            if not extension_number:
                raise BotIntegrationLookupFailed(
                    "Hi from Gooey.AI. Please enter a 5 digit extension number."
                ) from e

        if (not bi_user) or (input_text.startswith("/ext") and extension_number):
            try:
                bi = BotIntegration.objects.filter(
                    platform=self.platform,
                    shared_phone_number=shared_number,
                    extension_number=extension_number,
                ).latest()
            except BotIntegration.DoesNotExist as e:
                raise BotIntegrationLookupFailed(
                    "Sorry, I couldn't find that extension on Gooey.AI. Please try with the correct extension number."
                ) from e

            bi_user = SharedPhoneNumberBotUser.objects.update_or_create(
                shared_phone_number=shared_number,
                **user_lookup,
                defaults=dict(bot_integration=bi),
            )[0]
            # send any text after the ext number to the bot, else a default greeting
            trailing_text = raw_input_text.split(str(extension_number), 1)[-1].strip()
            self.get_input_text = lambda: trailing_text or "Hello"

        return bi_user.bot_integration

    def send_msg(
        self,
        *,
        text: str | None = None,
        audio: list[str] | None = None,
        video: list[str] | None = None,
        send_feedback_buttons: bool = False,
        documents: list[str] | None = None,
        update_msg_id: str | None = None,
        should_translate: bool = False,
    ) -> str | None:
        """
        Send a message response to the user using the bot's platform API

        :param text: The text to send
        :param audio: The audio URL to send
        :param video: The video URL to send
        :param send_feedback_buttons: Whether to send feedback buttons with the message
        :param documents: The document URLs to send
        :param update_msg_id: The message ID of the message to update in-place
        :param should_translate: The messages from the saved run itself should automatically be translated,
            so we don't need to translate them again. This flag is for when we need to translate hardcoded text
        :return: The message ID of the sent message
        """
        if should_translate:
            text = self.translate_response(text)

        buttons, text, thinking, disable_feedback = parse_bot_html(text)
        if disable_feedback:
            send_feedback_buttons = False

        if self.platform == Platform.WHATSAPP:
            from daras_ai_v2 import facebook_bots

            feedback_buttons = _feedback_menu_buttons(
                send_feedback_buttons=send_feedback_buttons,
                language=self.user_language,
                glossary_url=self.output_glossary,
            )
            menu_row_count = sum(bool(btn.get("menu")) for btn in buttons)
            if menu_row_count + len(feedback_buttons) <= facebook_bots.WA_LIST_MAX_ROWS:
                buttons += feedback_buttons
            elif feedback_buttons:
                update_msg_id = self._send_msg(
                    text=text,
                    audio=audio,
                    video=video,
                    buttons=buttons,
                    documents=documents,
                    update_msg_id=update_msg_id,
                )
                return self._send_msg(
                    buttons=feedback_buttons,
                    update_msg_id=update_msg_id,
                )
        elif buttons and send_feedback_buttons and self.platform != Platform.SLACK:
            update_msg_id = self._send_msg(
                text=text,
                audio=audio,
                video=video,
                buttons=buttons,
                documents=documents,
                update_msg_id=update_msg_id,
            )
            # send feedback buttons as a separate message
            return self._send_msg(
                buttons=_feedback_buttons(),
                update_msg_id=update_msg_id,
            )
        elif send_feedback_buttons:
            buttons += _feedback_buttons()

        return self._send_msg(
            text=text,
            audio=audio,
            video=video,
            buttons=buttons,
            documents=documents,
            update_msg_id=update_msg_id,
        )

    def _send_msg(
        self,
        *,
        text: str | None = None,
        audio: list[str] | None = None,
        video: list[str] | None = None,
        buttons: list[ReplyButton] | None = None,
        documents: list[str] | None = None,
        update_msg_id: str | None = None,
    ) -> str | None:
        raise NotImplementedError

    def mark_read(self):
        raise NotImplementedError

    def get_input_text(self) -> str | None:
        raise NotImplementedError

    def get_input_audio(self) -> str | None:
        raise NotImplementedError

    def get_input_images(self) -> list[str] | None:
        raise NotImplementedError

    def get_input_documents(self) -> list[str] | None:
        raise NotImplementedError

    def get_interactive_msg_info(self) -> ButtonPressed:
        raise NotImplementedError("This bot does not support interactive messages.")

    def get_location_info(self) -> dict:
        raise NotImplementedError("This bot does not support location messages.")

    def on_run_created(self, sr: "SavedRun"):
        pass

    def send_run_status(
        self,
        update_msg_id: str | None = None,
        references: list[SearchReference] | None = None,
        prompt_delta: dict[int, ConversationEntry] | None = None,
    ) -> str | None:
        pass

    def nice_filename(self, mime_type: str) -> str:
        ext = mimetypes.guess_extension(mime_type) or ""
        return f"{self.platform.name}_{self.input_type}_from_{self.user_id}_to_{self.bot_id}{ext}"

    def translate_response(self, text: str | None) -> str:
        if text and self.user_language:
            return run_google_translate(
                [text], self.user_language, glossary_url=self.output_glossary
            )[0]
        else:
            return text or ""


def link_whatsapp_sender_ids(scope: QuerySet, user_lookup: dict) -> dict:
    """Link a phone and BSUID supplied together and return the sender lookup fields."""
    phone = user_lookup.get("wa_phone_number")
    bsuid = user_lookup.get("wa_bsuid")
    if not phone or not bsuid:
        return user_lookup

    # Never merge separate histories or reassign a phone linked to another BSUID.
    with transaction.atomic():
        try:
            row = scope.select_for_update().get(
                Q(wa_bsuid=bsuid) | Q(wa_phone_number=phone)
            )
        except scope.model.DoesNotExist:
            return user_lookup
        except scope.model.MultipleObjectsReturned:
            pass
        else:
            if not row.wa_bsuid:
                row.wa_bsuid = bsuid
                row.save(update_fields=["wa_bsuid"])
            elif not row.wa_phone_number:
                row.wa_phone_number = phone
                row.save(update_fields=["wa_phone_number"])

    return {"wa_bsuid": bsuid}


def parse_bot_html(text: str | None) -> tuple[list[ReplyButton], str, str, bool]:
    from pyquery import PyQuery as pq

    if not text:
        return [], text, "", False

    doc = pq(f"<root>{text}</root>")

    buttons = []
    disable_feedback = False
    # <button> and <select><option> both become buttons / options menu rows
    for idx, elem in enumerate(doc("button, select > option") or []):
        attrs = dict(elem.attrib)
        title = (elem.text or "").strip()
        prompt = title
        section = ""
        if elem.tag == "option":
            select = elem.getparent()
            # options inherit gui-* attrs from their <select>
            attrs = {**select.attrib, **attrs}
            # like an html form, the label is shown but the value is what gets sent
            prompt = (attrs.get("value") or "").strip() or title
            # a wrapping <label> becomes the section title of the options menu
            label = select.getparent()
            if label is not None and label.tag == "label":
                section = (label.text or "").strip()
        if "disable_feedback" in (attrs.get("gui-action") or ""):
            disable_feedback = True
        reply = ReplyButton(
            # parsed by _handle_interactive_msg
            id=csv_encode_row(
                idx + 1,
                attrs.get("gui-target") or "input_prompt",
                attrs.get("gui-action"),
                # prompt must be the last item because it might get truncated
                prompt,
            ),
            title=title,
        )
        if description := (attrs.get("gui-description") or "").strip():
            reply["description"] = description
        if section:
            reply["section"] = section
        if elem.tag == "option":
            reply["menu"] = True
        buttons.append(reply)

    text = "".join(
        s for elem in doc.contents() if isinstance(elem, str) and (s := elem)
    )

    thinking = "\n\n".join(elem.text for elem in (doc("think") or []) if elem.text)

    return buttons, text, thinking, disable_feedback


def _echo(bot, input_text):
    response_text = f"You said ```{input_text}```\nhttps://www.youtube.com/"
    if bot.get_input_audio():
        response_audio = [bot.get_input_audio()]
    else:
        response_audio = None
    if bot.get_input_video():
        response_video = [bot.get_input_video()]
    else:
        response_video = None
    msgs_to_save = []
    return msgs_to_save, response_audio, response_text, response_video


def msg_handler(bot: BotInterface):
    if bot.convo.blocked_status == ConvoBlockedStatus.BLOCKED:
        return
    # a disabled account's deployed bots must not keep spending its credits
    if bot.bi.is_owner_disabled():
        return
    try:
        ensure_bot_rate_limits(bot.convo)
        msg_handler_raw(bot)
    except RateLimitExceeded as e:
        bot.send_msg(text=e.detail["error"])
    except Exception as e:
        # send error msg as response
        bot.send_msg(text=ERROR_MSG.format(e))
        raise


@db_middleware
def msg_handler_raw(bot: BotInterface):
    received_time: datetime = timezone.now()
    if bot.bi.is_disabled:
        # a reply and not an HTTP error, because browsers hide the error body
        # from the web widget
        bot.send_msg(text=BOT_DISABLED_ERROR)
        return
    if bot.bi.is_linked_to_deleted_run():
        bot.send_msg(text=BOT_UNAVAILABLE_ERROR)
        return
    if not bot.page_cls:
        bot.send_msg(text=PAGE_NOT_CONNECTED_ERROR)
        return
    if bot.input_type != "interactive":
        # mark message as read
        bot.mark_read()
    # get the user's input
    # print("input type:", bot.input_type)
    input_text = (bot.get_input_text() or "").strip()
    input_audio = None
    input_images = None
    input_documents = None
    match bot.input_type:
        # handled button press
        case "interactive":
            input_text = _handle_interactive_msg(bot)
            if input_text is None:
                return
        case "image":
            input_images = bot.get_input_images()
            if not input_images:
                raise HTTPException(
                    status_code=400, detail="No image found in request."
                )
        case "document":
            input_documents = bot.get_input_documents()
            if not input_documents:
                raise HTTPException(
                    status_code=400, detail="No documents found in request."
                )
        case "audio" | "video":
            input_audio = bot.get_input_audio()
            if not input_audio:
                bot.send_msg(text=DEFAULT_RESPONSE)
                return
        case "location":
            input_location = bot.get_location_info()
            if not input_location:
                bot.send_msg(text=DEFAULT_RESPONSE)
                return
            input_text = handle_location_msg(input_location)
        case "text":
            if not input_text:
                bot.send_msg(text=DEFAULT_RESPONSE)
                return
        case _:
            bot.send_msg(text=INVALID_INPUT_FORMAT.format(bot.input_type))
            return
    # handle reset keyword
    if input_text.lower().strip("/ ") in RESET_KEYWORDS:
        reset_convo(bot)
    else:
        _process_and_send_msg(
            bot=bot,
            input_images=input_images,
            input_documents=input_documents,
            input_text=input_text,
            input_audio=input_audio,
            received_time=received_time,
        )


def _process_and_send_msg(
    *,
    bot: BotInterface,
    input_images: list[str] | None,
    input_audio: str | None,
    input_documents: list[str] | None,
    input_text: str,
    received_time: datetime,
):
    # get latest messages for context
    saved_msgs = bot.convo.last_n_msgs()

    system_vars, system_vars_schema = build_system_vars(
        bot.convo,
        bot.user_msg_id,
        saved_msgs and saved_msgs[-1] or None,
    )
    state = bot.saved_run.state
    variables = (state.get("variables") or {}) | system_vars
    variables_schema = (state.get("variables_schema") or {}) | system_vars_schema
    body = dict(
        input_prompt=input_text,
        input_audio=input_audio,
        input_images=input_images,
        input_documents=input_documents,
        messages=db_msgs_to_entries(saved_msgs),
        variables=variables,
        variables_schema=variables_schema,
    )
    if bot.user_language:
        body["user_language"] = bot.user_language
    if bot.request_overrides:
        overrides = bot.request_overrides
        if bot.allowed_request_fields is not None:
            overrides = {
                field: value
                for field, value in overrides.items()
                if field in bot.allowed_request_fields
            }
        body.update(overrides)
        body["variables"] = variables | overrides.get("variables", {})
    message_thread = MessageThread.objects.get_or_create(
        bot_conversation=bot.convo,
        defaults=dict(title=input_text),
    )[0]
    run = _submit_bot_run(
        bot=bot,
        request_body=body,
        message_thread=message_thread,
    )

    # Duplicate WhatsApp deliveries are ignored before starting another run.
    if run is None:
        return
    result, sr = run
    bot.on_run_created(sr)

    send_feedback_buttons = bot.show_feedback_buttons
    should_strip_thinking = bot.platform != Platform.WEB

    update_msg_id = None  # this is the message id to update during streaming
    sent_msg_id = None  # this is the message id to record in the db
    last_idx = 0  # this is the last index of the text sent to the user
    prev_final_prompt = []  # this is the last final_prompt sent to the user
    if bot.streaming_enabled:
        # subscribe to the realtime channel for updates
        channel = bot.page_cls.realtime_channel_name(sr.run_id, sr.uid)
        with gui.realtime_subscribe(channel) as realtime_gen:
            for state in realtime_gen:
                if bot.platform == Platform.WHATSAPP:
                    sr.refresh_from_db(fields=["is_cancelled"])
                    if sr.is_cancelled:
                        # stop streaming if a newer WhatsApp event replaced this run
                        _save_partial_reply(
                            bot=bot,
                            sr=sr,
                            bot_msg_id=sent_msg_id or update_msg_id,
                            received_time=received_time,
                        )
                        return
                bot.recipe_run_state = bot.page_cls.get_run_state(state)
                bot.run_status = state.get(StateKeys.run_status) or ""
                # check for errors
                if bot.recipe_run_state == RecipeRunState.failed:
                    err_msg = state.get(StateKeys.error_msg)
                    bot.send_msg(text=ERROR_MSG.format(err_msg))
                    return  # abort
                if bot.recipe_run_state != RecipeRunState.running:
                    break  # we're done running, stop streaming

                final_prompt = state.get("final_prompt") or []
                # send prompt chunks that are new (only tool calls for now, as content is sent via text field)
                prompt_delta = compute_prompt_delta(final_prompt, prev_final_prompt)
                if prompt_delta:
                    update_msg_id = bot.send_run_status(
                        update_msg_id=update_msg_id, prompt_delta=prompt_delta
                    )
                prev_final_prompt = final_prompt

                text = state.get("output_text") and state.get("output_text")[0]
                if should_strip_thinking:
                    text = strip_thinking(text)
                if not text:
                    # if no text, send the run status as text
                    update_msg_id = bot.send_run_status(
                        update_msg_id=update_msg_id, references=state.get("references")
                    )
                    continue  # no text, wait for the next update
                streaming_done = state.get("finish_reason")
                # send the response to the user
                if bot.can_update_message:
                    update_msg_id = bot.send_msg(
                        text=text.strip() + "...",
                        update_msg_id=update_msg_id,
                        send_feedback_buttons=streaming_done and send_feedback_buttons,
                    )
                    last_idx = len(text)
                else:
                    next_chunk = text[last_idx:]
                    last_idx = len(text)
                    if not next_chunk:
                        continue  # no chunk, wait for the next update
                    update_msg_id = bot.send_msg(
                        text=next_chunk,
                        send_feedback_buttons=streaming_done and send_feedback_buttons,
                    )
                if streaming_done and not bot.can_update_message:
                    # if we send the buttons, this is the ID we need to record in the db for lookups later when the button is pressed
                    sent_msg_id = update_msg_id
                    # don't show buttons again
                    send_feedback_buttons = False
                if streaming_done:
                    break  # we're done streaming, stop the loop

    # wait for the celery task to finish
    sr.wait_for_celery_result(result)
    if bot.platform == Platform.WHATSAPP:
        sr.refresh_from_db(fields=["is_cancelled"])
        if sr.is_cancelled:
            _save_partial_reply(
                bot=bot,
                sr=sr,
                bot_msg_id=sent_msg_id or update_msg_id,
                received_time=received_time,
            )
            return
    # get the final state from db
    state = sr.to_dict()
    bot.recipe_run_state = bot.page_cls.get_run_state(state)
    bot.run_status = state.get(StateKeys.run_status) or ""
    # check for errors
    err_msg = state.get(StateKeys.error_msg)
    if err_msg:
        bot.send_msg(text=ERROR_MSG.format(err_msg))
        return

    text = state.get("output_text") and state.get("output_text")[0]
    if should_strip_thinking:
        text = strip_thinking(text)
    audio = state.get("output_audio")
    video = state.get("output_video")
    documents = state.get("output_documents")
    # check for empty response
    if not (text or audio or video or documents or send_feedback_buttons):
        bot.send_msg(text=DEFAULT_RESPONSE)
        return
    # if in-place updates are enabled, update the message, otherwise send the remaining text
    if text and not bot.can_update_message:
        text = text[last_idx:]
    # send the response to the user if there is any remaining
    if text or audio or video or documents or send_feedback_buttons:
        update_msg_id = bot.send_msg(
            text=text or None,
            audio=audio or None,
            video=video or None,
            documents=documents or None,
            send_feedback_buttons=send_feedback_buttons,
            update_msg_id=update_msg_id,
        )

    # save msgs to db. the attachments come off the run row, not the locals: on
    # WhatsApp the row holds the inputs merged from the events this run replaced,
    # and those events saved nothing of their own (see _save_partial_reply)
    save_msg_pair_to_db(
        convo=bot.convo,
        input_images=state.get("input_images"),
        input_documents=state.get("input_documents"),
        saved_run=sr,
        received_time=received_time,
        user_msg_id=bot.user_msg_id,
        bot_msg_id=sent_msg_id or update_msg_id,
        # user input
        user_msg_display_content=state.get("input_prompt") or "",
        # processed user input for bot
        user_msg_content=state.get("raw_input_text") or "",
        # raw bot output
        bot_msg_content=state.get("raw_output_text") and state["raw_output_text"][0],
        # bot output for human
        bot_msg_display_content=state.get("output_text") and state["output_text"][0],
    )


def strip_thinking(text: str | None) -> str:
    """
    Remove `<think>...</think>` blocks from the text, leaving everything else -
    including `<button>` and any other markup - byte-for-byte in its original order.
    """
    if not text:
        return ""
    return THINKING_TAG_RE.sub("", text).strip()


# an unterminated block is matched till the end of the text, so that thinking
# isn't leaked to the user while the response is still streaming in
THINKING_TAG_RE = re.compile(
    r"<think\b[^>]*>.*?(?:</think\s*>|\Z)", flags=re.IGNORECASE | re.DOTALL
)


def has_open_thinking(text: str) -> bool:
    """Whether the last `<think>` block in the text is yet to be closed."""
    text = text.lower()
    return text.rfind("<think>") > text.rfind("</think>")


def _save_partial_reply(
    *,
    bot: BotInterface,
    sr: SavedRun,
    bot_msg_id: str | None,
    received_time: datetime,
):
    sr.refresh_from_db()
    state = sr.to_dict()
    if not (state.get("raw_output_text") or state.get("output_text")):
        return
    save_msg_pair_to_db(
        convo=bot.convo,
        input_images=state.get("input_images"),
        input_documents=state.get("input_documents"),
        saved_run=sr,
        received_time=received_time,
        user_msg_id=bot.user_msg_id,
        bot_msg_id=bot_msg_id,
        user_msg_display_content=state.get("input_prompt") or "",
        user_msg_content=state.get("raw_input_text") or "",
        bot_msg_content=(state.get("raw_output_text") or [""])[0],
        bot_msg_display_content=(state.get("output_text") or [""])[0],
        skip_analysis=True,
    )


def _submit_bot_run(
    *, bot: BotInterface, request_body: dict, message_thread: MessageThread
):
    kwargs = dict(
        page_cls=bot.page_cls,
        query_params=bot.query_params,
        workspace=bot.workspace,
        current_user=bot.current_user,
        request_body=request_body,
        surface=SavedRun.Surface.deployment,
        message_thread=message_thread,
    )
    if bot.platform != Platform.WHATSAPP:
        result, sr = submit_api_call(**kwargs)
        _save_run_message_id(bot, sr)
        return result, sr

    with transaction.atomic():
        message_thread = MessageThread.objects.select_for_update().get(
            pk=message_thread.pk
        )
        # Ignore duplicate webhook deliveries that already started a run.
        if (
            bot.user_msg_id
            and SavedRun.objects.filter(
                platform=bot.platform,
                user_message_id=bot.user_msg_id,
            ).exists()
        ):
            return None
        kwargs["message_thread"] = message_thread
        kwargs["request_body"] = _cancel_active_run_and_merge_inputs(
            bot, message_thread, request_body
        )
        # create the run while still holding the lock, so message_thread.last_run
        # already points at it when the next event takes the lock
        page, sr = create_new_run(**kwargs)
        if sr.message_thread_id != message_thread.pk:
            capture_exception(
                RuntimeError(
                    f"whatsapp run {sr.pk} did not join locked message thread "
                    f"{message_thread.pk}; event batching is inert for this convo"
                )
            )
        _save_run_message_id(bot, sr)
    result = page.call_runner_task(sr)
    return result, sr


def _save_run_message_id(bot: BotInterface, sr: SavedRun):
    try:
        with transaction.atomic():
            sr.platform = bot.platform
            sr.user_message_id = bot.user_msg_id
            sr.save(update_fields=["platform", "user_message_id"])
    except IntegrityError as e:
        # Likely duplicate (platform, user_message_id). Log and proceed.
        traceback.print_exc()
        capture_exception(e)


def _cancel_active_run_and_merge_inputs(
    bot: BotInterface,
    message_thread: MessageThread,
    request_body: dict,
) -> dict:
    last_run = message_thread.last_run
    # Only merge when there is an active, uncancelled run to replace.
    if (
        not last_run
        or last_run.is_cancelled
        or bot.page_cls.get_run_state(last_run.to_dict())
        not in (RecipeRunState.starting, RecipeRunState.running)
    ):
        return request_body

    last_run.is_cancelled = True
    last_run.save(update_fields=["is_cancelled", "updated_at"])
    last_run.refresh_from_db()
    # if the user already saw part of the old reply, quote the message that interrupted it
    if bot.streaming_enabled and any(last_run.state.get("output_text") or []):
        bot.reply_to_msg_id = bot.user_msg_id
    return _merge_run_inputs(last_run.state, request_body)


def _merge_run_inputs(previous: dict, current: dict) -> dict:
    merged = previous | current

    previous_reply = (
        previous.get("raw_output_text") or previous.get("output_text") or [""]
    )[0]

    if previous_reply:
        merged["messages"] = (current.get("messages") or []) + [
            format_chat_entry(
                role=CHATML_ROLE_USER,
                content_text=previous.get("raw_input_text")
                or previous.get("input_prompt")
                or "",
                input_images=previous.get("input_images"),
                input_documents=previous.get("input_documents"),
            ),
            format_chat_entry(role=CHATML_ROLE_ASSISTANT, content_text=previous_reply),
        ]
        return merged

    merged["input_prompt"] = "\n".join(
        filter(None, [previous.get("input_prompt"), current.get("input_prompt")])
    )
    for field in ("input_images", "input_documents"):
        merged[field] = (previous.get(field) or []) + (current.get(field) or []) or None
    merged["input_audio"] = current.get("input_audio") or previous.get("input_audio")
    return merged


def compute_prompt_delta(
    final_prompt: list[ConversationEntry], prev_final_prompt: list[ConversationEntry]
) -> dict[int, ConversationEntry]:
    return {
        idx: entry
        for idx, entry in enumerate(final_prompt)
        if (
            (idx >= len(prev_final_prompt) or prev_final_prompt[idx] != entry)
            and isinstance(entry, dict)
            and (entry.get("tool_calls") or entry.get("role") == "tool")
        )
    }


def build_system_vars(
    convo: Conversation, user_msg_id: str, last_msg: Message | None
) -> tuple[dict, dict]:
    from routers.bots_api import MSG_ID_PREFIX

    bi = convo.bot_integration
    if bi.platform == Platform.WEB:
        user_msg_id = user_msg_id.removeprefix(MSG_ID_PREFIX)
    variables = dict(
        platform=Platform(bi.platform).name,
        integration_id=bi.api_integration_id(),
        integration_name=bi.name,
        conversation_id=convo.api_integration_id(),
        user_message_id=user_msg_id,
    )

    if bi.ask_detailed_feedback and last_msg and last_msg.platform_msg_id:
        variables["collect_feedback"] = dict(
            last_bot_message_id=last_msg.platform_msg_id
        )

    match bi.platform:
        case Platform.FACEBOOK:
            variables["user_fb_page_name"] = convo.fb_page_name
            variables["bot_fb_page_name"] = bi.fb_page_name
        case Platform.INSTAGRAM:
            variables["user_ig_username"] = convo.ig_username
            variables["bot_ig_username "] = bi.ig_username
        case Platform.WHATSAPP:
            variables["user_wa_bsuid"] = convo.wa_bsuid
            variables["user_wa_phone_number"] = (
                convo.wa_phone_number and convo.wa_phone_number.as_international
            )
            variables["bot_wa_phone_number"] = (
                bi.wa_phone_number and bi.wa_phone_number.as_international
            )
        case Platform.SLACK:
            variables["slack_user_name"] = convo.slack_user_name
            variables["slack_user_id"] = convo.slack_user_id
            variables["slack_channel_name"] = convo.slack_channel_name
            variables["slack_channel_id"] = convo.slack_channel_id
            variables["slack_team_name"] = bi.slack_team_name
            variables["slack_team_id"] = bi.slack_team_id
        case Platform.WEB:
            variables["web_user_id"] = convo.web_user_id
        case Platform.TWILIO:
            variables["user_twilio_phone_number"] = (
                convo.twilio_phone_number and convo.twilio_phone_number.as_international
            )
            variables["bot_twilio_phone_number"] = (
                bi.twilio_phone_number and bi.twilio_phone_number.as_international
            )
        case Platform.TELEGRAM:
            variables["telegram_user_id"] = convo.telegram_user_id
            variables["telegram_user_name"] = convo.telegram_user_name
            variables["telegram_bot_user_name"] = bi.telegram_bot_user_name

    variables_schema = {var: {"role": "system"} for var in variables}
    return variables, variables_schema


def save_msg_pair_to_db(
    *,
    convo: Conversation,
    user_msg_id: str | None = None,
    bot_msg_id: str | None = None,
    input_images: list[str] | None = None,
    input_documents: list[str] | None = None,
    user_msg_content: str = "",
    user_msg_display_content: str = "",
    bot_msg_content: str = "",
    bot_msg_display_content: str = "",
    saved_run: SavedRun | None = None,
    received_time: datetime | None = None,
    skip_analysis: bool = False,
):
    if received_time:
        response_time = timezone.now() - received_time
    else:
        response_time = None
    # create messages for future context
    user_msg = Message(
        platform_msg_id=user_msg_id,
        conversation=convo,
        role=CHATML_ROLE_USER,
        content=user_msg_content,
        display_content=user_msg_display_content,
        response_time=response_time,
    )
    attachments = []
    for f_url in (input_images or []) + (input_documents or []):
        metadata = doc_url_to_file_metadata(f_url)
        attachments.append(
            MessageAttachment(message=user_msg, url=f_url, metadata=metadata)
        )
    assistant_msg = Message(
        platform_msg_id=bot_msg_id,
        conversation=convo,
        role=CHATML_ROLE_ASSISTANT,
        content=bot_msg_content,
        display_content=bot_msg_display_content,
        saved_run=saved_run,
        response_time=response_time,
    )
    assistant_msg._analysis_started = skip_analysis
    # save the messages & attachments
    # note that its important to save the user_msg and assistant_msg together because we use get_next_by_created_at in our code
    with transaction.atomic():
        user_msg.save()
        for attachment in attachments:
            attachment.metadata.save()
            attachment.save()
        assistant_msg.save()


def reset_convo(bot: BotInterface):
    bot.convo.reset_at = timezone.now()
    bot.convo.save(update_fields=["reset_at"])
    bot.send_msg(text=RESET_MSG, should_translate=True)


def _handle_interactive_msg(bot: BotInterface) -> str | None:
    """
    Returns the input text for the pressed button, or None if the button press has been fully handled
    """
    button = bot.get_interactive_msg_info()
    match button.button_id:
        case ButtonIds.feedback_thumbs_up | ButtonIds.feedback_thumbs_down:
            _handle_feedback_button_press(bot, button)
            return None
        case _:
            return _handle_generic_button_press(bot, button)


class ButtonIds:
    feedback_thumbs_up = "FEEDBACK_THUMBS_UP"
    feedback_thumbs_down = "FEEDBACK_THUMBS_DOWN"


def _feedback_menu_buttons(
    *,
    send_feedback_buttons: bool,
    language: str | None = None,
    glossary_url: str | None = None,
) -> list[ReplyButton]:
    """
    Feedback options for platforms with an options menu.
    """
    ret = []
    if send_feedback_buttons:
        ret += [
            {
                "id": ButtonIds.feedback_thumbs_up,
                "title": "👍🏾 Thumbs Up",
                "description": "This answer was helpful",
                "section": "Feedback",
                "menu": True,
            },
            {
                "id": ButtonIds.feedback_thumbs_down,
                "title": "👎🏽 Thumbs Down",
                "description": "This answer was not helpful",
                "section": "Feedback",
                "menu": True,
            },
        ]
    if language:
        for btn in ret:
            btn["title"], btn["description"], btn["section"] = run_google_translate(
                [btn["title"], btn["description"], btn["section"]],
                language,
                glossary_url=glossary_url,
            )
    return ret


def _feedback_buttons() -> list[ReplyButton]:
    """
    Buttons to show for collecting feedback after the bot has sent a response
    """
    return [
        {"id": ButtonIds.feedback_thumbs_up, "title": "👍🏾"},
        {"id": ButtonIds.feedback_thumbs_down, "title": "👎🏽"},
    ]


def _handle_feedback_button_press(bot: BotInterface, button: ButtonPressed):
    if button.button_id == ButtonIds.feedback_thumbs_up:
        rating = Feedback.Rating.POSITIVE
    else:
        rating = Feedback.Rating.NEGATIVE

    # save the feedback
    context_msg = Message.objects.get(
        platform_msg_id=button.context_msg_id, conversation=bot.convo
    )
    Feedback.objects.create(message=context_msg, rating=rating)

    # For thumbs down, check if detailed feedback is enabled and accordingly trigger tool call
    if (
        bot.bi.ask_detailed_feedback
        and button.button_id == ButtonIds.feedback_thumbs_down
    ):
        response_text = random.choice(FEEDBACK_THUMBS_DOWN_MSGS)
    else:
        response_text = FEEDBACK_CONFIRMED_MSG

    # send a confirmation msg
    bot.send_msg(
        text=response_text.format(bot_name=str(bot.bi.name)), should_translate=True
    )


def _handle_generic_button_press(bot: BotInterface, button: ButtonPressed) -> str:
    import glom

    # encoded by parse_html
    target, title = None, None
    parts = csv_decode_row(button.button_id)
    if len(parts) >= 3:
        target = parts[1]
        title = parts[-1]
    title = title or button.button_title or ""
    if not target or target == "input_prompt":
        return title
    bot.request_overrides = bot.request_overrides or {}
    glom.assign(bot.request_overrides, target, title)
    return ""


def handle_location_msg(input_location: dict[str, float]) -> str:
    r = requests.post(
        url="https://maps.googleapis.com/maps/api/geocode/json",
        params={
            "latlng": f"{input_location['latitude']},{input_location['longitude']}",
            "key": settings.GOOGLE_GEOCODING_API_KEY,
        },
    )
    raise_for_status(r)
    data = r.json()

    input_text = f"My present location is: {input_location}\n"
    try:
        formatted_address = [result["formatted_address"] for result in data["results"]]
    except (KeyError, IndexError, TypeError):
        input_text += "Geocoding Response could not be retrieved"
    else:
        input_text += f"Geocoding Response: {formatted_address}"

    return input_text
