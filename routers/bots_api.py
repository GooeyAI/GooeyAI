import queue
import threading
import typing
import uuid
from threading import Thread
from typing import Any

from django.db import models
import hashids
from fastapi import HTTPException
from furl import furl
from pydantic import BaseModel, Field
from starlette.responses import StreamingResponse, Response

from auth.token_authentication import DISABLED_ACCOUNT_ERROR_MESSAGE
from bots.models import Platform, Conversation, BotIntegration, Message, SavedRun
from celeryapp.tasks import err_msg_for_exc
from daras_ai_v2 import settings
from daras_ai_v2.base import RecipeRunState, StateKeys
from daras_ai_v2.bots import (
    BotInterface,
    msg_handler,
    ButtonPressed,
    parse_bot_html,
    save_msg_pair_to_db,
)
from daras_ai_v2.language_model import ConversationEntry
from daras_ai_v2.language_model import get_entry_images, get_entry_text
from daras_ai_v2.redis_cache import get_redis_cache
from daras_ai_v2.search_ref import SearchReference
from recipes.VideoBots import VideoBotsPage, ReplyButton
from routers.api import (
    AsyncApiResponseModelV3,
    AsyncStatusResponseModelV3,
    build_async_api_response,
)
from routers.custom_api_router import CustomAPIRouter

app = CustomAPIRouter()

api_hashids = hashids.Hashids(salt=settings.HASHIDS_API_SALT)
MSG_ID_PREFIX = "web-"
DISABLED_WEB_INTEGRATION_ERROR_MESSAGE = "This integration has been disabled."
ALLOWED_REQUEST_FIELDS = (
    "input_prompt",
    "input_audio",
    "input_images",
    "input_documents",
    "messages",
    "variables",
)

M = typing.TypeVar("M", bound=models.Model)


def get_api_hashid_or_404(model: typing.Type[M], hashid: str) -> M:
    try:
        return model.objects.get(id=api_hashids.decode(hashid)[0])
    except (IndexError, model.DoesNotExist) as e:
        raise HTTPException(status_code=404) from e


class CreateStreamRequestBase(BaseModel):
    integration_id: str = Field(
        description="Your Integration ID as shown in the Agent Deploy tab"
    )

    conversation_id: str | None = Field(
        None,
        description="The gooey conversation ID.\n\n"
        "If not provided, a new conversation will be started and a new ID will be returned in the response. "
        "Use this to maintain the state of the conversation between requests.\n\n"
        "Note that you may not provide a custom ID here, and must only use the `conversation_id` returned in a previous response.",
    )
    user_id: str | None = Field(
        None,
        description="Your app's custom user ID.\n\n"
        "If not provided, a random user will be created and a new ID will be returned in the response. "
        "If a `conversation_id` is provided, this field is automatically set to the user's id associated with that conversation.",
    )

    user_message_id: str | None = Field(
        None,
        description="Your app's custom message ID for the user message.\n\n"
        "If not provided, a random ID will be generated and returned in the response. "
        "This is useful for tracking messages in the conversation.",
    )

    button_pressed: ButtonPressed | None = Field(
        None,
        description="The button that was pressed by the user.",
    )

    input_location: dict | None = Field(
        None,
        description="Location information including latitude, longitude.",
    )


class CreateStreamRequest(VideoBotsPage.RequestModel, CreateStreamRequestBase):
    input_text: str | None = Field(
        None, deprecated=True, description="Use `input_prompt` instead"
    )

    def __init__(self, **data: Any) -> None:
        super().__init__(**data)

        # for backward compatibility
        if self.input_text and not self.input_prompt:
            self.input_prompt = self.input_text


class CreateStreamResponse(BaseModel):
    stream_url: str = Field(
        description="The URL to stream the conversation. Use Server-Sent Events (SSE) to stream the response."
    )


@app.post(
    "/v3/integrations/stream",
    response_model=CreateStreamResponse,
    responses={402: {}},
    operation_id=VideoBotsPage.canonical_slug() + "__stream_create",
    tags=["Agent Integrations"],
    name="Agent Integrations Create Stream",
)
def stream_create(request: CreateStreamRequest, response: Response):
    request_id = str(uuid.uuid4())
    get_redis_cache().set(
        f"gooey/stream-init/v1/{request_id}",
        request.model_dump_json(exclude_unset=True),
        ex=600,
    )
    stream_url = str(
        furl(settings.API_BASE_URL)
        / app.url_path_for(stream_response.__name__, request_id=request_id)
    )
    response.headers["Location"] = stream_url
    response.headers["Access-Control-Expose-Headers"] = "Location"
    return CreateStreamResponse(stream_url=stream_url)


