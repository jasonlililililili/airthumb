import errno
import unittest
import urllib.error

from airthumb.daemon import is_connection_refused


class FakeWindowsConnectionError(OSError):
    def __init__(self):
        super().__init__("No connection could be made")
        self.winerror = 10061


class DaemonTests(unittest.TestCase):
    def test_detects_standard_connection_refused(self):
        error = urllib.error.URLError(
            ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")
        )

        self.assertTrue(is_connection_refused(error))

    def test_detects_windows_error_10061(self):
        self.assertTrue(is_connection_refused(urllib.error.URLError(
            FakeWindowsConnectionError()
        )))

    def test_does_not_treat_timeout_as_refusal(self):
        self.assertFalse(is_connection_refused(urllib.error.URLError(TimeoutError())))


if __name__ == "__main__":
    unittest.main()
