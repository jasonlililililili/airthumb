from __future__ import annotations

from copy import deepcopy
from typing import Any


SCHEMAS: dict[str, dict[str, Any]] = {
    "DeviceListResponse": {
        "type": "object",
        "required": ["defaultDevice", "devices"],
        "properties": {
            "defaultDevice": {"type": "string"},
            "devices": {
                "type": "array",
                "items": {"type": "string"},
            },
        },
        "additionalProperties": False,
    },
    "IOSDeviceStatus": {
        "type": "object",
        "required": ["platform"],
        "properties": {
            "platform": {"const": "ios"},
            "session": {"type": ["string", "null"]},
            "value": {"type": "object", "additionalProperties": True},
            "sessionId": {"type": ["string", "null"]},
            "airthumb": {"type": "object", "additionalProperties": True},
            "state": {"type": "string"},
            "error": {"type": "string"},
        },
        "additionalProperties": True,
    },
    "AndroidDeviceStatus": {
        "type": "object",
        "required": ["platform"],
        "properties": {
            "platform": {"const": "android"},
            "session": {"type": "null"},
            "serial": {"type": "string"},
            "manufacturer": {"type": "string"},
            "model": {"type": "string"},
            "version": {"type": "string"},
            "state": {"type": "string"},
            "error": {"type": "string"},
        },
        "additionalProperties": True,
    },
    "StatusResponse": {
        "type": "object",
        "required": ["state", "defaultDevice", "devices"],
        "properties": {
            "state": {"type": "string", "enum": ["ready", "degraded"]},
            "defaultDevice": {"type": "string"},
            "devices": {
                "type": "object",
                "additionalProperties": {
                    "oneOf": [
                        {"$ref": "#/components/schemas/IOSDeviceStatus"},
                        {"$ref": "#/components/schemas/AndroidDeviceStatus"},
                    ]
                },
            },
        },
        "additionalProperties": False,
    },
    "ShutdownResponse": {
        "type": "object",
        "required": ["state"],
        "properties": {"state": {"const": "stopping"}},
        "additionalProperties": False,
    },
    "Error": {
        "type": "object",
        "required": ["error", "message"],
        "properties": {
            "error": {"type": "string", "description": "Stable error class."},
            "message": {"type": "string", "description": "Human-readable explanation."},
        },
        "additionalProperties": False,
    },
    "Point": {
        "type": "array",
        "description": "A screen-space [x, y] point in device viewport pixels.",
        "prefixItems": [{"type": "integer"}, {"type": "integer"}],
        "minItems": 2,
        "maxItems": 2,
    },
    "Bounds": {
        "type": "array",
        "description": "A [left, top, width, height] rectangle.",
        "prefixItems": [
            {"type": "integer"},
            {"type": "integer"},
            {"type": "integer", "minimum": 1},
            {"type": "integer", "minimum": 1},
        ],
        "minItems": 4,
        "maxItems": 4,
    },
    "ElementSelector": {
        "type": "object",
        "properties": {
            "role": {"type": "string"},
            "text": {"type": "string"},
            "name": {"type": ["string", "null"]},
            "label": {"type": ["string", "null"]},
            "resourceId": {"type": ["string", "null"]},
            "value": {"type": ["string", "null"]},
        },
        "minProperties": 1,
        "additionalProperties": False,
    },
    "Element": {
        "type": "object",
        "required": [
            "index",
            "role",
            "text",
            "center",
            "bounds",
            "actionable",
        ],
        "properties": {
            "index": {"type": "integer", "minimum": 1},
            "role": {"type": "string", "examples": ["Button", "TextField", "Icon"]},
            "text": {"type": "string"},
            "center": {"$ref": "#/components/schemas/Point"},
            "bounds": {"$ref": "#/components/schemas/Bounds"},
            "value": {"type": ["string", "null"]},
            "name": {"type": ["string", "null"]},
            "label": {"type": ["string", "null"]},
            "resource_id": {"type": ["string", "null"]},
            "actionable": {"type": "boolean"},
        },
        "additionalProperties": False,
    },
    "Observation": {
        "type": "object",
        "required": [
            "device",
            "platform",
            "app",
            "generation",
            "viewport",
            "screenKey",
            "elements",
        ],
        "properties": {
            "device": {"type": "string"},
            "platform": {"type": "string", "enum": ["ios", "android"]},
            "app": {"type": "string"},
            "generation": {"type": "integer", "minimum": 1},
            "viewport": {
                "oneOf": [
                    {"$ref": "#/components/schemas/Point"},
                    {"type": "null"},
                ]
            },
            "screenKey": {"type": "string"},
            "elements": {
                "type": "array",
                "items": {"$ref": "#/components/schemas/Element"},
            },
        },
        "additionalProperties": False,
    },
    "ElementTarget": {
        "oneOf": [
            {
                "type": "object",
                "required": ["id"],
                "properties": {
                    "id": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "Element index from the latest observation.",
                    }
                },
            },
            {
                "type": "object",
                "required": ["selector"],
                "properties": {
                    "selector": {
                        "oneOf": [
                            {"type": "string"},
                            {"$ref": "#/components/schemas/ElementSelector"},
                        ]
                    }
                },
            },
        ]
    },
    "TapAction": {
        "allOf": [
            {"$ref": "#/components/schemas/ElementTarget"},
            {
                "type": "object",
                "required": ["op"],
                "properties": {"op": {"const": "tap"}},
            },
        ]
    },
    "TextAction": {
        "allOf": [
            {"$ref": "#/components/schemas/ElementTarget"},
            {
                "type": "object",
                "required": ["op", "text"],
                "properties": {
                    "op": {"enum": ["type", "replace"]},
                    "text": {"type": "string"},
                },
            },
        ]
    },
    "SwipeAction": {
        "type": "object",
        "required": ["op"],
        "properties": {
            "op": {"const": "swipe"},
            "direction": {
                "type": "string",
                "enum": ["up", "down", "left", "right"],
            },
            "from": {"$ref": "#/components/schemas/Point"},
            "to": {"$ref": "#/components/schemas/Point"},
        },
        "anyOf": [
            {"required": ["direction"]},
            {"required": ["from", "to"]},
        ],
    },
    "SimpleAction": {
        "type": "object",
        "required": ["op"],
        "properties": {"op": {"enum": ["home", "back"]}},
    },
    "LaunchAction": {
        "type": "object",
        "required": ["op", "app"],
        "properties": {
            "op": {"const": "launch"},
            "app": {"type": "string", "description": "iOS bundle ID or Android package."},
        },
    },
    "WaitAction": {
        "type": "object",
        "required": ["op"],
        "properties": {
            "op": {"const": "wait"},
            "contains": {"type": "string"},
            "role": {"type": "string"},
            "value": {"type": "string"},
            "timeoutMs": {"type": "integer", "minimum": 1},
            "intervalMs": {"type": "integer", "minimum": 50},
        },
        "anyOf": [
            {"required": ["contains"]},
            {"required": ["role"]},
            {"required": ["value"]},
        ],
    },
    "Action": {
        "oneOf": [
            {"$ref": "#/components/schemas/TapAction"},
            {"$ref": "#/components/schemas/TextAction"},
            {"$ref": "#/components/schemas/SwipeAction"},
            {"$ref": "#/components/schemas/SimpleAction"},
            {"$ref": "#/components/schemas/LaunchAction"},
            {"$ref": "#/components/schemas/WaitAction"},
        ],
        "discriminator": {"propertyName": "op"},
    },
    "ActionsRequest": {
        "type": "object",
        "required": ["actions"],
        "properties": {
            "device": {"type": "string"},
            "generation": {
                "type": "integer",
                "minimum": 1,
                "description": "Current observation generation. Strongly recommended for tap/type.",
            },
            "refresh": {
                "type": "boolean",
                "default": True,
                "description": "Refresh UI after the full batch.",
            },
            "actions": {
                "type": "array",
                "minItems": 1,
                "items": {"$ref": "#/components/schemas/Action"},
            },
        },
        "additionalProperties": False,
    },
    "ActionResult": {
        "type": "object",
        "required": ["op"],
        "properties": {
            "op": {"type": "string"},
            "element": {"type": "integer"},
            "length": {"type": "integer"},
            "direction": {"type": "string"},
            "app": {"type": "string"},
            "matched": {"type": "boolean"},
            "generation": {"type": "integer"},
        },
        "additionalProperties": True,
    },
    "ActionsResponse": {
        "type": "object",
        "required": ["device", "results", "observation"],
        "properties": {
            "device": {"type": "string"},
            "results": {
                "type": "array",
                "items": {"$ref": "#/components/schemas/ActionResult"},
            },
            "observation": {
                "oneOf": [
                    {"$ref": "#/components/schemas/Observation"},
                    {"type": "null"},
                ]
            },
        },
        "additionalProperties": False,
    },
    "WaitRequest": {
        "type": "object",
        "properties": {
            "device": {"type": "string"},
            "contains": {"type": "string"},
            "role": {"type": "string"},
            "value": {"type": "string"},
            "timeoutMs": {"type": "integer", "minimum": 1, "default": 10000},
            "intervalMs": {"type": "integer", "minimum": 50, "default": 350},
        },
        "anyOf": [
            {"required": ["contains"]},
            {"required": ["role"]},
            {"required": ["value"]},
        ],
        "additionalProperties": False,
    },
    "RecipeRunRequest": {
        "type": "object",
        "properties": {
            "device": {"type": "string"},
            "approvePayment": {
                "type": "boolean",
                "default": False,
                "description": "Does not simulate authentication. Explicitly authorizes a recipe's guarded payment step.",
            },
        },
        "additionalProperties": False,
    },
    "RecipeList": {
        "type": "object",
        "required": ["recipes"],
        "properties": {
            "recipes": {"type": "array", "items": {"type": "string"}}
        },
        "additionalProperties": False,
    },
    "RecipeRunResponse": {
        "type": "object",
        "required": ["recipe", "device", "results"],
        "properties": {
            "recipe": {"type": "string"},
            "device": {"type": "string"},
            "results": {"type": "array", "items": {"type": "object"}},
        },
        "additionalProperties": False,
    },
}


