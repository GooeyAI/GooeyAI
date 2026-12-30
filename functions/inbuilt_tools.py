from __future__ import annotations

import typing

from django.core.exceptions import ValidationError
from django.utils import timezone
from loguru import logger
from sentry_sdk import capture_exception
from twilio.base.exceptions import TwilioRestException
from twilio.twiml.voice_response import VoiceResponse

from bots.models.bot_integration import validate_phonenumber
from daras_ai_v2 import settings
from daras_ai_v2.custom_enum import GooeyEnum
from daras_ai_v2.exceptions import UserError
from daras_ai_v2.field_render import field_desc
from functions.base_llm_tool import (
    BaseLLMTool,
    get_external_tool_slug_from_url,
)
from functions.composio_tools import ComposioLLMTool
from functions.memory_tools import (
    GooeyMemoryLLMToolDelete,
    GooeyMemoryLLMToolRead,
    GooeyMemoryLLMToolWrite,
)
from functions.models import FunctionScopes
from functions.workflow_tools import WorkflowLLMTool

if typing.TYPE_CHECKING:
    from app_users.models import AppUser
    from bots.models import SavedRun


def get_inbuilt_tools(state: dict) -> typing.Iterable[BaseLLMTool]:
    from composio import Composio

    variables = state.get("variables") or {}

    if variables.get("platform_medium") == "VOICE":
        if state.get("documents"):
            yield VectorSearchLLMTool(state)
        yield CallTransferLLMTool()

    conversation_id = variables.get("conversation_id")
    if conversation_id:
        yield NewConversationLLMTool(conversation_id)

    collect_feedback = variables.get("collect_feedback")
    if collect_feedback:
        yield FeedbackCollectionLLMTool(
            platform_msg_id=collect_feedback.get("last_bot_message_id"),
            conversation_id=variables.get("conversation_id"),
        )

    functions = state.get("functions")
    if not functions:
        return

    composio_tools = {}
    for function in functions:
        url = function.get("url")
        if not url:
            continue
        tool_slug = get_external_tool_slug_from_url(url)
        if not tool_slug:
            continue
        scope = FunctionScopes.get(function.get("scope"))
        try:
            tool_cls = INBUILT_TOOL_MAP[tool_slug]
            yield tool_cls(scope, variables)
        except KeyError:
            composio_tools[tool_slug] = scope
    if settings.COMPOSIO_API_KEY:
        for tool_spec in Composio().tools.get_raw_composio_tools(
            tools=composio_tools, limit=50
        ):
            yield ComposioLLMTool(tool_spec, composio_tools[tool_spec.slug])


class VectorSearchLLMTool(BaseLLMTool):
    disable_dynamic_loader = True
    system_prompt = """
## file_search
Before answering a question, call this tool to lookup information from the knowledge base to inform your responses.
- Given the user's question, formulate a natural language search query that is slightly verbose and precise about intent, entities, and constraints.
- Use the Search Results to produce a coherent answer.
- Search results may be incomplete or irrelevant. Don't make assumptions on the Search Results beyond strictly what's returned.
- Leverage information from multiple search results to respond comprehensively
"""

    def __init__(self, state: dict):
        self.state = state
        super().__init__(
            name="file_search",
            label="File Search",
            description="""
Performs semantic search across a collection of files.
Parts of the documents uploaded by users will returned by this tool.
Issues multiple queries to a search over the file(s) uploaded by the user or internal knowledge sources and displays the results.
You can issue up to five queries at a time.
However, you should only provide multiple queries when the user's question needs to be decomposed / rewritten to find different facts via meaningfully different queries.
Otherwise, prefer providing a single well-written query. Avoid short or generic queries that are extremely broad and will return unrelated results.
You should build well-written queries, including keywords as well as the context, for a hybrid search that combines keyword and semantic search, and returns chunks from documents.
            """,
            properties={
                "queries": {
                    "type": "array",
                    "items": {
                        "type": "string",
                    },
                    "description": "The search queries to use.",
                },
            },
            required=["queries"],
        )

    def call(self, queries: list[str]) -> dict[str, list[str]]:
        from daras_ai_v2.language_model_openai_realtime import yield_from
        from daras_ai_v2.vector_search import DocSearchRequest, get_top_k_references

        return {
            query: yield_from(
                get_top_k_references(
                    DocSearchRequest.model_validate(
                        self.state | {"search_query": query}
                    )
                )
            )
            for query in queries
        }


