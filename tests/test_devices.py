import subprocess
import unittest
from unittest.mock import Mock, patch

from airthumb.devices import ADBDevice, _subprocess_creation_flags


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


if __name__ == "__main__":
    unittest.main()