OPERATIONS: list[dict[str, Any]] = [
    {
        "id": "status",
        "method": "GET",
        "path": "/v1/status",
        "summary": "Read daemon and device health, including MJPEG stream state.",
        "responseSchema": "StatusResponse",
        "safety": "read-only",
        "example": "GET /v1/status",
    },
    {
        "id": "devices",
        "method": "GET",
        "path": "/v1/devices",
        "summary": "List configured device names and the default device.",
        "responseSchema": "DeviceListResponse",
        "safety": "read-only",
        "example": "GET /v1/devices",
    },
    {
        "id": "observe",
        "method": "GET",
        "path": "/v1/observe?device={device}",
        "summary": "Prune the current UI hierarchy and number interactive elements.",
        "responseSchema": "Observation",
        "safety": "read-only",
        "parameters": [
            {
                "name": "device",
                "in": "query",
                "type": "string",
                "required": False,
                "description": "Configured device name. Uses defaultDevice when omitted.",
            }
        ],
        "example": "GET /v1/observe?device=iphone",
    },
    {
        "id": "screenshot",
        "method": "GET",
        "path": "/v1/screenshot?device={device}",
        "summary": "Return the latest cached JPEG or a platform screenshot fallback.",
        "responseSchema": "binary:image/jpeg,image/png",
        "safety": "read-only",
        "example": "GET /v1/screenshot?device=iphone",
    },
    {
        "id": "actions",
        "method": "POST",
        "path": "/v1/actions",
        "summary": "Execute one or more tap, text, navigation, swipe, launch, or wait actions.",
        "requestSchema": "ActionsRequest",
        "responseSchema": "ActionsResponse",
        "safety": "mutating",
        "example": {
            "device": "iphone",
            "generation": 18,
            "refresh": False,
            "actions": [
                {"op": "replace", "id": 2, "text": "120"},
            ],
        },
    },
    {
        "id": "wait",
        "method": "POST",
        "path": "/v1/wait",
        "summary": "Wait until the pruned UI contains a text, role, or value match.",
        "requestSchema": "WaitRequest",
        "responseSchema": "Observation",
        "safety": "read-only-with-polling",
        "example": {
            "device": "iphone",
            "contains": "Manage Octopus",
            "timeoutMs": 15000,
        },
    },
    {
        "id": "recipes-list",
        "method": "GET",
        "path": "/v1/recipes",
        "summary": "List locally installed deterministic recipes.",
        "responseSchema": "RecipeList",
        "safety": "read-only",
        "example": "GET /v1/recipes",
    },
    {
        "id": "recipe-run",
        "method": "POST",
        "path": "/v1/recipes/{name}",
        "summary": "Run a deterministic recipe. Payment steps are blocked unless explicitly approved.",
        "requestSchema": "RecipeRunRequest",
        "responseSchema": "RecipeRunResponse",
        "safety": "mutating; payment-guarded",
        "example": {
            "device": "iphone",
            "approvePayment": False,
        },
    },
    {
        "id": "shutdown",
        "method": "POST",
        "path": "/v1/shutdown",
        "summary": "Stop the local AirThumb daemon and close device sessions.",
        "responseSchema": "ShutdownResponse",
        "safety": "local-service-control",
        "example": {},
    },
    {
        "id": "help",
        "method": "GET",
        "path": "/v1/help/{topic?}",
        "summary": "Query operation or type help. Omit topic for the complete index.",
        "responseSchema": "object",
        "safety": "read-only",
        "example": "GET /v1/help/actions",
    },
    {
        "id": "schema",
        "method": "GET",
        "path": "/v1/schema/{name}",
        "summary": "Return one JSON Schema by exact type name.",
        "responseSchema": "object",
        "safety": "read-only",
        "example": "GET /v1/schema/Observation",
    },
    {
        "id": "openapi",
        "method": "GET",
        "path": "/openapi.json",
        "summary": "Return the complete OpenAPI 3.1 document.",
        "responseSchema": "OpenAPI",
        "safety": "read-only",
        "example": "GET /openapi.json",
    },
]