class ConversationStart(BaseModel):
    type: str = Field(
        "conversation_start",
        description="The conversation was started. Save the IDs for future requests.",
    )

    conversation_id: str = Field(
        description="The conversation ID you provided in the request, or a random ID if not provided"
    )
    user_id: str = Field(description="The user ID associated with this conversation")

    user_message_id: str = Field(
        description="The user message ID you provided in the request, or a random ID if not provided."
    )
    bot_message_id: str = Field(
        description="The bot message ID. Use this ID as the `context_msg_id` when sending a `button_pressed`."
    )

    created_at: str = Field(
        description="Time when the conversation was created as ISO format"
    )


class RunStart(AsyncApiResponseModelV3):
    type: str = Field(
        "run_start",
        description="The run was started. Save the IDs for future requests."
        "Use the `status_url` to check the status of the run and fetch the complete output.",
    )


class MessagePart(BaseModel):
    type: str = Field(
        "message_part",
        description="The partial outputs from the bot will be streamed in parts. Use this to update the user interface iteratively.",
    )
    status: RecipeRunState = Field(description="Status of the run")
    detail: str = Field(
        description="Details about the status of the run as a human readable string"
    )

    references: list[SearchReference] | None = None

    text: str | None = None
    audio: str | None = None
    video: str | None = None
    buttons: list[ReplyButton] | None = None
    documents: list[str] | None = None

    prompt_delta: dict[int, dict] | None = None


class FinalResponse(AsyncStatusResponseModelV3[VideoBotsPage.ResponseModel]):
    type: str = Field(
        "final_response",
        description="The run has completed. Use the `status_url` to check the status of the run and fetch the complete output.",
    )


class StreamError(BaseModel):
    type: str = Field(
        "error",
        description="An error occurred. The stream has ended.",
    )
    detail: str = Field(description="Details about the error")


StreamEvent = ConversationStart | RunStart | MessagePart | FinalResponse | StreamError


@app.get(
    "/v3/integrations/stream/{request_id}",
    response_model=StreamEvent,
    responses={402: {}},
    operation_id=VideoBotsPage.canonical_slug() + "__stream",
    tags=["Agent Integrations"],
    name="Agent Integrations Stream Response",
)
def stream_response(request_id: str):
    r = get_redis_cache().getdel(f"gooey/stream-init/v1/{request_id}")
    if not r:
        return Response(
            status_code=404,
            content="Stream not found. You may have already accessed this stream once.",
        )
    request = CreateStreamRequest.parse_raw(r)
    api = ApiInterface(request)
    thread = Thread(target=api.runner)
    thread.start()
    return StreamingResponse(
        iterqueue(api.queue, thread), media_type="text/event-stream"
    )


def iterqueue(api_queue: queue.Queue, thread: threading.Thread):
    try:
        while True:
            if not thread.is_alive():
                return
            try:
                event: StreamEvent | None = api_queue.get(timeout=30)
            except queue.Empty:
                continue
            if not event:
                return
            if isinstance(event, StreamError):
                yield b"event: error\n"
            yield (
                b"data: " + event.model_dump_json(exclude_none=True).encode() + b"\n\n"
            )
    finally:
        yield b"event: close\ndata:\n\n"


