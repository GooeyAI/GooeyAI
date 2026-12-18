import json
from types import SimpleNamespace

from daras_ai_v2.ai_model_form import build_combined_input_schema

IMAGE_SIZE = {
    "title": "ImageSize",
    "type": "object",
    "properties": {"width": {"type": "integer"}, "height": {"type": "integer"}},
}


def test_full_openapi_doc_inlines_component_refs():
    schema = build_combined_input_schema([SimpleNamespace(schema=_openapi_doc())])
    assert "$ref" not in json.dumps(schema)
    assert _image_size(schema)["anyOf"][0]["properties"]["width"] == {"type": "integer"}


def test_bare_request_schema_with_defs_inlines_refs():
    request = _request_schema()
    request["properties"]["image_size"]["anyOf"][0] = {"$ref": "#/$defs/ImageSize"}
    request["$defs"] = {"ImageSize": IMAGE_SIZE}
    schema = _tool_schema(request)
    assert "$ref" not in json.dumps(schema)
    assert _image_size(schema)["anyOf"][0]["title"] == "ImageSize"


def test_unresolvable_ref_never_reaches_the_tool_schema():
    # a bare request schema that still points into components it doesn't carry
    schema = _tool_schema(_request_schema())
    assert "$ref" not in json.dumps(schema)
    assert _image_size(schema)["default"] == "landscape_4_3"
    # the dangling branch is dropped, not left as an empty schema
    assert _image_size(schema)["anyOf"] == [
        {"type": "string", "enum": ["square_hd", "landscape_4_3"]}
    ]


def test_definitions_container_and_oneof_are_resolved():
    request = _request_schema()
    field = request["properties"]["image_size"]
    field["oneOf"] = [{"$ref": "#/definitions/ImageSize"}, field.pop("anyOf")[1]]
    request["definitions"] = {"ImageSize": IMAGE_SIZE}
    schema = _tool_schema(request)
    assert "$ref" not in json.dumps(schema)
    assert _image_size(schema)["oneOf"][0]["title"] == "ImageSize"


def test_recursive_defs_are_removed_instead_of_overflowing_the_stack():
    node = {"type": "object", "properties": {"child": {"$ref": "#/$defs/Node"}}}
    request = _bare_request({"tree": {"$ref": "#/$defs/Node"}}, defs={"Node": node})
    schema = _tool_schema(request)
    assert "$ref" not in json.dumps(schema)
    assert schema["properties"]["tree"] == {}


def test_recursion_in_a_full_openapi_doc_is_cut_too():
    doc = _openapi_doc()
    doc["components"]["schemas"]["ImageSize"] = {"anyOf": [{"$ref": _SIZE_REF}]}
    schema = build_combined_input_schema([SimpleNamespace(schema=doc)])
    assert "$ref" not in json.dumps(schema)


def test_a_def_that_points_at_a_recursive_def_loses_only_that_ref():
    defs = {
        "Node": {"properties": {"child": {"$ref": "#/$defs/Node"}}},
        "Holder": {"type": "object", "properties": {"n": {"$ref": "#/$defs/Node"}}},
    }
    request = _bare_request({"h": {"$ref": "#/$defs/Holder"}}, defs=defs)
    holder = _tool_schema(request)["properties"]["h"]
    assert holder == {"type": "object", "properties": {"n": {}}}


def test_alias_of_a_definition_resolves_to_its_target():
    defs = {"A": {"$ref": "#/$defs/B"}, "B": {"type": "integer"}}
    schema = _tool_schema(_bare_request({"n": {"$ref": "#/$defs/A"}}, defs=defs))
    assert schema["properties"]["n"] == {"type": "integer"}


def test_alias_keeps_the_keywords_written_next_to_its_ref():
    defs = {
        "A": {"$ref": "#/$defs/B", "description": "alias"},
        "B": {"type": "integer", "description": "target"},
    }
    schema = _tool_schema(_bare_request({"n": {"$ref": "#/$defs/A"}}, defs=defs))
    assert schema["properties"]["n"] == {"type": "integer", "description": "alias"}


