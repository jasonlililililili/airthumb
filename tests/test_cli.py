import argparse
import subprocess
import sys
import unittest
from unittest.mock import patch

from airthumb.cli import _run_command


class CLITests(unittest.TestCase):
    def test_action_no_refresh_is_forwarded(self):
        arguments = argparse.Namespace(
            command="tap",
            device="iphone",
            element=3,
            refresh=False,
        )
        with patch("airthumb.cli._request", return_value={}) as request:
            _run_command("http://127.0.0.1:18100", None, arguments)

        self.assertFalse(request.call_args.args[4]["refresh"])

    def test_setup_ua2_forwards_explicit_authorization(self):
        arguments = argparse.Namespace(
            command="setup-ua2",
            device="android",
            version="v10.6.6",
            server_apk=None,
            test_apk=None,
            start_only=True,
            timeout_sec=20.0,
        )
        with patch("airthumb.cli._request", return_value={"state": "ready"}) as request:
            _run_command("http://127.0.0.1:18100", None, arguments)

        self.assertEqual("/v1/setup/ua2", request.call_args.args[3])
        payload = request.call_args.args[4]
        self.assertTrue(payload["authorize"])
        self.assertTrue(payload["startOnly"])
        self.assertEqual("v10.6.6", payload["version"])
        self.assertGreaterEqual(request.call_args.kwargs["timeout"], 180.0)

    def test_pure_client_import_does_not_load_server_or_pillow(self):
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import sys, airthumb.cli; "
                    "print('airthumb.controller' in sys.modules, "
                    "'airthumb.server' in sys.modules, "
                    "'PIL' in sys.modules)"
                ),
            ],
            check=True,
            capture_output=True,
            text=True,
        )

        self.assertEqual("False False False", result.stdout.strip())


if __name__ == "__main__":
    unittest.main()