TYPE_EXAMPLES: dict[str, Any] = {
    "Point": [196, 426],
    "Bounds": [24, 600, 345, 51],
    "Element": {
        "index": 2,
        "role": "TextField",
        "text": "Top-up amount",
        "center": [226, 414],
        "bounds": [84, 394, 285, 40],
        "value": "120",
        "name": "Top-up amount",
        "label": "Top-up amount",
        "resource_id": None,
        "actionable": True,
    },
    "Observation": {
        "device": "iphone",
        "platform": "ios",
        "app": "com.example.app",
        "generation": 18,
        "viewport": [393, 852],
        "screenKey": "a13f2bcae1d0",
        "elements": [],
    },
    "ActionsRequest": {
        "device": "iphone",
        "generation": 18,
        "refresh": True,
        "actions": [{"op": "tap", "id": 2}],
    },
    "WaitRequest": {
        "device": "iphone",
        "contains": "Manage Octopus",
        "timeoutMs": 15000,
    },
}


def help_index() -> dict[str, Any]:
    return {
        "name": "AirThumb API",
        "version": "0.1.0",
        "openapiUrl": "/openapi.json",
        "operationCount": len(OPERATIONS),
        "schemaCount": len(SCHEMAS),
        "operations": [
            {
                "id": operation["id"],
                "method": operation["method"],
                "path": operation["path"],
                "summary": operation["summary"],
                "requestType": operation.get("requestSchema"),
                "responseType": operation["responseSchema"],
                "safety": operation["safety"],
            }
            for operation in OPERATIONS
        ],
        "types": sorted(SCHEMAS),
        "queries": [
            "GET /v1/help/actions",
            "GET /v1/help/Observation",
            "GET /v1/schema/ActionsRequest",
            "GET /openapi.json",
        ],
    }


