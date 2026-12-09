import subprocess
import unittest
from unittest.mock import Mock, patch

from airthumb.devices import (
    ADBDevice,
    WDADevice,
    _WDARequestError,
    _parse_adb_command,
    _resolve_adb_command,
    _subprocess_creation_flags,
)
from airthumb.errors import DeviceError


class ADBDeviceTests(unittest.TestCase):
    def test_windows_processes_use_create_no_window(self):
        with patch("airthumb.devices.os.name", "nt"):
            self.assertEqual(0x08000000, _subprocess_creation_flags())

    def test_non_windows_processes_have_no_creation_flags(self):
        with patch("airthumb.devices.os.name", "posix"):
            self.assertEqual(0, _subprocess_creation_flags())

    def test_adb_process_captures_streams_without_console(self):
        device = ADBDevice(
            "android",
            {
                "serial": "test-device",
                "adbPath": "adb",
            },
        )
        result = Mock(returncode=0, stdout=b"ok", stderr=b"")

        with (
            patch("airthumb.devices.subprocess.run", return_value=result) as run,
            patch("airthumb.devices.os.name", "nt"),
        ):
            output = device._process(["adb", "devices"])

        self.assertEqual(b"ok", output)
        arguments = run.call_args.kwargs
        self.assertTrue(arguments["capture_output"])
        self.assertEqual(subprocess.DEVNULL, arguments["stdin"])
        self.assertEqual(0x08000000, arguments["creationflags"])

    def test_list_adb_command_is_used_for_all_adb_operations(self):
        with patch(
            "airthumb.devices.shutil.which",
            return_value=r"C:\Program Files\nodejs\npx.cmd",
        ):
            device = ADBDevice(
                "android",
                {
                    "serial": "192.168.176.208:36203",
                    "adbCommand": ["npx", "adb-qr"],
                },
            )

        with patch.object(device, "_process", return_value=b"ok") as process:
            self.assertEqual(
                "ok",
                device._run("devices", "-l", check_adb_prefix=False),
            )
            process.assert_called_once_with(
                [
                    r"C:\Program Files\nodejs\npx.cmd",
                    "adb-qr",
                    "devices",
                    "-l",
                ]
            )

            with patch.object(device, "ensure_started"):
                device.screenshot()
            process.assert_called_with(
                [
                    r"C:\Program Files\nodejs\npx.cmd",
                    "adb-qr",
                    "-s",
                    "192.168.176.208:36203",
                    "exec-out",
                    "screencap",
                    "-p",
                ]
            )

    def test_legacy_adb_path_supports_executable_and_fixed_arguments(self):
        with patch(
            "airthumb.devices.shutil.which",
            side_effect=lambda value: (
                r"C:\Program Files\nodejs\npx.cmd"
                if value == "npx"
                else None
            ),
        ):
            command = _parse_adb_command("npx adb-qr")

        self.assertEqual(
            [r"C:\Program Files\nodejs\npx.cmd", "adb-qr"],
            command,
        )

    def test_quoted_windows_executable_keeps_spaces(self):
        with patch("airthumb.devices.shutil.which", return_value=None):
            command = _parse_adb_command(
                '"C:\\Program Files\\Android\\adb.exe" -H 127.0.0.1'
            )

        self.assertEqual(
            [
                r"C:\Program Files\Android\adb.exe",
                "-H",
                "127.0.0.1",
            ],
            command,
        )

    def test_adb_command_rejects_invalid_list_shapes(self):
        invalid_values = [[], "npx adb", [""], [1]]
        for value in invalid_values:
            with self.subTest(value=value):
                with self.assertRaises(DeviceError):
                    _resolve_adb_command({"adbCommand": value})

    def test_actual_windows_cmd_wrapper_can_run_without_console(self):
        if __import__("os").name != "nt":
            self.skipTest("Windows-specific command wrapper test")
        npx = __import__("shutil").which("npx.cmd")
        if not npx:
            self.skipTest("npx.cmd is not installed")
        device = ADBDevice(
            "android",
            {
                "serial": "test-device",
                "adbCommand": [npx, "--version"],
            },
        )

        output = device._run(check_adb_prefix=False)

        self.assertRegex(output, r"^\d+\.")

    def test_reuses_readiness_check_within_short_ttl(self):
        device = ADBDevice(
            "android",
            {
                "serial": "test-device",
                "adbPath": "adb",
                "readinessCacheTtl": 2,
            },
        )
        with (
            patch("airthumb.devices.time.monotonic", side_effect=[0, 0, 1]),
            patch.object(
                device, "_run", return_value="test-device"
            ) as run,
        ):
            device.ensure_started()
            device.ensure_started()

        run.assert_called_once_with(
            "devices", "-l", check_adb_prefix=False
        )

    def test_viewport_is_cached_until_short_ttl_expires(self):
        device = ADBDevice(
            "android",
            {
                "serial": "test-device",
                "adbPath": "adb",
                "viewportCacheTtl": 2,
            },
        )
        with (
            patch(
                "airthumb.devices.time.monotonic",
                side_effect=[0, 1, 3, 3],
            ),
            patch.object(
                device,
                "_run",
                side_effect=[
                    "Physical size: 1080x2400",
                    "Physical size: 2400x1080",
                ],
            ) as run,
        ):
            first = device.viewport()
            second = device.viewport()
            rotated = device.viewport()

        self.assertEqual((1080, 2400), first)
        self.assertIs(first, second)
        self.assertEqual((2400, 1080), rotated)
        self.assertEqual(2, run.call_count)