class CallTransferLLMTool(BaseLLMTool):
    """In-Built tool for transferring phone calls."""

    disable_dynamic_loader = True

    system_prompt = """
## transfer_call
You can transfer the user's call to another phone number using this tool. Some examples of when to use this tool:
- When the user has directly asked to transfer their call or connect them with a phone number.
- When responding with a phone number, offer to transfer their call, even if they haven't explicitly asked to be transferred.
- Before transferring the call, say "Transferring you now..." and then call this tool.
- You MUST NOT make up telephone numbers. You MUST ensure you know the phone number is explicitly from a Knowledge Base before offering to transfer or providing it.
""".strip()

    def __init__(self):
        super().__init__(
            name="transfer_call",
            label="Transfer Call",
            description=(
                "Transfer the active phone call to another phone number. "
                "This will immediately end the current conversation and connect the caller to the specified number. "
                "Use this when the user requests to speak with someone else, "
                "needs to be transferred to a different department, "
                "or when you cannot help them and they need human assistance."
            ),
            properties={
                "phone_number": {
                    "type": "string",
                    "description": (
                        "The destination phone number to transfer the call to. "
                        "Must be in E.164 international format. "
                        "E.164 is the international telephone numbering plan that ensures each device on the PSTN has globally unique number. "
                        "This number allows phone calls and text messages can be correctly routed to individual phones in different countries. "
                        "E.164 numbers are formatted [+] [country code] [subscriber number including area code] and can have a maximum of fifteen digits."
                    ),
                }
            },
            required=["phone_number"],
            await_audio_completed=True,
        )

    def bind(self, *, call_sid: str, bi_id: str):
        self.call_sid = call_sid
        self.bi_id = bi_id
        return self

    def call(self, phone_number: str) -> dict:
        from bots.models import BotIntegration
        from daras_ai_v2.fastapi_tricks import get_api_route_url
        from routers.bots_api import api_hashids
        from routers.twilio_api import twilio_voice_call_status

        try:
            self.call_sid, self.bi_id
        except AttributeError:
            raise RuntimeError(f"This {self.__class__} instance is not yet bound")

        # Validate the phone number before attempting transfer
        try:
            validate_phonenumber(phone_number)
        except ValidationError as e:
            return {
                "success": False,
                "error": f"Invalid phone number format: {str(e)} number should be in E.164 format, try again",
            }

        try:
            bi_id_decoded = api_hashids.decode(self.bi_id)[0]
            bi = BotIntegration.objects.get(id=bi_id_decoded)
        except (IndexError, BotIntegration.DoesNotExist) as e:
            logger.debug(
                f"could not find bot integration with bot_id={self.bi_id}, call_sid={self.call_sid} {e}"
            )
            capture_exception(e)
            return {
                "success": False,
                "error": f"Bot integration not found for bi_id={self.bi_id}",
            }

        client = bi.get_twilio_client()

        resp = VoiceResponse()
        resp.dial(phone_number, action=get_api_route_url(twilio_voice_call_status))

        try:
            # try to transfer the call
            client.calls(self.call_sid).update(twiml=str(resp))
        except TwilioRestException as e:
            logger.error(f"Failed to transfer call: {e}")
            capture_exception(e)
            return {
                "success": False,
                "error": f"Failed to transfer call: {str(e)}",
            }
        else:
            logger.info(f"Successfully initiated transfer to {phone_number}")
            return {
                "success": True,
                "message": f"Successfully initiated transfer to {phone_number}",
            }