class ApiInterface(BotInterface):
    platform = Platform.WEB
    allowed_request_fields = ALLOWED_REQUEST_FIELDS

    run_id: str = None
    uid: str = None

    def __init__(self, request: CreateStreamRequest):
        self.request = request
        self.request_overrides = request.model_dump(exclude_unset=True)
        try:
            self.bot_id = api_hashids.decode(request.integration_id)[0]
            bi = BotIntegration.objects.select_related(
                "created_by", "workspace__created_by"
            ).get(id=self.bot_id, platform=Platform.WEB)
        except (IndexError, BotIntegration.DoesNotExist):
            # non-web integrations (whatsapp, twilio, slack...) get the same 404,
            # so this endpoint can't be used to run them or to tell them apart
            raise HTTPException(
                status_code=404,
                detail=f"Bot Integration with id={request.integration_id} not found",
            )
        if bi.is_owner_disabled():
            raise HTTPException(status_code=403, detail=DISABLED_ACCOUNT_ERROR_MESSAGE)
        if bi.web_disabled:
            raise HTTPException(
                status_code=403, detail=DISABLED_WEB_INTEGRATION_ERROR_MESSAGE
            )

        if request.conversation_id:
            try:
                self.convo = Conversation.objects.get(
                    id=api_hashids.decode(request.conversation_id)[0]
                )
            except (IndexError, Conversation.DoesNotExist):
                raise HTTPException(
                    status_code=404,
                    detail=f"Conversation with id={request.conversation_id} not found",
                )
            else:
                if self.convo.bot_integration_id != self.bot_id:
                    raise HTTPException(
                        status_code=400,
                        detail="Bot Integration mismatch. The provided integration ID does not match the integration ID associated with this conversation.",
                    )
                if request.user_id and request.user_id != self.convo.web_user_id:
                    raise HTTPException(
                        status_code=400,
                        detail="User ID mismatch. The provided user ID does not match the user ID associated with this conversation.",
                    )
        else:
            self.init_conversation(request)

        if (
            request.user_message_id
            and Message.objects.filter(
                platform_msg_id=MSG_ID_PREFIX + request.user_message_id,
                conversation=self.convo,
            ).exists()
        ):
            raise HTTPException(
                status_code=400,
                detail=f"Message with id={request.user_message_id} already exists",
            )

        self.user_id = request.user_id or self.convo.web_user_id
        self.user_msg_id = MSG_ID_PREFIX + (
            request.user_message_id or str(uuid.uuid4())
        )
        self.bot_message_id = MSG_ID_PREFIX + str(uuid.uuid4())

        self.queue = queue.Queue()

        self.queue.put(
            ConversationStart(
                conversation_id=api_hashids.encode(self.convo.id),
                user_id=self.convo.web_user_id,
                user_message_id=self.user_msg_id.removeprefix(MSG_ID_PREFIX),
                bot_message_id=self.bot_message_id.removeprefix(MSG_ID_PREFIX),
                created_at=self.convo.created_at.isoformat(),
            )
        )
        if request.input_images:
            self.input_type = "image"
        elif request.input_prompt:
            self.input_type = "text"
        elif request.input_audio:
            self.input_type = "audio"
        elif request.input_documents:
            self.input_type = "document"
        elif button := request.button_pressed:
            button.context_msg_id = MSG_ID_PREFIX + button.context_msg_id.removeprefix(
                MSG_ID_PREFIX
            )
            self.input_type = "interactive"
        elif request.input_location:
            self.input_type = "location"
        else:
            raise HTTPException(
                status_code=400, detail="No input provided. Please provide input."
            )

        super().__init__()

    def init_conversation(self, request: CreateStreamRequest):
        self.convo = Conversation.objects.create(
            bot_integration_id=self.bot_id,
            web_user_id=request.user_id or str(uuid.uuid4()),
        )
        if not request.messages:
            return
        for user_msg, bot_msg in zip(request.messages[::2], request.messages[1::2]):
            if not (
                isinstance(user_msg, dict)
                and user_msg.get("role") == "user"
                and isinstance(bot_msg, dict)
                and bot_msg.get("role") == "assistant"
            ):
                continue
            save_msg_pair_to_db(
                convo=self.convo,
                input_images=get_entry_images(user_msg),
                user_msg_content=get_entry_text(user_msg),
                user_msg_display_content=get_entry_text(user_msg),
                bot_msg_content=get_entry_text(bot_msg),
                bot_msg_display_content=get_entry_text(bot_msg),
            )

    def runner(self):
        try:
            msg_handler(self)
            # raise ValueError("Stream ended")
            if self.run_id and self.uid:
                sr = self.page_cls.get_sr_from_ids(run_id=self.run_id, uid=self.uid)
                state = sr.to_dict()
                output = VideoBotsPage.ResponseModel.model_validate(state)
                output.output_text = [
                    parse_bot_html(text)[1] for text in output.output_text or []
                ]
                self.queue.put(
                    FinalResponse(
                        run_id=self.run_id,
                        web_url=sr.get_app_url(),
                        created_at=sr.created_at.isoformat(),
                        run_time_sec=sr.run_time.total_seconds(),
                        status=self.page_cls.get_run_state(state),
                        detail=state.get(StateKeys.run_status) or "",
                        output=output,
                    )
                )
        except Exception as e:
            self.queue.put(StreamError(detail=err_msg_for_exc(e)))
            raise
        finally:
            self.queue.put(None)

    def on_run_created(self, sr: SavedRun):
        self.run_id = sr.run_id
        self.uid = sr.uid
        self.queue.put(RunStart(**build_async_api_response(sr)))

    def send_run_status(
        self,
        update_msg_id: str | None = None,
        references: list[SearchReference] | None = None,
        prompt_delta: dict[int, ConversationEntry] | None = None,
    ) -> str | None:
        self.queue.put(
            MessagePart(
                status=self.recipe_run_state,
                detail=self.run_status,
                references=(
                    #  avoid sending the entire snippet to save bandwidth
                    [r | dict(snippet="") for r in references] if references else None
                ),
                prompt_delta=prompt_delta or None,
            )
        )
        return None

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
        response = MessagePart(
            status=self.recipe_run_state,
            detail=self.run_status,
            text=text,
            audio=audio and audio[0],
            video=video and video[0],
            buttons=buttons,
            documents=documents,
        )
        self.queue.put(response)
        return self.bot_message_id

    def mark_read(self):
        pass

    def get_input_text(self) -> str | None:
        return self.request.input_prompt

    def get_input_audio(self) -> str | None:
        return self.request.input_audio

    def get_input_images(self) -> list[str] | None:
        return self.request.input_images

    def get_input_documents(self) -> list[str] | None:
        return self.request.input_documents

    def get_interactive_msg_info(self) -> ButtonPressed | None:
        return self.request.button_pressed

    def get_location_info(self) -> dict | None:
        return self.request.input_location