def test_aliases_that_point_at_each_other_are_cut():
    defs = {"A": {"$ref": "#/$defs/B"}, "B": {"$ref": "#/$defs/A"}}
    schema = _tool_schema(_bare_request({"n": {"$ref": "#/$defs/A"}}, defs=defs))
    assert schema["properties"]["n"] == {}


def test_a_resolvable_ref_next_to_an_unresolvable_one_is_still_inlined():
    field = {
        "$ref": "#/nope",
        "properties": {"a": {"$ref": "#/$defs/Real"}},
    }
    request = _bare_request({"obj": field}, defs={"Real": {"type": "integer"}})
    obj = _tool_schema(request)["properties"]["obj"]
    assert obj == {"properties": {"a": {"type": "integer"}}}


def test_a_ref_that_escapes_or_percent_encodes_its_name_resolves():
    defs = {"a b": {"type": "string"}, "a/b": {"type": "integer"}}
    request = _bare_request(
        {"x": {"$ref": "#/$defs/a%20b"}, "y": {"$ref": "#/$defs/a~1b"}}, defs=defs
    )
    properties = _tool_schema(request)["properties"]
    assert properties == {"x": {"type": "string"}, "y": {"type": "integer"}}


def test_a_ref_key_inside_a_default_value_is_left_alone():
    default = {"$ref": "asset-42", "label": "example"}
    request = _bare_request({"obj": {"type": "object", "default": default}})
    assert _tool_schema(request)["properties"]["obj"]["default"] == default


def test_a_property_named_like_a_keyword_is_still_cleaned():
    request = _bare_request(
        {"obj": {"type": "object", "properties": {"default": {"$ref": "#/nope"}}}}
    )
    assert _tool_schema(request)["properties"]["obj"]["properties"] == {"default": {}}


def test_an_empty_branch_that_was_already_there_is_kept():
    anyof = [{}, {"type": "string"}]
    schema = _tool_schema(_bare_request({"v": {"anyOf": anyof}}))
    assert schema["properties"]["v"]["anyOf"] == anyof


def test_a_dangling_branch_with_annotations_is_dropped():
    anyof = [{"$ref": "#/nope", "description": "size"}, {"type": "string"}]
    schema = _tool_schema(_bare_request({"v": {"anyOf": anyof}}))
    assert schema["properties"]["v"]["anyOf"] == [{"type": "string"}]


def test_a_dangling_allof_branch_is_dropped():
    allof = [{"$ref": "#/nope"}, {"description": "size"}]
    schema = _tool_schema(_bare_request({"v": {"allOf": allof}}))
    assert schema["properties"]["v"]["allOf"] == [{"description": "size"}]


def test_an_optional_ref_field_is_not_left_null_only():
    anyof = [{"$ref": "#/nope"}, {"type": "null"}]
    field = {"anyOf": anyof, "default": None}
    schema = _tool_schema(_bare_request({"v": field}))
    assert schema["properties"]["v"] == {"default": None}


def test_a_ref_inside_a_default_value_is_not_expanded():
    default = {"$ref": "#/$defs/Value"}
    defs = {"Value": {"type": "object", "default": default}}
    schema = _tool_schema(_bare_request({"v": {"$ref": "#/$defs/Value"}}, defs=defs))
    assert schema["properties"]["v"] == {"type": "object", "default": default}


def test_an_encoded_ref_does_not_match_a_literal_percent_name():
    defs = {"a b": {"type": "string"}, "a%20b": {"type": "integer"}}
    request = _bare_request(
        {"x": {"$ref": "#/$defs/a%20b"}, "y": {"$ref": "#/$defs/a%2520b"}}, defs=defs
    )
    properties = _tool_schema(request)["properties"]
    assert properties == {"x": {"type": "string"}, "y": {"type": "integer"}}


def test_a_dangling_ref_next_to_an_enum_keeps_the_enum():
    anyof = [{"$ref": "#/nope", "enum": ["x"]}, {"type": "integer"}]
    schema = _tool_schema(_bare_request({"v": {"anyOf": anyof}}))
    assert schema["properties"]["v"]["anyOf"] == [{"enum": ["x"]}, {"type": "integer"}]


