from __future__ import annotations

import typing
from typing import Annotated, Literal, TypeVar

from pydantic import (
    BaseModel,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from daras_ai_v2.language_model import ConversationEntry
from functions.base_llm_tool import BaseLLMTool

Text200 = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
Args = TypeVar("Args", bound=BaseModel)


class AskUserQuestionLLMTool(BaseLLMTool):
    name = "ask_user_question"
    ui = "AskUserQuestion"
    ends_turn = True
    disable_dynamic_loader = True

    def __init__(self):
        super().__init__(
            name=self.name,
            label="Ask User Question",
            description=(
                "Ask the user 1-4 multiple choice questions when you need a decision "
                "before continuing. Put all your questions in one call. Before the "
                "call, write one short sentence saying what you are about to ask "
                "and why; it stays in the chat after the card is answered and "
                'must not repeat the questions. The card adds an "Other" '
                "choice with a free-text box itself, so never include one in the "
                "options. The user's answers arrive as their next message."
            ),
            **tool_schema(AskUserQuestionArgs),
        )

    def call(self, **kwargs) -> dict:
        try:
            AskUserQuestionArgs.model_validate(kwargs)
        except ValidationError as e:
            return {"error": str(e)}
        return {
            "status": "shown",
            "note": "The user's answers will arrive as their next message.",
        }


class UpdateTodosLLMTool(BaseLLMTool):
    name = "update_todos"
    ui = "TodoList"
    ends_turn = False
    disable_dynamic_loader = True

    def __init__(self):
        super().__init__(
            name=self.name,
            label="Update Todos",
            description=(
                "Show the user your plan as a checklist. Send the whole list each "
                "time you plan or finish a step. Mark one item in_progress while "
                "you are working on it."
            ),
            **tool_schema(UpdateTodosArgs),
        )

    def call(self, **kwargs) -> dict:
        try:
            UpdateTodosArgs.model_validate(kwargs)
        except ValidationError as e:
            return {"error": str(e)}
        return {"status": "ok"}


def summarize_ui_tool_calls(entries: list[ConversationEntry]) -> str:
    """The latest plan shown to the user, as text the model reads back in
    history. A plan whose arguments don't parse was never shown."""
    todos = _latest_args(entries, UpdateTodosLLMTool.name, UpdateTodosArgs)
    if not (todos and todos.todos):
        return ""
    return "\n".join(
        ["Plan:"] + [f"- [{todo.status}] {todo.content}" for todo in todos.todos]
    )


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
    header: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12)
    ]
    options: list[QuestionOption] = Field(min_length=2, max_length=4)
    multi_select: bool = False


class AskUserQuestionArgs(BaseModel):
    questions: list[Question] = Field(min_length=1, max_length=4)


class Todo(BaseModel):
    content: Text200
    active_form: Text200
    status: Literal["pending", "in_progress", "completed"]


class UpdateTodosArgs(BaseModel):
    todos: list[Todo] = Field(max_length=20)

    @model_validator(mode="after")
    def at_most_one_in_progress(self) -> UpdateTodosArgs:
        if sum(todo.status == "in_progress" for todo in self.todos) > 1:
            raise ValueError("At most one todo can be in_progress")
        return self


def tool_schema(args_model: type[BaseModel]) -> dict[str, typing.Any]:
    """`properties`/`required` kwargs for BaseLLMTool, with $refs inlined
    because several providers reject $defs."""
    schema = args_model.model_json_schema()
    defs = schema.pop("$defs", {})
    return {
        "properties": _inline_refs(schema["properties"], defs),
        "required": schema["required"],
    }


def _inline_refs(node: object, defs: dict[str, typing.Any]) -> object:
    if isinstance(node, list):
        return [_inline_refs(item, defs) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        return _inline_refs(defs[node["$ref"].rsplit("/", 1)[-1]], defs)
    return {k: _inline_refs(v, defs) for k, v in node.items()}
