import base64
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from airthumb.adb_client import ADBTransportError
from airthumb.controller import Controller
from airthumb.devices import ADBDevice
from airthumb.errors import DeviceError, PolicyError


SAMPLE_XML = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<hierarchy rotation="0">'
    '<node index="0" text="Pay" resource-id="com.example:id/pay" '
    'class="android.widget.Button" content-desc="" clickable="true" '
    'enabled="true" visible-to-user="true" bounds="[10,20][210,120]" />'
    "</hierarchy>"
)
EMPTY_XML = '<?xml version="1.0" encoding="UTF-8"?><hierarchy rotation="0"></hierarchy>'


class _FakeUA2Server:
    def __init__(self, *, prefix="/wd/hub", xml=SAMPLE_XML):
        self.prefix = prefix
        self.xml = xml
        self.fail_source = False
        self.fail_status = False
        self.calls: list[tuple[str, str]] = []
        self.session_counter = 0

        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def _send(self, code: int, payload: dict):
                body = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                outer.calls.append(("GET", self.path))
                if self.path == f"{outer.prefix}/status":
                    if outer.fail_status:
                        self._send(500, {"value": {"message": "not ready"}})
                    else:
                        self._send(200, {"value": {"ready": True}})
                    return
                if self.path.endswith("/source"):
                    if outer.fail_source:
                        self._send(500, {"value": {"message": "dump crashed"}})
                    else:
                        self._send(200, {"value": outer.xml})
                    return
                if self.path.endswith("/window/current/size") or self.path.endswith("/window/rect"):
                    self._send(200, {"value": {"width": 1080, "height": 2340}})
                    return
                if self.path.endswith("/appium/device/current_package"):
                    self._send(200, {"value": "com.example.app"})
                    return
                if self.path.endswith("/appium/settings"):
                    self._send(
                        200,
                        {"value": getattr(outer, "settings_value", {})},
                    )
                    return
                if self.path.endswith("/screenshot"):
                    self._send(
                        200,
                        {"value": base64.b64encode(b"\x89PNGfake").decode("ascii")},
                    )
                    return
                self._send(404, {"value": {"message": "not found"}})

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                if length:
                    self.rfile.read(length)
                outer.calls.append(("POST", self.path))
                if self.path == f"{outer.prefix}/session":
                    outer.session_counter += 1
                    self._send(
                        200,
                        {"value": {"sessionId": f"sess-{outer.session_counter}"}},
                    )
                    return
                if self.path.endswith("/actions") or self.path.endswith("/press_keycode"):
                    self._send(200, {"value": None})
                    return
                self._send(404, {"value": {"message": "not found"}})

            def do_DELETE(self):
                outer.calls.append(("DELETE", self.path))
                self._send(200, {"value": None})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )

    def start(self):
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