def test_boolean_and_empty_definitions_are_expanded():
    defs = {"Never": False, "Alias": {"$ref": "#/$defs/Never"}, "Any": {}}
    request = _bare_request(
        {"n": {"$ref": "#/$defs/Alias"}, "a": {"$ref": "#/$defs/Any"}}, defs=defs
    )
    assert _tool_schema(request)["properties"] == {"n": {"not": {}}, "a": {}}


def test_an_annotated_null_branch_is_not_left_alone_either():
    anyof = [{"$ref": "#/nope"}, {"type": "null", "description": "optional"}]
    schema = _tool_schema(_bare_request({"v": {"anyOf": anyof}}))
    assert schema["properties"]["v"] == {}


def test_a_branch_that_aliases_nothing_is_dropped():
    defs = {"A": {"$ref": "#/nope"}}
    anyof = [{"$ref": "#/$defs/A"}, {"type": "string"}]
    schema = _tool_schema(_bare_request({"v": {"anyOf": anyof}}, defs=defs))
    assert schema["properties"]["v"]["anyOf"] == [{"type": "string"}]


def test_the_model_schema_is_not_modified():
    request = _request_schema()
    request["$defs"] = {"ImageSize": IMAGE_SIZE}
    before = json.dumps(request)
    _tool_schema(request)["properties"]["image_size"]["anyOf"].clear()
    assert json.dumps(request) == before


def test_defs_that_all_refer_to_each_other_do_not_blow_up():
    defs = {
        f"N{i}": {"properties": {f"to{j}": {"$ref": f"#/$defs/N{j}"} for j in range(9)}}
        for i in range(9)
    }
    schema = _tool_schema(_bare_request({"v": {"$ref": "#/$defs/N0"}}, defs=defs))
    assert schema["properties"]["v"] == {}


def test_keywords_next_to_a_ref_stay_first():
    field = {"$ref": "#/$defs/S", "description": "d"}
    defs = {"S": {"type": "string", "title": "S"}}
    schema = _tool_schema(_bare_request({"v": field}, defs=defs))
    assert list(schema["properties"]["v"]) == ["description", "type", "title"]


def test_a_ref_to_a_null_definition_does_not_leave_a_field_null_only():
    anyof = [{"$ref": "#/nope"}, {"$ref": "#/$defs/Null"}]
    request = _bare_request({"v": {"anyOf": anyof}}, defs={"Null": {"type": "null"}})
    assert _tool_schema(request)["properties"]["v"] == {}


def test_a_condition_that_cannot_be_resolved_is_dropped_not_emptied():
    field = {
        "type": "string",
        "not": {"$ref": "#/nope"},
        "if": {"$ref": "#/nope"},
        "then": {"maxLength": 1},
    }
    schema = _tool_schema(_bare_request({"v": field}))
    assert schema["properties"]["v"] == {"type": "string"}


def test_defs_that_are_not_an_object_are_ignored():
    request = _bare_request({"v": {"type": "string"}})
    request["$defs"] = [1]
    assert _tool_schema(request)["properties"]["v"] == {"type": "string"}


_SIZE_REF = "#/components/schemas/ImageSize"


def _openapi_doc() -> dict:
    return {
        "info": {"x-fal-metadata": {"endpointId": "fal-ai/test"}},
        "paths": {
            "/fal-ai/test": {
                "post": {
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/Input"}
                            }
                        }
                    }
                }
            }
        },
        "components": {
            "schemas": {"Input": _request_schema(), "ImageSize": IMAGE_SIZE}
        },
    }


def _request_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "prompt": {"type": "string"},
            "image_size": {
                "anyOf": [
                    {"$ref": _SIZE_REF},
                    {"type": "string", "enum": ["square_hd", "landscape_4_3"]},
                ],
                "default": "landscape_4_3",
            },
        },
        "required": ["prompt"],
    }


def _bare_request(properties: dict, defs: dict | None = None) -> dict:
    request = {"type": "object", "properties": properties}
    if defs:
        request["$defs"] = defs
    return request


def _tool_schema(request: dict) -> dict:
    return build_combined_input_schema([SimpleNamespace(schema=request)])


def _image_size(schema: dict) -> dict:
    return schema["properties"]["image_size"]