class FeedbackCollectionLLMTool(BaseLLMTool):
    """In-Built tool for collecting detailed feedback from users."""

    disable_dynamic_loader = True

    system_prompt = (
        "If the user is providing any feedback, suggestions or corrections instead of a question, "
        "save the feedback by calling the collect_feedback tool. "
        "Don't give an alternative answer, simply accept the feedback as-is."
    )

    def __init__(self, platform_msg_id: str, conversation_id: str):
        from bots.models.convo_msg import Feedback

        self.platform_msg_id = platform_msg_id
        self.conversation_id = conversation_id

        super().__init__(
            name="collect_feedback",
            label="Collect Feedback",
            description=(
                "Collect and save any feedback from the user. "
                "Use this when the user shares feedback about the quality of your response or corrections / comments on your response."
            ),
            properties={
                "sentiment": {
                    "type": "string",
                    "description": (
                        "The sentiment of the user's last message. "
                        "If the user is appreciating your response, choose positive. "
                        "If the user is not happy, is criticizing or is correcting you, choose negative. "
                        "If you are not sure, choose neutral. "
                    ),
                    "enum": Feedback.Rating.names,
                },
                "feedback_text": {
                    "type": "string",
                    "description": "The feedback text from the user. This will be used to improve the bot's response.",
                },
            },
            required=["feedback_text"],
        )

    def call(self, sentiment: str, feedback_text: str) -> dict:
        from bots.models import Feedback, Message
        from routers.bots_api import api_hashids

        try:
            last_msg = Message.objects.get(
                platform_msg_id=self.platform_msg_id,
                conversation_id=api_hashids.decode(self.conversation_id)[0],
            )
        except (IndexError, Message.DoesNotExist):
            return {
                "success": False,
                "error": f"Message not found for platform_msg_id={self.platform_msg_id} and conversation_id={self.conversation_id}",
            }

        try:
            rating = Feedback.Rating[sentiment]
        except Feedback.DoesNotExist:
            return {
                "success": False,
                "error": f"Invalid sentiment: {sentiment}. Must be one of {Feedback.Rating.names}",
            }

        try:
            feedback = last_msg.feedbacks.get(rating=rating, text="", text_english="")
        except Feedback.DoesNotExist:
            feedback = Feedback(message=last_msg, rating=rating)

        feedback.text_english = feedback_text
        feedback.save()

        return {"success": True}


class NewConversationLLMTool(BaseLLMTool):
    """In-Built tool for starting a new conversation."""

    disable_dynamic_loader = True

    def __init__(self, conversation_id: str):
        self.conversation_id = conversation_id
        super().__init__(
            name="new_conversation",
            label="New Conversation",
            description=(
                "Start a new conversation with the user. "
                "Use this when the user wants to start a new conversation, reset the message history, or clear the chat."
                "Keywords: /reset, /new, /restart, /clear"
            ),
            properties={},
            required=[],
        )

    def call(self) -> dict:
        from bots.models import Conversation
        from routers.bots_api import api_hashids

        try:
            convo = Conversation.objects.get(
                id=api_hashids.decode(self.conversation_id)[0]
            )
        except (IndexError, Conversation.DoesNotExist):
            return {
                "success": False,
                "error": (
                    f"Conversation not found for conversation_id={self.conversation_id}. "
                    "Please call this tool from an active deployment."
                ),
            }
        convo.reset_at = timezone.now()
        convo.save(update_fields=["reset_at"])
        return {"success": True}


class UpdateConversationTitleLLMTool(BaseLLMTool):
    """In-Built tool for updating the conversation title."""

    disable_dynamic_loader = True
    name = "update_conversation_title"
    label = "Update Conversation Title"

    def __init__(self, scope: FunctionScopes | None, variables: dict):
        self.web_url = variables.get("web_url") or ""
        self.current_user = None
        super().__init__(
            name=self.name,
            label=self.label,
            description="Update the title of the current conversation",
            properties={
                "title": {
                    "type": "string",
                    "description": "A short, descriptive title for the conversation",
                }
            },
            required=["title"],
        )

    def bind(self, *, current_user: AppUser | None):
        self.current_user = current_user
        return self

    def call(self, title: str) -> dict:
        from daras_ai_v2.workflow_url_input import url_to_runs

        if not self.web_url:
            return {"success": False, "error": "Unknown run URL"}

        sr = url_to_runs(self.web_url)[1]
        message_thread = sr.message_thread
        if not message_thread:
            return {"success": False, "error": "Unknown message thread"}

        if self.current_user and sr.uid != self.current_user.uid:
            return {
                "success": False,
                "error": "You don't have permission to update this conversation",
            }

        message_thread.title = title
        message_thread.save(update_fields=["title"])

        return {"success": True}


