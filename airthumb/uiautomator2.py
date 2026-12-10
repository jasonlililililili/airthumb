from __future__ import annotations

import base64
import http.client
import json
import threading
from typing import Any
from urllib.parse import urlsplit
from xml.etree import ElementTree

from .errors import DeviceError


class UA2RequestError(DeviceError):
    def __init__(self, status: int, message: str, method: str, path: str):
        super().__init__(
            f"UIAutomator2 {method} {path} failed ({status}): {message}"
        )
        self.status = status
        self.message = message


class UA2Client:
    """Minimal pure-stdlib HTTP client for an existing Appium UIAutomator2 server."""

    def __init__(
        self,
        base_url: str,
        timeout: float = 15.0,
        probe_timeout: float = 1.0,
    ):
        parsed = urlsplit(base_url)
        if not parsed.hostname:
            raise DeviceError(f"Invalid UIAutomator2 URL: {base_url}")
        self.base_url = base_url.rstrip("/")
        self.host = parsed.hostname
        self.port = parsed.port or (443 if parsed.scheme == "https" else 6790)
        self.secure = parsed.scheme == "https"
        self.base_path = parsed.path.rstrip("/")
        self.timeout = float(timeout)
        self.probe_timeout = float(probe_timeout)
        self._prefix: str | None = self.base_path if self.base_path else None
        self._connection: http.client.HTTPConnection | None = None
        self._session_id: str | None = None
        self._supports_current_package = True
        self._last_source_package: str | None = None
        self._lock = threading.RLock()

    @property
    def session_id(self) -> str | None:
        return self._session_id

    def probe_and_start(self) -> str:
        """Verify server readiness, create a session, and validate one hierarchy read."""
        with self._lock:
            self._probe_status()
            if not self._session_id:
                session_response = self._request(
                    "POST",
                    self._with_prefix("/session"),
                    {
                        "capabilities": {
                            "alwaysMatch": {},
                            "firstMatch": [{}],
                        }
                    },
                    timeout=max(self.probe_timeout, 5.0),
                )
                session_id = session_response.get("sessionId") or (
                    session_response.get("value") or {}
                ).get("sessionId")
                if not session_id:
                    raise DeviceError(
                        f"UIAutomator2 did not return a session id: {session_response}"
                    )
                self._session_id = str(session_id)

            # Confirm an actual hierarchy dump succeeds before enabling UA2.
            return self.source(timeout=max(self.probe_timeout, 5.0))

    def status(self, timeout: float | None = None) -> dict[str, Any]:
        return self._request(
            "GET",
            self._with_prefix("/status"),
            timeout=timeout if timeout is not None else self.probe_timeout,
        )

    def settings(self, timeout: float | None = None) -> dict[str, Any]:
        try:
            response = self._session_request(
                "GET",
                "/appium/settings",
                timeout=timeout if timeout is not None else self.probe_timeout,
            )
        except UA2RequestError as exc:
            if exc.status in {404, 405, 501}:
                return {}
            raise
        value = response.get("value")
        return value if isinstance(value, dict) else {}

    def source(self, timeout: float | None = None) -> str:
        response = self._session_request("GET", "/source", timeout=timeout)
        value = response.get("value")
        if not isinstance(value, str) or not value.strip():
            raise DeviceError("UIAutomator2 source did not return XML text")
        xml_start = value.find("<?xml")
        if xml_start == -1:
            xml_start = value.find("<hierarchy")
        if xml_start == -1:
            raise DeviceError(
                f"UIAutomator2 source returned no hierarchy XML: {value[:200]}"
            )
        xml_text = value[xml_start:]
        try:
            root = ElementTree.fromstring(xml_text)
        except ElementTree.ParseError as exc:
            raise DeviceError(
                f"UIAutomator2 returned invalid hierarchy XML: {exc}"
            ) from exc
        self._last_source_package = _extract_package_from_hierarchy(root)
        return xml_text

    def viewport(self) -> tuple[int, int] | None:
        paths = ("/window/current/size", "/window/rect", "/window/size")
        for index, path in enumerate(paths):
            try:
                response = self._session_request("GET", path)
            except UA2RequestError as exc:
                if exc.status in {404, 405, 501} and index < len(paths) - 1:
                    continue
                raise
            value = response.get("value") or {}
            width = value.get("width")
            height = value.get("height")
            if isinstance(width, (int, float)) and isinstance(height, (int, float)):
                return int(width), int(height)
        return None

    def active_app(self) -> str | None:
        if self._last_source_package:
            return self._last_source_package
        if not self._supports_current_package:
            return None
        try:
            response = self._session_request(
                "GET", "/appium/device/current_package"
            )
        except UA2RequestError as exc:
            if exc.status in {404, 405, 501}:
                self._supports_current_package = False
                return None
            raise
        value = response.get("value")
        if isinstance(value, str) and value.strip():
            return value.strip()
        return None

    def screenshot(self) -> bytes:
        response = self._session_request("GET", "/screenshot")
        encoded = response.get("value")
        if not isinstance(encoded, str) or not encoded:
            raise DeviceError(
                "UIAutomator2 screenshot response did not contain base64 data"
            )
        try:
            return base64.b64decode(encoded)
        except ValueError as exc:
            raise DeviceError(
                "UIAutomator2 returned invalid base64 screenshot data"
            ) from exc

    def tap(self, x: int, y: int) -> None:
        self._session_request(
            "POST",
            "/actions",
            {
                "actions": [
                    {
                        "type": "pointer",
                        "id": "finger1",
                        "parameters": {"pointerType": "touch"},
                        "actions": [
                            {"type": "pointerMove", "duration": 0, "x": int(x), "y": int(y)},
                            {"type": "pointerDown", "button": 0},
                            {"type": "pause", "duration": 40},
                            {"type": "pointerUp", "button": 0},
                        ],
                    }
                ]
            },
        )

    def swipe(
        self,
        start: tuple[int, int],
        end: tuple[int, int],
        duration_ms: int = 250,
    ) -> None:
        self._session_request(
            "POST",
            "/actions",
            {
                "actions": [
                    {
                        "type": "pointer",
                        "id": "finger1",
                        "parameters": {"pointerType": "touch"},
                        "actions": [
                            {
                                "type": "pointerMove",
                                "duration": 0,
                                "x": int(start[0]),
                                "y": int(start[1]),
                            },
                            {"type": "pointerDown", "button": 0},
                            {
                                "type": "pointerMove",
                                "duration": int(duration_ms),
                                "x": int(end[0]),
                                "y": int(end[1]),
                            },
                            {"type": "pointerUp", "button": 0},
                        ],
                    }
                ]
            },
        )

    def press_keycode(self, keycode: int) -> None:
        self._session_request(
            "POST",
            "/appium/device/press_keycode",
            {"keycode": int(keycode)},
        )

    def close(self) -> None:
        with self._lock:
            if self._session_id:
                try:
                    self._request(
                        "DELETE",
                        self._with_prefix(f"/session/{self._session_id}"),
                        timeout=min(self.timeout, 3.0),
                    )
                except DeviceError:
                    pass
                self._session_id = None
            self._disconnect()

    def _probe_status(self) -> dict[str, Any]:
        candidates = (
            [self._prefix]
            if self._prefix is not None
            else ["/wd/hub", ""]
        )
        last_error: DeviceError | None = None
        for prefix in candidates:
            try:
                response = self._request(
                    "GET",
                    f"{prefix}/status",
                    timeout=self.probe_timeout,
                )
            except UA2RequestError as exc:
                last_error = exc
                if exc.status == 404:
                    continue
                raise
            except DeviceError as exc:
                last_error = exc
                raise

            value = response.get("value")
            if isinstance(value, dict) and value.get("ready") is False:
                raise DeviceError(
                    f"UIAutomator2 server is not ready: {value.get('message') or value}"
                )
            self._prefix = prefix
            return response

        raise last_error or DeviceError("UIAutomator2 /status probe failed")

    def _with_prefix(self, path: str) -> str:
        prefix = self._prefix if self._prefix is not None else "/wd/hub"
        return f"{prefix}{path}"

    def _session_request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        if not self._session_id:
            raise DeviceError("UIAutomator2 session is not active")
        return self._request(
            method,
            self._with_prefix(f"/session/{self._session_id}{path}"),
            body,
            timeout=timeout,
        )

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            encoded_body = (
                json.dumps(body, ensure_ascii=False).encode("utf-8")
                if body is not None
                else None
            )
            headers = (
                {"Content-Type": "application/json"}
                if body is not None
                else {}
            )
            effective_timeout = (
                float(timeout) if timeout is not None else self.timeout
            )
            for attempt in range(2):
                connection = self._connection_or_new(effective_timeout)
                try:
                    connection.timeout = effective_timeout
                    if connection.sock is not None:
                        connection.sock.settimeout(effective_timeout)
                    connection.request(
                        method, path, body=encoded_body, headers=headers
                    )
                    response = connection.getresponse()
                    payload = response.read()
                    decoded = json.loads(payload.decode("utf-8") or "{}")
                    if response.status >= 400:
                        value = decoded.get("value") or {}
                        message = (
                            value.get("message")
                            if isinstance(value, dict)
                            else str(value)
                        )
                        raise UA2RequestError(
                            response.status, str(message), method, path
                        )
                    return decoded
                except DeviceError:
                    raise
                except (
                    OSError,
                    http.client.HTTPException,
                    json.JSONDecodeError,
                ) as exc:
                    self._disconnect()
                    if attempt == 1:
                        raise DeviceError(
                            f"UIAutomator2 request failed for {method} {path}: {exc}"
                        ) from exc
            raise DeviceError(
                f"UIAutomator2 request failed for {method} {path}"
            )

    def _connection_or_new(
        self, timeout: float
    ) -> http.client.HTTPConnection:
        if self._connection is None:
            connection_type = (
                http.client.HTTPSConnection
                if self.secure
                else http.client.HTTPConnection
            )
            self._connection = connection_type(
                self.host, self.port, timeout=timeout
            )
        return self._connection

    def _disconnect(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None


def _extract_package_from_hierarchy(root: ElementTree.Element) -> str | None:
    for node in root.iter():
        if node.tag == "hierarchy":
            continue
        package = (node.attrib.get("package") or "").strip()
        if package and package != "com.android.systemui":
            return package
    for node in root.iter():
        package = (node.attrib.get("package") or "").strip()
        if package:
            return package
    return None
