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
