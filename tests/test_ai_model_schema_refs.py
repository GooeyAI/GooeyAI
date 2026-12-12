import json
from types import SimpleNamespace

from daras_ai_v2.ai_model_form import build_combined_input_schema

IMAGE_SIZE = {
    "title": "ImageSize",
    "type": "object",
    "properties": {"width": {"type": "integer"}, "height": {"type": "integer"}},
}


def _request_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "prompt": {"type": "string"},
            "image_size": {
                "anyOf": [
                    {"$ref": "#/components/schemas/ImageSize"},
                    {"type": "string", "enum": ["square_hd", "landscape_4_3"]},
                ],
                "default": "landscape_4_3",
            },
        },
        "required": ["prompt"],
    }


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


def _image_size(schema: dict) -> dict:
    return schema["properties"]["image_size"]


def test_full_openapi_doc_inlines_component_refs():
    schema = build_combined_input_schema([SimpleNamespace(schema=_openapi_doc())])
    assert "$ref" not in json.dumps(schema)
    assert _image_size(schema)["anyOf"][0]["properties"]["width"] == {"type": "integer"}


def test_bare_request_schema_with_defs_inlines_refs():
    request = _request_schema()
    request["properties"]["image_size"]["anyOf"][0] = {"$ref": "#/$defs/ImageSize"}
    request["$defs"] = {"ImageSize": IMAGE_SIZE}
    schema = build_combined_input_schema([SimpleNamespace(schema=request)])
    assert "$ref" not in json.dumps(schema)
    assert _image_size(schema)["anyOf"][0]["title"] == "ImageSize"


def test_unresolvable_ref_never_reaches_the_tool_schema():
    # a bare request schema that still points into components it doesn't carry
    schema = build_combined_input_schema([SimpleNamespace(schema=_request_schema())])
    assert "$ref" not in json.dumps(schema)
    assert _image_size(schema)["default"] == "landscape_4_3"
    # the dangling branch is dropped, not left as an empty schema
    assert _image_size(schema)["anyOf"] == [
        {"type": "string", "enum": ["square_hd", "landscape_4_3"]}
    ]