class AndroidUA2IntegrationTests(unittest.TestCase):
    def test_auto_mode_upgrades_to_ua2_and_reuses_handshake_source(self):
        server = _FakeUA2Server()
        server.start()
        try:
            device = ADBDevice(
                "android",
                {
                    "serial": "SER",
                    "adbPath": "adb",
                    "adbTransport": "subprocess",
                    "backend": "auto",
                    "uiautomator2Url": server.url,
                },
            )
            with patch.object(device, "ensure_started"):
                xml = device.source()
                self.assertIn("Pay", xml)
                self.assertEqual("uiautomator2", device.backend_name)
                self.assertEqual((1080, 2340), device.viewport())
                self.assertEqual("com.example.app", device.active_app())
                self.assertEqual(b"\x89PNGfake", device.screenshot())
                device.tap(50, 60)
                device.home()
                device.close()
        finally:
            server.close()

        source_calls = [p for m, p in server.calls if m == "GET" and p.endswith("/source")]
        self.assertEqual(1, len(source_calls))

    def test_auto_mode_falls_back_once_on_runtime_failure_and_respects_cooldown(self):
        server = _FakeUA2Server()
        server.start()
        now = [100.0]
        try:
            device = ADBDevice(
                "android",
                {
                    "serial": "SER",
                    "adbPath": "adb",
                    "adbTransport": "subprocess",
                    "backend": "auto",
                    "uiautomator2Url": server.url,
                    "uiautomator2RetryCooldown": 45.0,
                },
            )
            with (
                patch("airthumb.devices.time.monotonic", side_effect=lambda: now[0]),
                patch.object(device, "ensure_started"),
                patch.object(device, "adb_source", return_value=SAMPLE_XML) as adb_src,
            ):
                device.source()
                self.assertEqual("uiautomator2", device.backend_name)

                # Trigger runtime failure: should do one bounded fallback to ADB and enter cooldown.
                server.fail_source = True
                xml = device.source()
                self.assertIn("Pay", xml)
                self.assertEqual("adb", device.backend_name)
                self.assertEqual(1, adb_src.call_count)

                # Still inside 45s cooldown: should stay on ADB without probing UA2 again.
                calls_before = len(server.calls)
                now[0] = 120.0
                device.source()
                self.assertEqual(calls_before, len(server.calls))
                self.assertEqual(2, adb_src.call_count)

                # Cooldown expired and UA2 recovered: should re-probe and upgrade back.
                server.fail_source = False
                now[0] = 150.0
                device.source()
                self.assertEqual("uiautomator2", device.backend_name)
                device.close()
        finally:
            server.close()

    def test_forced_uiautomator2_mode_raises_instead_of_fallback(self):
        server = _FakeUA2Server()
        server.fail_status = True
        server.start()
        try:
            device = ADBDevice(
                "android",
                {
                    "serial": "SER",
                    "adbPath": "adb",
                    "adbTransport": "subprocess",
                    "backend": "uiautomator2",
                    "uiautomator2Url": server.url,
                },
            )
            with patch.object(device, "ensure_started"):
                with self.assertRaises(DeviceError):
                    device.source()
        finally:
            server.close()

    def test_empty_ua2_tree_compares_once_with_adb_and_records_warning_only_when_adb_has_elements(self):
        server = _FakeUA2Server(xml=EMPTY_XML)
        server.start()
        try:
            controller = Controller(
                {
                    "defaultDevice": "android",
                    "devices": {
                        "android": {
                            "type": "adb",
                            "serial": "SER",
                            "adbPath": "adb",
                            "adbTransport": "subprocess",
                            "backend": "auto",
                            "uiautomator2Url": server.url,
                        }
                    },
                }
            )
            device = controller._devices["android"]

            # Case 1: Both UA2 and ADB return empty -> UA2 remains healthy, no warning.
            with (
                patch.object(device, "ensure_started"),
                patch.object(device, "_adb_viewport", return_value=(1080, 2340)),
                patch.object(device, "adb_source", return_value=EMPTY_XML),
            ):
                obs1 = controller.observe("android")
                self.assertEqual([], obs1.elements)
                self.assertEqual("uiautomator2", obs1.backend)
                self.assertIsNone(device._ua2_compatibility_warning)

            # Case 2: UA2 returns empty while ADB has an element -> use ADB result + record warning.
            with (
                patch.object(device, "ensure_started"),
                patch.object(device, "_adb_viewport", return_value=(1080, 2340)),
                patch.object(device, "adb_source", return_value=SAMPLE_XML),
            ):
                obs2 = controller.observe("android")
                self.assertEqual(1, len(obs2.elements))
                self.assertEqual("adb", obs2.backend)
                self.assertIsNotNone(device._ua2_compatibility_warning)

            controller.close()
        finally:
            server.close()

    def test_adb_tcp_transport_error_falls_back_to_subprocess_in_auto_mode(self):
        device = ADBDevice(
            "android",
            {
                "serial": "SER",
                "adbPath": "adb",
                "adbTransport": "auto",
                "backend": "adb",
            },
        )
        self.assertIsNotNone(device._adb_host)
        with (
            patch.object(
                device._adb_host,
                "devices",
                side_effect=ADBTransportError("refused"),
            ),
            patch.object(
                device,
                "_process",
                return_value=b"SER device\n",
            ) as proc,
        ):
            device.ensure_started()

        proc.assert_called_once()
        self.assertEqual("subprocess", device._last_adb_transport)

    def test_setup_ua2_requires_explicit_authorization(self):
        controller = Controller(
            {
                "defaultDevice": "android",
                "devices": {
                    "android": {
                        "type": "adb",
                        "serial": "SER",
                        "adbPath": "adb",
                        "adbTransport": "subprocess",
                    }
                },
            }
        )
        with self.assertRaises(PolicyError):
            controller.setup_ua2({"device": "android"})

    def test_setup_ua2_start_only_connects_and_reports_ready(self):
        server = _FakeUA2Server()
        server.start()
        try:
            controller = Controller(
                {
                    "defaultDevice": "android",
                    "devices": {
                        "android": {
                            "type": "adb",
                            "serial": "SER",
                            "adbPath": "adb",
                            "adbTransport": "subprocess",
                            "backend": "auto",
                            "uiautomator2Url": server.url,
                        }
                    },
                }
            )
            device = controller._devices["android"]
            with (
                patch.object(device, "ensure_started"),
                patch.object(
                    device,
                    "list_packages",
                    return_value={
                        "io.appium.uiautomator2.server",
                        "io.appium.uiautomator2.server.test",
                    },
                ),
                patch.object(device, "start_ua2_server") as start_srv,
            ):
                result = controller.setup_ua2(
                    {"device": "android", "authorize": True, "startOnly": True}
                )

            start_srv.assert_called_once()
            self.assertEqual("ready", result["state"])
            self.assertEqual("uiautomator2", result["backend"])
            self.assertFalse(result["installed"])
            self.assertTrue(result["started"])
            self.assertTrue(result["sessionId"])
            controller.close()
        finally:
            server.close()

    def test_ua2_discovers_mjpeg_port_from_settings_and_serves_cached_frame(self):
        server = _FakeUA2Server()
        server.settings_value = {"mjpegServerPort": 7810}
        server.start()
        try:
            device = ADBDevice(
                "android",
                {
                    "serial": "SER",
                    "adbPath": "adb",
                    "adbTransport": "subprocess",
                    "backend": "auto",
                    "uiautomator2Url": server.url,
                },
            )
            fake_stream = unittest.mock.Mock()
            fake_stream.latest_frame.return_value = b"\xff\xd8android-mjpeg\xff\xd9"
            fake_stream.status.return_value = unittest.mock.Mock(
                connected=True, frames=12, age_ms=15
            )
            with (
                patch.object(device, "ensure_started"),
                patch.object(
                    device, "_forward_device_port", return_value="54321"
                ) as forward_port,
                patch.object(device, "_remove_forward") as remove_forward,
                patch(
                    "airthumb.devices.MJPEGStream", return_value=fake_stream
                ) as mjpeg_cls,
            ):
                device.source()
                forward_port.assert_called_once_with(7810)
                mjpeg_cls.assert_called_once_with("http://127.0.0.1:54321")
                fake_stream.start.assert_called_once()

                frame = device.screenshot()
                self.assertEqual(b"\xff\xd8android-mjpeg\xff\xd9", frame)

                with patch.object(device, "_run", return_value=""):
                    status = device.status()
                self.assertEqual(
                    {
                        "connected": True,
                        "frames": 12,
                        "ageMs": 15,
                        "devicePort": 7810,
                    },
                    status["airthumb"]["mjpeg"],
                )

                device.close()
                fake_stream.close.assert_called_once()
                remove_forward.assert_called_once_with("tcp:54321")
        finally:
            server.close()

    def test_mjpeg_disabled_skips_auto_discovery(self):
        server = _FakeUA2Server()
        server.settings_value = {"mjpegServerPort": 7810}
        server.start()
        try:
            device = ADBDevice(
                "android",
                {
                    "serial": "SER",
                    "adbPath": "adb",
                    "adbTransport": "subprocess",
                    "backend": "auto",
                    "uiautomator2Url": server.url,
                    "mjpegEnabled": False,
                },
            )
            with (
                patch.object(device, "ensure_started"),
                patch.object(device, "_forward_device_port") as forward_port,
            ):
                device.source()
                forward_port.assert_not_called()
                device.close()
        finally:
            server.close()


if __name__ == "__main__":
    unittest.main()
