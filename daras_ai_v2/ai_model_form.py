from __future__ import annotations

import copy
import json
import typing
from textwrap import dedent
from urllib.parse import unquote

import gooey_gui as gui

from ai_models.models import AIModelSpec
from daras_ai_v2 import icons
from daras_ai_v2.safety_checker import safety_checker
from daras_ai_v2.variables_widget import render_prompt_vars


def run_prompt_safety_checker(inputs: dict) -> typing.Iterator[str | None]:
    for key in ["prompt", "text_prompt", "negative_prompt"]:
        text = inputs.get(key)
        if not text:
            continue
        text = inputs[key] = render_prompt_vars(text, gui.session_state)
        yield "Running safety checker..."
        safety_checker(text=text)


def render_fields(
    key: str,
    available_models: dict[str, AIModelSpec],
    selected_models: list[str],
    skip_fields: typing.Iterable[str] = (),
):
    models = list(
        filter(None, (available_models.get(name) for name in selected_models))
    )
    if not models:
        return

    try:
        input_schema = build_combined_input_schema(
            models,
            skip_fields=skip_fields,
        )
    except Exception as e:
        gui.error(f"Error getting input fields: {e}")
        return
    if not input_schema:
        return

    required_fields = set(input_schema.get("required", []))
    ordered_fields = list(input_schema["properties"])
    old_inputs = gui.session_state.get(key) or {}
    new_inputs = {}

    for name in ordered_fields:
        field = input_schema["properties"][name]
        label = field.get("title") or name.title()
        if name in required_fields:
            label = "##### " + label
        value = old_inputs.get(name, field.get("default"))

        value = render_field(
            field=field, name=name, label=label, value=value, key=f"{key}:{name}"
        )
        # leave unset fields out of the payload so the model uses its own default
        if value is not None:
            new_inputs[name] = value

    gui.session_state[key] = new_inputs


def build_combined_input_schema(
    models: typing.Iterable[AIModelSpec],
    skip_fields: typing.Iterable[str] = (),
) -> dict[str, typing.Any] | None:
    model_input_schemas = [
        (schema, model.schema)
        for model in models
        if (schema := extract_openapi_schema(model.schema, "request"))
    ]
    if not model_input_schemas:
        return None

    common_fields = set.intersection(
        *(set(schema.get("properties", {})) for schema, _ in model_input_schemas)
    )

    schema, document = model_input_schemas[0]
    required_fields = set(schema.get("required", []))
    ordered_fields = list(schema.get("x-fal-order-properties") or list(common_fields))
    ordered_fields.sort(key=lambda x: x not in required_fields)
    # fields are copied out of the openapi doc, so inline their component refs
    defs = drop_recursive_defs(
        collect_schema_defs(document) | collect_schema_defs(schema)
    )

    properties = {}
    required = []
    for name in ordered_fields:
        if name not in common_fields or name in skip_fields:
            continue
        properties[name] = expand_schema(schema["properties"][name], defs)
        if name in required_fields:
            required.append(name)

    ret = {"type": "object", "properties": properties}
    if required:
        ret["required"] = required
    return ret


def collect_schema_defs(document: dict) -> dict[str, typing.Any]:
    """
    Map every local $ref target in an openapi doc or a bare json schema to its definition.
    A model's schema can be the full fal openapi doc, or just its request schema,
    which may keep its definitions under $defs or definitions instead of components.
    """
    defs = {}
    for prefix, container in (
        ("#/components/schemas/", document.get("components", {}).get("schemas")),
        ("#/$defs/", document.get("$defs")),
        ("#/definitions/", document.get("definitions")),
    ):
        if not isinstance(container, dict):
            continue
        for name, value in container.items():
            defs[prefix + name] = value
    return defs


def drop_recursive_defs(defs: dict[str, typing.Any]) -> dict[str, typing.Any]:
    """
    Leave out every definition that leads back to itself, so a ref to it is removed.
    It has no finite expansion, and expanding it part of the way grows factorially
    when several definitions refer to each other.
    """
    edges = {
        key: {ref_target(ref) for ref in schema_refs(value)}
        for key, value in defs.items()
    }
    return {
        key: value for key, value in defs.items() if not leads_to_itself(key, edges)
    }


def leads_to_itself(start: str, edges: dict[str, set[str | None]]) -> bool:
    seen = set()
    stack = list(edges[start])
    while stack:
        key = stack.pop()
        if key == start:
            return True
        if key in edges and key not in seen:
            seen.add(key)
            stack.extend(edges[key])
    return False


