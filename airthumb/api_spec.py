from __future__ import annotations

from copy import deepcopy
from typing import Any

from .config import load_config_schema


def _config_schema_component() -> dict[str, Any]:
    schema = load_config_schema()
    schema.pop("$schema", None)
    return schema


SCHEMAS: dict[str, dict[str, Any]] = {
    "AirThumbConfig": _config_schema_component(),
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
            "backend": {"type": "string", "enum": ["adb", "uiautomator2"]},
            "backendMode": {"type": "string", "enum": ["auto", "adb", "uiautomator2"]},
            "adbTransport": {"type": "string", "enum": ["tcp", "subprocess"]},
            "uiautomator2": {"type": "object", "additionalProperties": True},
            "airthumb": {"type": "object", "additionalProperties": True},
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
            "backend": {
                "type": "string",
                "description": "Diagnostic backend identifier used for this observation (e.g. wda, adb, uiautomator2).",
            },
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
    "TapTarget": {
        "oneOf": [
            {"$ref": "#/components/schemas/ElementTarget"},
            {
                "type": "object",
                "required": ["point"],
                "properties": {"point": {"$ref": "#/components/schemas/Point"}},
            },
            {
                "type": "object",
                "required": ["visualCell"],
                "properties": {
                    "visualCell": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "Cell in the daemon's current visual grid region.",
                    }
                },
            },
        ]
    },
    "TapAction": {
        "allOf": [
            {"$ref": "#/components/schemas/TapTarget"},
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
                "description": "Refresh UI once after the full batch. Set false to keep the element cache.",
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
            "point": {"$ref": "#/components/schemas/Point"},
            "visualCell": {"type": "integer"},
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
            "refresh": {
                "type": "boolean",
                "default": True,
                "description": "Refresh once after the recipe unless a step explicitly needs a fresh screen first.",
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
            "observation": {
                "anyOf": [
                    {"$ref": "#/components/schemas/Observation"},
                    {"type": "null"},
                ]
            },
        },
        "additionalProperties": False,
    },
    "VisualState": {
        "type": "object",
        "required": ["device", "grid", "region", "depth", "historyDepth"],
        "properties": {
            "device": {"type": "string"},
            "grid": {"type": "integer", "minimum": 2, "maximum": 5},
            "region": {
                "type": "array",
                "description": "Normalized [x,y,width,height] within the full screen.",
                "prefixItems": [
                    {"type": "number", "minimum": 0, "maximum": 1},
                    {"type": "number", "minimum": 0, "maximum": 1},
                    {"type": "number", "exclusiveMinimum": 0, "maximum": 1},
                    {"type": "number", "exclusiveMinimum": 0, "maximum": 1},
                ],
                "minItems": 4,
                "maxItems": 4,
            },
            "depth": {"type": "integer", "minimum": 0},
            "historyDepth": {"type": "integer", "minimum": 0},
        },
        "additionalProperties": False,
    },
    "VisualRequest": {
        "type": "object",
        "required": ["op"],
        "properties": {
            "device": {"type": "string"},
            "op": {"enum": ["reset", "zoom", "undo"]},
            "grid": {"type": "integer", "minimum": 2, "maximum": 5, "default": 3},
            "cell": {
                "type": "integer",
                "minimum": 1,
                "description": "Required for zoom and interpreted within the current grid.",
            },
        },
        "additionalProperties": False,
    },
    "SetupUA2Request": {
        "type": "object",
        "required": ["authorize"],
        "properties": {
            "device": {"type": "string"},
            "authorize": {
                "type": "boolean",
                "description": "Must be true to explicitly authorize installing or starting UIAutomator2 on the device.",
            },
            "version": {"type": "string"},
            "serverApk": {"type": "string"},
            "testApk": {"type": "string"},
            "startOnly": {"type": "boolean", "default": False},
            "timeoutSec": {"type": "number", "minimum": 5, "default": 20},
        },
        "additionalProperties": False,
    },
    "SetupUA2Response": {
        "type": "object",
        "required": ["device", "state", "backend", "version", "installed", "started"],
        "properties": {
            "device": {"type": "string"},
            "state": {"type": "string"},
            "backend": {"type": "string"},
            "version": {"type": "string"},
            "installed": {"type": "boolean"},
            "started": {"type": "boolean"},
            "sessionId": {"type": ["string", "null"]},
            "apks": {"type": ["object", "null"], "additionalProperties": True},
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
        "path": "/v1/screenshot?device={device}&grid={grid}&region={region}",
        "summary": "Return a cached screenshot, optionally cropped and overlaid with numbered cells.",
        "responseSchema": "binary:image/jpeg,image/png",
        "safety": "read-only",
        "parameters": [
            {"name": "device", "in": "query", "type": "string", "required": False},
            {
                "name": "grid",
                "in": "query",
                "type": "integer",
                "required": False,
                "description": "2-5. Adds numbered square cells.",
            },
            {
                "name": "region",
                "in": "query",
                "type": "string",
                "required": False,
                "description": "Normalized x,y,width,height; for example 0,0,1,1.",
            },
            {
                "name": "maxEdge",
                "in": "query",
                "type": "integer",
                "required": False,
            },
        ],
        "example": "GET /v1/screenshot?device=iphone&grid=3&region=0,0,1,1",
    },
    {
        "id": "visual-state",
        "method": "GET",
        "path": "/v1/visual/state?device={device}",
        "summary": "Read the current recursive visual-grid region.",
        "responseSchema": "VisualState",
        "safety": "read-only",
        "parameters": [
            {"name": "device", "in": "query", "type": "string", "required": False},
        ],
        "example": "GET /v1/visual/state?device=iphone",
    },
    {
        "id": "visual-control",
        "method": "POST",
        "path": "/v1/visual",
        "summary": "Reset, zoom into, or undo a numbered visual-grid selection.",
        "requestSchema": "VisualRequest",
        "responseSchema": "VisualState",
        "safety": "local-visual-state",
        "example": {"device": "iphone", "op": "zoom", "cell": 5},
    },
    {
        "id": "visual-screenshot",
        "method": "GET",
        "path": "/v1/visual/screenshot?device={device}",
        "summary": "Return the current zoom region as a numbered grid image.",
        "responseSchema": "binary:image/jpeg",
        "safety": "read-only",
        "parameters": [
            {"name": "device", "in": "query", "type": "string", "required": False},
            {
                "name": "maxEdge",
                "in": "query",
                "type": "integer",
                "required": False,
            },
        ],
        "example": "GET /v1/visual/screenshot?device=iphone",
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
            "refresh": False,
            "actions": [
                {"op": "tap", "point": [196, 426]},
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
        "id": "setup-ua2",
        "method": "POST",
        "path": "/v1/setup/ua2",
        "summary": "Explicitly install and start the Appium UIAutomator2 server on an Android device.",
        "requestSchema": "SetupUA2Request",
        "responseSchema": "SetupUA2Response",
        "safety": "mutating; explicit-authorization-required",
        "example": {
            "device": "android",
            "authorize": True,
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
    "VisualState": {
        "device": "iphone",
        "grid": 3,
        "region": [0.333333, 0.333333, 0.333333, 0.333333],
        "depth": 1,
        "historyDepth": 1,
    },
    "VisualRequest": {"device": "iphone", "op": "zoom", "cell": 5},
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
        if operation.get("parameters"):
            openapi_operation["parameters"] = []
            for parameter in operation["parameters"]:
                item = {
                    "name": parameter["name"],
                    "in": parameter["in"],
                    "required": parameter.get("required", False),
                    "schema": {"type": parameter.get("type", "string")},
                }
                if parameter.get("description"):
                    item["description"] = parameter["description"]
                openapi_operation["parameters"].append(item)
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
