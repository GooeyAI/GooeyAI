from __future__ import annotations

from typing import Annotated, Literal, TypeVar

from pydantic import (
    BaseModel,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from daras_ai_v2.language_model import ConversationEntry
from daras_ai_v2.openapi_tricks import get_full_pydantic_schema
from functions.base_llm_tool import BaseLLMTool

Text200 = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
Args = TypeVar("Args", bound=BaseModel)


class UILLMTool(BaseLLMTool):
    """A tool the chat widget draws as a card from its arguments. Arguments that
    don't validate go back to the model as an error, so it can fix them."""

    disable_dynamic_loader = True
    # what the model reads once the card is shown
    result: dict = {"status": "ok"}

    def __init__(self, args_model: type[BaseModel], label: str, description: str):
        self.args_model = args_model
        super().__init__(
            name=self.name,
            label=label,
            description=description,
            properties=get_full_pydantic_schema(args_model),
            required=[
                name
                for name, field in args_model.model_fields.items()
                if field.is_required()
            ],
        )

    def call(self, **kwargs) -> dict:
        try:
            self.args_model.model_validate(kwargs)
        except ValidationError as e:
            return {"error": str(e)}
        return self.result


class AskUserQuestionLLMTool(UILLMTool):
    name = "ask_user_question"
    ui = "AskUserQuestion"
    ends_turn = True
    result = {
        "status": "shown",
        "note": "The user's answers will arrive as their next message.",
    }

    def __init__(self):
        super().__init__(
            AskUserQuestionArgs,
            label="Ask User Question",
            description=(
                "Ask the user 1-4 multiple choice questions when an answer would "
                "change what you build and you cannot infer it from the request or "
                "the workflow. Do not ask when a sensible default exists or the user "
                "said to go ahead; choose the default and say so. Ask once, before "
                "you start, with all your questions in one call. Before the "
                "call, write one short sentence saying what you are about to ask "
                "and why; it stays in the chat after the card is answered and "
                'must not repeat the questions. The card adds an "Other" '
                "choice with a free-text box itself, so never include one in the "
                "options. The user's answers arrive as their next message. To ask "
                "for a go-ahead or the next step after finishing work, use "
                f"{SuggestNextStepLLMTool.name} instead."
            ),
        )


class UpdateTodosLLMTool(UILLMTool):
    name = "update_todos"
    ui = "TodoList"

    def __init__(self):
        super().__init__(
            UpdateTodosArgs,
            label="Update Todos",
            description=(
                "Show the user your plan as a checklist whenever you will call "
                "tools more than once, searches and lookups included, so they see "
                "progress instead of a blank reply while you work. Send the whole "
                "list before your first other tool call and again as each step "
                "finishes, with the same title and items, changing only their "
                "status. Mark one item in_progress while you are working on it. "
                "Skip it when you answer without tools or with a single tool call."
            ),
        )


class SuggestNextStepLLMTool(UILLMTool):
    name = "suggest_next_step"
    ui = "NextStep"
    ends_turn = True
    result = {
        "status": "shown",
        "note": "The user's choice will arrive as their next message.",
    }

    def __init__(self):
        super().__init__(
            SuggestNextStepArgs,
            label="Suggest Next Step",
            description=(
                "End every reply with this card, informational answers included, "
                "so the user can take the next step in one click; after an "
                "explanation, offer the hands-on step it leads to, such as building "
                "or trying what you explained. Summarize what you found, answered "
                "or changed, then ask the one question that moves the work "
                "forward, with 1-3 actions that answer it, your recommendation "
                "first. Keep the details, such as links, in your "
                "reply, and don't repeat the summary there. Skip it only for "
                "greetings, thanks and feedback, or when you call "
                f"{AskUserQuestionLLMTool.name}. The clicked action arrives as the "
                "user's next message."
            ),
        )


def summarize_ui_tool_calls(entries: list[ConversationEntry]) -> str:
    """The latest plan and next step shown to the user, as text the model reads
    back in history. A call whose arguments don't parse was never shown."""
    parts = []
    todos = _latest_args(entries, UpdateTodosLLMTool.name, UpdateTodosArgs)
    if todos and todos.todos:
        parts.append(
            "\n".join(
                ["Plan:"]
                + [f"- [{todo.status}] {todo.content}" for todo in todos.todos]
            )
        )
    step = _latest_args(entries, SuggestNextStepLLMTool.name, SuggestNextStepArgs)
    if step:
        parts.append(
            f"Summary: {step.summary}\nAsked: {step.question}\n"
            f"Options: {' | '.join(step.actions)}"
        )
    return "\n\n".join(parts)


def asked_questions_note(entries: list[ConversationEntry]) -> str:
    """The questions a turn ended on, for a reply with no text of its own to
    say what was asked once the card is gone."""
    asked = _latest_args(entries, AskUserQuestionLLMTool.name, AskUserQuestionArgs)
    if not asked:
        return ""
    return "\n".join(
        ["Asked questions:"]
        + [f"{i}. {q.question}" for i, q in enumerate(asked.questions, 1)]
    )


def complete_step_in_progress(entries: list[ConversationEntry]) -> None:
    """Mark this turn's in-progress todo completed. The final reply does that
    step's work, and no tool call can follow the reply to say so."""
    for entry in reversed(entries):
        if entry["role"] == "user":
            return
        for call in reversed(entry.get("tool_calls") or []):
            if call["function"]["name"] != UpdateTodosLLMTool.name:
                continue
            try:
                args = UpdateTodosArgs.model_validate_json(
                    call["function"]["arguments"]
                )
            except ValidationError:
                continue
            for todo in args.todos:
                if todo.status == "in_progress":
                    todo.status = "completed"
            call["function"]["arguments"] = args.model_dump_json()
            return


def with_ui_tools_reminder(
    messages: list[ConversationEntry], tools_by_name: dict[str, BaseLLMTool]
) -> list[ConversationEntry]:
    """A copy of the messages that ends with a reminder of when to use the UI
    tools on offer. A long bot prompt buries their descriptions."""
    lines = []
    if UpdateTodosLLMTool.name in tools_by_name:
        lines.append(
            "If answering takes more than one tool call, send your plan with "
            f"{UpdateTodosLLMTool.name} before your first other tool call."
        )
    if SuggestNextStepLLMTool.name in tools_by_name:
        lines.append(
            f"End your final reply with a {SuggestNextStepLLMTool.name} call in "
            "the same response as your answer, informational answers included: "
            "offer the hands-on next step, such as building or trying what you "
            "explained. Never call it alongside other tool calls. Skip it only for "
            "greetings, thanks and feedback, or when you call "
            f"{AskUserQuestionLLMTool.name}."
        )
    if not lines:
        return messages
    return [*messages, {"role": "system", "content": " ".join(lines)}]


def with_next_step_request(
    messages: list[ConversationEntry],
) -> list[ConversationEntry]:
    """A copy of the messages that asks for the next-step card a finished reply
    left out."""
    request = (
        f"Your reply above ended without the {SuggestNextStepLLMTool.name} card. "
        "Call it now for that reply, and write no other text. If the user only "
        "greeted, thanked or gave feedback, don't call it."
    )
    return [*messages, {"role": "system", "content": request}]


def _latest_args(
    entries: list[ConversationEntry], name: str, args_model: type[Args]
) -> Args | None:
    for entry in reversed(entries):
        for call in reversed(entry.get("tool_calls") or []):
            if call["function"]["name"] != name:
                continue
            try:
                return args_model.model_validate_json(call["function"]["arguments"])
            except ValidationError:
                continue
    return None


class QuestionOption(BaseModel):
    label: Text200
    description: Annotated[str, Field(max_length=200)] | None = None


class Question(BaseModel):
    question: Text200
    description: Text200 | None = Field(
        None,
        description="Context shown in smaller text below the question; "
        "leave it out when the question is clear on its own.",
    )
    header: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12)
    ]
    options: list[QuestionOption] = Field(min_length=2, max_length=4)
    multi_select: bool = False


class AskUserQuestionArgs(BaseModel):
    questions: list[Question] = Field(min_length=1, max_length=4)


class Todo(BaseModel):
    content: Text200
    status: Literal["pending", "in_progress", "completed"]


class UpdateTodosArgs(BaseModel):
    title: Text200 | None = Field(
        None,
        description="One sentence on the goal of the whole list, shown above it. "
        "Keep it the same on every update.",
    )
    todos: list[Todo] = Field(max_length=20)

    @model_validator(mode="after")
    def at_most_one_in_progress(self) -> UpdateTodosArgs:
        if sum(todo.status == "in_progress" for todo in self.todos) > 1:
            raise ValueError("At most one todo can be in_progress")
        return self


class SuggestNextStepArgs(BaseModel):
    summary: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)
    ] = Field(
        description="Two or three short sentences: what the last task found or "
        "changed, then where it stands, including anything not done yet."
    )
    question: Text200 = Field(
        description="The one decision the user makes next, in a short sentence."
    )
    actions: list[
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)
        ]
    ] = Field(
        min_length=1,
        max_length=3,
        description="Button labels of 1-4 words that answer the question, your "
        "recommendation first. A click sends the label as the user's reply.",
    )