def schema_refs(schema: typing.Any) -> list[typing.Any]:
    """Every $ref in a schema position, the same positions expand_schema walks."""
    if isinstance(schema, list):
        return [ref for item in schema for ref in schema_refs(item)]
    if not isinstance(schema, dict):
        return []
    refs = [schema["$ref"]] if "$ref" in schema else []
    for key, value in schema.items():
        if key in SCHEMA_MAP_KEYWORDS and isinstance(value, dict):
            refs += schema_refs(list(value.values()))
        elif key in SUBSCHEMA_KEYWORDS:
            refs += schema_refs(value)
    return refs


# keywords whose value is a map of names to schemas, so the names are not keywords
SCHEMA_MAP_KEYWORDS = frozenset(
    {
        "properties",
        "patternProperties",
        "dependentSchemas",
        "dependencies",
        "$defs",
        "definitions",
    }
)
# keywords whose value is a schema or a list of schemas
SUBSCHEMA_KEYWORDS = frozenset(
    {
        "anyOf",
        "oneOf",
        "allOf",
        "prefixItems",
        "items",
        "additionalItems",
        "additionalProperties",
        "unevaluatedItems",
        "unevaluatedProperties",
        "contains",
        "contentSchema",
        "propertyNames",
        "not",
        "if",
        "then",
        "else",
    }
)
# keywords that constrain nothing, so a branch made of only these and a $ref is just the $ref
ANNOTATION_KEYWORDS = frozenset(
    {
        "title",
        "description",
        "default",
        "example",
        "examples",
        "deprecated",
        "readOnly",
        "writeOnly",
        "$comment",
    }
)


def expand_schema(schema: typing.Any, defs: dict[str, typing.Any]) -> typing.Any:
    """
    Copy a schema with every $ref replaced by its definition.
    The tool schema is sent without its definitions, so a $ref left in it makes
    strict providers (e.g. Gemini) reject the whole request. A $ref that has no
    definition in `defs` is removed. `defs` must not contain recursive definitions.
    Only positions that hold schemas are walked: a "$ref" key anywhere else,
    such as inside a default or enum value, is data and is copied as it is.
    A branch of anyOf / oneOf / allOf that was nothing but a removed $ref is
    dropped, instead of being left as an empty schema that accepts anything.
    If that leaves an optional field with only its null branch, the union is
    dropped too, instead of telling the model the field must be null.
    A not / if / contains that was nothing but a removed $ref is dropped as well,
    because left empty it would reverse its meaning.
    """
    if isinstance(schema, list):
        return [expand_schema(item, defs) for item in schema]
    if not isinstance(schema, dict):
        return schema

    ret = {}
    for key, value in schema.items():
        if key == "$ref":
            continue
        if key in SCHEMA_MAP_KEYWORDS and isinstance(value, dict):
            ret[key] = {name: expand_schema(sub, defs) for name, sub in value.items()}
            continue
        if key not in SUBSCHEMA_KEYWORDS:
            ret[key] = copy.deepcopy(value)
            continue
        if key in ("not", "if", "then", "else", "contains"):
            condition = schema.get("if" if key in ("then", "else") else key)
            if is_dangling_branch(condition, defs):
                continue
        if key in ("anyOf", "oneOf", "allOf") and isinstance(value, list):
            kept = [branch for branch in value if not is_dangling_branch(branch, defs)]
            expanded = expand_schema(kept, defs)
            if len(kept) < len(value):
                only_null = key != "allOf" and all(
                    isinstance(branch, dict)
                    and branch.get("type") in ("null", ["null"])
                    for branch in expanded
                )
                if not kept or only_null:
                    continue
            ret[key] = expanded
            continue
        ret[key] = expand_schema(value, defs)

    ref = ref_target(schema.get("$ref"))
    if ref not in defs:
        return ret
    target = expand_schema(defs[ref], defs)
    if target is False:
        # a schema that accepts nothing has no other spelling as an object
        return {"not": {}} | ret
    if not isinstance(target, dict):
        return ret
    # keywords written next to the $ref win over the definition's, and stay first
    return ret | {name: sub for name, sub in target.items() if name not in ret}


def is_dangling_branch(branch: typing.Any, defs: dict[str, typing.Any]) -> bool:
    """A branch whose $ref leads nowhere and which says nothing else but annotations."""
    while (
        isinstance(branch, dict)
        and "$ref" in branch
        and branch.keys() <= ANNOTATION_KEYWORDS | {"$ref"}
    ):
        ref = ref_target(branch["$ref"])
        if ref not in defs:
            return True
        # follow an alias to see whether it ends anywhere
        branch = defs[ref]
    return False


def ref_target(ref: typing.Any) -> str | None:
    """Undo the uri and json pointer escapes in a $ref, to match a definition's name."""
    if not isinstance(ref, str):
        return None
    return unquote(ref).replace("~1", "/").replace("~0", "~")