class BashLLMTool(WorkflowLLMTool):
    """In-Built tool for running bash commands as a Functions run in a Modal sandbox."""

    disable_dynamic_loader = True
    name = "bash"
    label = "Run Bash Command"

    def __init__(self, scope: FunctionScopes | None, variables: dict):
        from recipes.Functions import FunctionsPage

        self.fn_pr = FunctionsPage.get_root_pr()
        self.fn_sr = self.fn_pr.saved_run
        self._fn_runs = (self.fn_sr, self.fn_pr)
        self.is_function_workflow = True
        BaseLLMTool.__init__(
            self,
            name=self.name,
            label=self.label,
            description=(
                "Run a bash command in an isolated Linux sandbox (Debian, with curl, git and jq installed) "
                "and return its exit code (return_value), stdout (logs) and stderr (error). "
                "Each call is a new sandbox. "
                "The working directory is a persistent workspace folder, files, skills written there are kept across calls, "
                "as are the files of artifacts. Nothing else is, like installed packages and running processes. "
                f"To give the user the link to a file, simply redirect them to {settings.APP_BASE_URL}/account/files/<path>"
                "\n\n"
                "Artifacts are websites that users open and share by link. "
                "To read or edit one, pass its ID in `artifacts`: its files are then in `/artifacts/<id>/`, "
                "outside the working directory. "
                "Its link opens the `index.html` there, and `<link>/<path>` opens any other file. "
                "Files are served as they are, with no server code or build step, so write plain HTML, CSS and JS, "
                "or build elsewhere and copy the output there. "
                "Edits are live as soon as they're saved and there's no version history, "
                "so read a file before changing it, and don't delete or overwrite what the user didn't ask you to. "
                "Making a folder in `/artifacts/` doesn't make a new artifact, and its files are lost."
            ),
            properties={
                "command": {
                    "type": "string",
                    "description": "The bash command or script to run.",
                },
                "artifacts": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": field_desc(FunctionsPage.RequestModel, "artifacts"),
                },
                "mount_files": {
                    "type": "boolean",
                    "default": True,
                    "description": field_desc(
                        FunctionsPage.RequestModel, "mount_files"
                    ),
                },
                "apt_install": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": field_desc(
                        FunctionsPage.RequestModel, "apt_install"
                    ),
                },
            },
            required=["command"],
        )

    def get_request_body(self, kwargs: dict) -> dict:
        from recipes.Functions import CodeLanguages

        artifacts = kwargs.get("artifacts") or []
        if artifacts and is_deployed_run(self.saved_run):
            # a deployed bot runs as whoever made it: people chatting with it mustn't get
            # to open that person's artifacts
            raise UserError("Artifacts can't be opened from a deployed bot.")
        if self.saved_run.artifact:
            artifacts = [self.saved_run.artifact.artifact_id, *artifacts]
        return dict(
            language=CodeLanguages.bash.name,
            code=kwargs["command"],
            # the model may pass null for what it leaves out
            mount_files=kwargs.get("mount_files") is not False,
            artifacts=list(dict.fromkeys(artifacts)) or None,
            apt_install=kwargs.get("apt_install") or None,
        )


def is_deployed_run(sr: SavedRun) -> bool:
    """Whether it comes from a deployed bot, directly or through the runs that called it."""
    from bots.models import SavedRun

    while sr:
        if sr.surface == SavedRun.Surface.deployment:
            return True
        called_fn = sr.called_by_runs.select_related("saved_run").first()
        sr = called_fn and called_fn.saved_run
    return False


class GooeyToolkit(GooeyEnum):
    inbuilt = "Gooey.AI Inbuilt"
    GOOEY_AI_MEMORY = "Gooey.AI Memory"


MEMORY_TOOLS = (
    GooeyMemoryLLMToolRead,
    GooeyMemoryLLMToolWrite,
    GooeyMemoryLLMToolDelete,
)
INBUILT_TOOL_MAP = {tool.name: tool for tool in MEMORY_TOOLS} | {
    UpdateConversationTitleLLMTool.name: UpdateConversationTitleLLMTool,
    BashLLMTool.name: BashLLMTool,
}
