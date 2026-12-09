import subprocess
import unittest
from unittest.mock import Mock, patch

from airthumb.devices import (
    ADBDevice,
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


if __name__ == "__main__":
    unittest.main()