class WDADeviceTests(unittest.TestCase):
    def make_device(self, **config):
        return WDADevice(
            "iphone",
            {
                "baseUrl": "http://127.0.0.1:8100",
                **config,
            },
        )

    def test_existing_session_avoids_repeated_status_checks(self):
        device = self.make_device()
        device._session_id = "active"
        responses = [
            {"value": {"bundleId": "com.example"}},
            {"value": {"width": 393, "height": 852}},
            {"value": {"type": "Application"}},
        ]

        with patch.object(
            device, "_request", side_effect=responses
        ) as request:
            self.assertEqual("com.example", device.active_app())
            self.assertEqual((393, 852), device.viewport())
            device.source()

        paths = [call.args[1] for call in request.call_args_list]
        self.assertNotIn("/status", paths)
        self.assertEqual(3, len(paths))

    def test_mjpeg_screenshot_does_not_start_a_wda_session(self):
        device = self.make_device()
        device._mjpeg = Mock()
        device._mjpeg.latest_frame.return_value = b"\xff\xd8jpeg\xff\xd9"

        with patch.object(device, "ensure_started") as ensure:
            self.assertEqual(
                b"\xff\xd8jpeg\xff\xd9",
                device.screenshot(),
            )

        ensure.assert_not_called()

    def test_invalid_session_is_recreated_and_retried(self):
        device = self.make_device()
        device._session_id = "stale"
        calls = []

        def respond(method, path, body=None):
            calls.append((method, path, body))
            if path == "/session/stale/window/size":
                raise _WDARequestError(
                    404, "Session does not exist", method, path
                )
            if path == "/session":
                return {"sessionId": "fresh"}
            if path == "/session/fresh/appium/settings":
                return {"value": None}
            if path == "/session/fresh/window/size":
                return {"value": {"width": 393, "height": 852}}
            self.fail(f"Unexpected request: {method} {path}")

        with patch.object(device, "_request", side_effect=respond):
            self.assertEqual((393, 852), device.viewport())

        self.assertEqual("fresh", device.session_id)
        settings = next(
            body for method, path, body in calls if path.endswith("/settings")
        )
        self.assertEqual(20, settings["settings"]["snapshotMaxDepth"])

    def test_explicit_snapshot_depth_overrides_default(self):
        device = self.make_device(snapshotMaxDepth=25)
        with patch.object(device, "_request", return_value={}) as request:
            device._session_id = "active"
            device._apply_session_settings()

        self.assertEqual(
            25,
            request.call_args.args[2]["settings"]["snapshotMaxDepth"],
        )


if __name__ == "__main__":
    unittest.main()
