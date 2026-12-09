from __future__ import annotations

import json
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .api_spec import help_index, help_topic, openapi_document, schema_help
from .controller import Controller
from .errors import AirThumbError, StaleGenerationError
from .visual import parse_region


class AirThumbServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        address: tuple[str, int],
        controller: Controller,
        token: str | None = None,
    ):
        super().__init__(address, AirThumbRequestHandler)
        self.controller = controller
        self.token = token


class AirThumbRequestHandler(BaseHTTPRequestHandler):
    server: AirThumbServer

    def do_GET(self) -> None:
        try:
            self._authorize()
            parsed = urlsplit(self.path)
            query = parse_qs(parsed.query)
            if parsed.path == "/healthz":
                self._json(
                    HTTPStatus.OK,
                    {
                        "state": "ready",
                        "service": "airthumb",
                        "devices": self.server.controller.device_names,
                    },
                )
            elif parsed.path == "/v1/status":
                self._json(HTTPStatus.OK, self.server.controller.status())
            elif parsed.path == "/v1/devices":
                self._json(
                    HTTPStatus.OK,
                    {
                        "defaultDevice": self.server.controller.default_device,
                        "devices": self.server.controller.device_names,
                    },
                )
            elif parsed.path == "/v1/observe":
                observation = self.server.controller.observe(
                    self._query_value(query, "device")
                )
                self._json(HTTPStatus.OK, observation.to_dict())
            elif parsed.path == "/openapi.json":
                base_url = (
                    f"http://{self.server.server_address[0]}:"
                    f"{self.server.server_address[1]}"
                )
                self._json(HTTPStatus.OK, openapi_document(base_url))
            elif parsed.path == "/v1/help":
                self._json(HTTPStatus.OK, help_index())
            elif parsed.path.startswith("/v1/help/"):
                topic = parsed.path.removeprefix("/v1/help/").strip("/")
                result = help_topic(topic)
                if result is None:
                    self._json(
                        HTTPStatus.NOT_FOUND,
                        {
                            "error": "UnknownHelpTopic",
                            "message": f"No operation or type named '{topic}'",
                        },
                    )
                else:
                    self._json(HTTPStatus.OK, result)
            elif parsed.path.startswith("/v1/schema/"):
                name = parsed.path.removeprefix("/v1/schema/").strip("/")
                result = schema_help(name)
                if result is None:
                    self._json(
                        HTTPStatus.NOT_FOUND,
                        {
                            "error": "UnknownSchema",
                            "message": f"No schema named '{name}'",
                        },
                    )
                else:
                    self._json(HTTPStatus.OK, result)
            elif parsed.path == "/v1/screenshot":
                grid_value = self._query_value(query, "grid")
                region = parse_region(self._query_value(query, "region"))
                image = self.server.controller.screenshot(
                    self._query_value(query, "device"),
                    region=region,
                    grid=int(grid_value) if grid_value else None,
                    max_edge=self._query_optional_int(query, "maxEdge"),
                )
                self._image(HTTPStatus.OK, image)
            elif parsed.path == "/v1/visual/state":
                self._json(
                    HTTPStatus.OK,
                    self.server.controller.visual_state(
                        self._query_value(query, "device")
                    ),
                )
            elif parsed.path == "/v1/visual/screenshot":
                device = self._query_value(query, "device")
                state = self.server.controller.visual_state(device)
                image = self.server.controller.visual_screenshot(
                    device,
                    max_edge=self._query_int(query, "maxEdge", 960),
                )
                self._image(
                    HTTPStatus.OK,
                    image,
                    {
                        "X-AirThumb-Visual-Grid": str(state["grid"]),
                        "X-AirThumb-Visual-Depth": str(state["depth"]),
                        "X-AirThumb-Visual-Region": ",".join(
                            str(value) for value in state["region"]
                        ),
                    },
                )
            elif parsed.path == "/v1/recipes":
                self._json(
                    HTTPStatus.OK,
                    {"recipes": self.server.controller.recipes()},
                )
            else:
                self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
        except Exception as exc:
            self._handle_error(exc)

    def do_POST(self) -> None:
        try:
            self._authorize()
            parsed = urlsplit(self.path)
            payload = self._read_json()
            if parsed.path == "/v1/actions":
                self._json(
                    HTTPStatus.OK,
                    self.server.controller.perform_actions(payload),
                )
            elif parsed.path == "/v1/wait":
                timeout_ms = int(payload.pop("timeoutMs", 10000))
                observation = self.server.controller.wait_for(
                    payload.pop("device", None),
                    payload,
                    timeout_ms,
                )
                self._json(HTTPStatus.OK, observation.to_dict())
            elif parsed.path == "/v1/visual":
                operation = str(payload.pop("op", "")).casefold()
                device = payload.pop("device", None)
                if operation == "reset":
                    result = self.server.controller.visual_reset(
                        device, int(payload.get("grid", 3))
                    )
                elif operation == "zoom":
                    if "cell" not in payload:
                        raise ValueError("Visual zoom requires 'cell'")
                    result = self.server.controller.visual_zoom(
                        device, int(payload["cell"])
                    )
                elif operation == "undo":
                    result = self.server.controller.visual_undo(device)
                else:
                    raise ValueError("Visual op must be reset, zoom, or undo")
                self._json(HTTPStatus.OK, result)
            elif parsed.path.startswith("/v1/recipes/"):
                name = parsed.path.removeprefix("/v1/recipes/").strip("/")
                self._json(
                    HTTPStatus.OK,
                    self.server.controller.run_recipe(name, payload),
                )
            elif parsed.path == "/v1/setup/ua2":
                self._json(
                    HTTPStatus.OK,
                    self.server.controller.setup_ua2(payload),
                )
            elif parsed.path == "/v1/shutdown":
                self._json(HTTPStatus.OK, {"state": "stopping"})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
            else:
                self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
        except Exception as exc:
            self._handle_error(exc)

    def log_message(self, format_string: str, *args: Any) -> None:
        return

    def _authorize(self) -> None:
        if not self.server.token:
            return
        authorization = self.headers.get("Authorization", "")
        if authorization != f"Bearer {self.server.token}":
            raise PermissionError("Missing or invalid bearer token")

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length == 0:
            return {}
        if length > 2_000_000:
            raise ValueError("Request body is too large")
        value = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError("Request body must be a JSON object")
        return value

    def _json(self, status: int, payload: dict) -> None:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _image(
        self,
        status: int,
        image: bytes,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        content_type = (
            "image/jpeg"
            if image.startswith(b"\xff\xd8")
            else "image/png"
        )
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(image)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(image)

    def _handle_error(self, exc: Exception) -> None:
        if isinstance(exc, PermissionError):
            status = HTTPStatus.UNAUTHORIZED
        elif isinstance(exc, StaleGenerationError):
            status = HTTPStatus.CONFLICT
        elif isinstance(exc, AirThumbError):
            status = HTTPStatus.BAD_REQUEST
        elif isinstance(exc, (json.JSONDecodeError, ValueError)):
            status = HTTPStatus.BAD_REQUEST
        else:
            status = HTTPStatus.INTERNAL_SERVER_ERROR
        self._json(status, {"error": type(exc).__name__, "message": str(exc)})

    @staticmethod
    def _query_value(query: dict[str, list[str]], name: str) -> str | None:
        values = query.get(name)
        return values[0] if values else None

    @staticmethod
    def _query_int(
        query: dict[str, list[str]], name: str, default: int
    ) -> int:
        values = query.get(name)
        if not values:
            return default
        try:
            return int(values[0])
        except ValueError as exc:
            raise ValueError(f"{name} must be an integer") from exc

    @staticmethod
    def _query_optional_int(
        query: dict[str, list[str]], name: str
    ) -> int | None:
        values = query.get(name)
        return int(values[0]) if values else None


def serve(
    controller: Controller,
    host: str,
    port: int,
    token: str | None = None,
) -> None:
    server = AirThumbServer((host, port), controller, token=token)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        controller.close()