def render_field(*, field: dict, name: str, label: str, value: typing.Any, key: str):
    description = field.get("description")
    if description:
        help_text = dedent(description)
    else:
        help_text = None
    default = field.get("default")
    field = resolve_field_anyof(field)
    match field["type"]:
        case ("string" | "integer" | "number") as _type if field.get("enum"):
            selected_value = gui.selectbox(
                label=label, value=value, help=help_text, options=field["enum"]
            )
            pytype = {"string": str, "integer": int, "number": float}[_type]
            return pytype(selected_value)
        case "array" if "lora" in name or "url" in name:
            return gui.file_uploader(
                label=label,
                value=value,
                help=help_text,
                accept_multiple_files=True,
            )
        case "string" if "lora" in name or "url" in name:
            return gui.file_uploader(
                label=label,
                value=value,
                help=help_text,
            )
        case "string":
            return gui.text_area(label=label, value=value, help=help_text)
        case "integer":
            minimum = field.get("minimum")
            maximum = field.get("maximum")
            if minimum is not None and maximum is not None:
                return render_slider_with_erase(
                    key=key,
                    label=label,
                    value=value,
                    help_text=help_text,
                    minimum=minimum,
                    maximum=maximum,
                    default=default,
                )
            return gui.number_input(
                label=label,
                value=value,
                help=help_text,
                min_value=minimum,
                max_value=maximum,
                step=1,
            )
        case "number":
            return gui.number_input(
                label=label,
                value=value,
                help=help_text,
                min_value=field.get("minimum"),
                max_value=field.get("maximum"),
                step=0.1,
            )
        case "boolean":
            return gui.checkbox(label=label, value=value, help=help_text)
        case "object":
            try:
                json_str = json.dumps(value, indent=2)
            except TypeError:
                json_str = str(value)
            json_str = gui.code_editor(
                label="",
                language="json",
                value=json_str,
                style=dict(maxHeight="300px"),
            )
            try:
                parsed_value = json.loads(json_str)
            except json.JSONDecodeError:
                gui.error("Invalid JSON")
                return None
            if not isinstance(parsed_value, dict):
                gui.error("Value must be a JSON object")
                return None
            return parsed_value


def render_slider_with_erase(
    *,
    key: str,
    label: str,
    value: int | None,
    help_text: str | None,
    minimum: int,
    maximum: int,
    default: int | None,
) -> int | None:
    slider_key = f"__ai_model_field:{key}"

    with gui.div(className="d-flex align-items-end gap-2"):
        with gui.div(className="flex-grow-1"):
            ret = gui.slider(
                label=label,
                min_value=minimum,
                max_value=maximum,
                value=value,
                step=1,
                key=slider_key,
                help=help_text,
                # a field with no default can be left empty, i.e. unset
                allow_none=default is None,
            )
        pressed_erase = gui.button(
            icons.erase,
            key=slider_key + ":erase",
            type="tertiary",
            title="Reset to default",
            # vertically center the button with the slider's input row
            style=dict(marginBottom="0.65rem"),
            disabled=ret == default,
        )

    if pressed_erase:
        gui.session_state[slider_key] = default
        gui.rerun()
    return ret


def resolve_field_anyof(field: dict) -> dict:
    if field.get("type"):
        return field
    for props in field.get("anyOf", []):
        inner_type = props.get("type")
        # e.g. image_size takes a preset name or custom dimensions, show the presets
        if inner_type and inner_type not in ("null", "object"):
            return props
    return {"type": "object"}


def extract_openapi_schema(
    openapi_json: dict, schema_type: typing.Literal["request", "response"]
) -> dict | None:
    if openapi_json.get("properties"):
        return openapi_json

    endpoint_id = (
        openapi_json.get("info", {}).get("x-fal-metadata", {}).get("endpointId")
    )

    paths = openapi_json.get("paths", {})

    if schema_type == "request":
        path_key = f"/{endpoint_id}"
        method_data = paths.get(path_key, {}).get("post", {})
        schema_ref = (
            method_data.get("requestBody", {})
            .get("content", {})
            .get("application/json", {})
            .get("schema", {})
            .get("$ref")
        )
    else:  # output
        path_key = f"/{endpoint_id}/requests/{{request_id}}"
        method_data = paths.get(path_key, {}).get("get", {})
        schema_ref = (
            method_data.get("responses", {})
            .get("200", {})
            .get("content", {})
            .get("application/json", {})
            .get("schema", {})
            .get("$ref")
        )

    if not schema_ref:
        return {}

    schema_name = schema_ref.split("/")[-1]
    return openapi_json.get("components", {}).get("schemas", {}).get(schema_name, {})


def get_url_from_result(result: dict | list | str | None) -> str | None:
    if not result:
        return None
    match result:
        case list():
            return get_url_from_result(result[0])
        case dict():
            return result.get("url")
        case _:
            return result