def help_topic(topic: str) -> dict[str, Any] | None:
    normalized = topic.casefold()
    for operation in OPERATIONS:
        if operation["id"].casefold() == normalized:
            return {
                "kind": "operation",
                **deepcopy(operation),
            }

    for name, schema in SCHEMAS.items():
        if name.casefold() == normalized:
            result: dict[str, Any] = {
                "kind": "type",
                "name": name,
                "schema": deepcopy(schema),
                "components": {"schemas": deepcopy(SCHEMAS)},
            }
            if name in TYPE_EXAMPLES:
                result["example"] = deepcopy(TYPE_EXAMPLES[name])
            return result
    return None


def schema_help(name: str) -> dict[str, Any] | None:
    return help_topic(name) if _schema_name(name) else None


def openapi_document(base_url: str = "http://127.0.0.1:18100") -> dict[str, Any]:
    paths: dict[str, Any] = {}
    for operation in OPERATIONS:
        path = operation["path"]
        if "?" in path:
            path = path.split("?", 1)[0]
        if "{topic?}" in path:
            path = path.replace("{topic?}", "{topic}")
        method = operation["method"].lower()
        openapi_operation: dict[str, Any] = {
            "operationId": operation["id"],
            "summary": operation["summary"],
            "x-safety": operation["safety"],
            "responses": {
                "200": _openapi_response(operation["responseSchema"]),
                "400": {
                    "description": "Invalid input or device action.",
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/Error"}
                        }
                    },
                },
            },
        }
        if operation.get("requestSchema"):
            openapi_operation["requestBody"] = {
                "required": True,
                "content": {
                    "application/json": {
                        "schema": {
                            "$ref": (
                                "#/components/schemas/"
                                f"{operation['requestSchema']}"
                            )
                        }
                    }
                },
            }
        if operation["id"] == "observe":
            openapi_operation["parameters"] = [
                {
                    "name": "device",
                    "in": "query",
                    "required": False,
                    "schema": {"type": "string"},
                }
            ]
        if "{" in path:
            parameter_name = path.split("{", 1)[1].split("}", 1)[0]
            openapi_operation.setdefault("parameters", []).append(
                {
                    "name": parameter_name,
                    "in": "path",
                    "required": True,
                    "schema": {"type": "string"},
                }
            )
        paths.setdefault(path, {})[method] = openapi_operation

    return {
        "openapi": "3.1.0",
        "info": {
            "title": "AirThumb API",
            "version": "0.1.0",
            "description": (
                "Text-first iOS and Android control API. Payment actions require "
                "explicit human approval and cannot simulate biometric or hardware "
                "security prompts."
            ),
        },
        "servers": [{"url": base_url}],
        "paths": paths,
        "components": {"schemas": deepcopy(SCHEMAS)},
    }


def _schema_name(name: str) -> str | None:
    normalized = name.casefold()
    for schema_name in SCHEMAS:
        if schema_name.casefold() == normalized:
            return schema_name
    return None


def _openapi_response(schema_name: str) -> dict[str, Any]:
    if schema_name.startswith("binary:"):
        return {
            "description": "Screenshot bytes.",
            "content": {
                media_type: {
                    "schema": {"type": "string", "format": "binary"}
                }
                for media_type in schema_name.removeprefix("binary:").split(",")
            },
        }
    if schema_name in SCHEMAS:
        schema = {"$ref": f"#/components/schemas/{schema_name}"}
        return {
            "description": "Successful response.",
            "content": {"application/json": {"schema": schema}},
        }
    return {
        "description": "Successful JSON response.",
        "content": {"application/json": {"schema": {"type": "object"}}},
    }
