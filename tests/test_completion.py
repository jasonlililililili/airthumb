import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from airthumb.completion import (
    POWERSHELL_MARKER_END,
    POWERSHELL_MARKER_START,
    completion_candidates,
    install_powershell_completion,
    powershell_completion_script,
    uninstall_powershell_completion,
)


class CompletionTests(unittest.TestCase):
    def test_suggests_commands(self):
        values = {
            item["value"]
            for item in completion_candidates("airthumb vis")
        }

        self.assertIn("visual-state", values)
        self.assertIn("visual-zoom", values)
        self.assertNotIn("observe", values)

    def test_suggests_api_operations_and_types(self):
        values = {
            item["value"]
            for item in completion_candidates(
                "airthumb api-help Obs",
                "Obs",
            )
        }

        self.assertIn("Observation", values)

    def test_suggests_grid_and_swipe_values(self):
        grids = {
            item["value"]
            for item in completion_candidates(
                "airthumb visual-reset --grid 4",
                "4",
            )
        }
        swipes = {
            item["value"]
            for item in completion_candidates(
                "airthumb swipe do",
                "do",
            )
        }

        self.assertEqual({"4"}, grids)
        self.assertEqual({"down"}, swipes)

    def test_supports_python_module_form(self):
        values = {
            item["value"]
            for item in completion_candidates(
                "python -m airthumb sta",
                "sta",
            )
        }

        self.assertIn("status", values)

    def test_completion_script_registers_native_commands(self):
        script = powershell_completion_script()

        self.assertIn("Register-ArgumentCompleter -Native", script)
        self.assertIn("_completion-data", script)
        self.assertIn("--lines", script)
        self.assertIn("--word=$wordToComplete", script)
        self.assertIn("-CommandName airthumb, airthumb.exe", script)

    def test_installs_and_uninstalls_profile_block(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            profile = root / "Microsoft.PowerShell_profile.ps1"
            profile.write_text(
                "Write-Host 'existing profile'\n",
                encoding="utf-8",
            )

            result = install_powershell_completion(profile)
            installed = profile.read_text(encoding="utf-8")
            result_again = install_powershell_completion(profile)

            self.assertEqual("embedded", result["mode"])
            self.assertEqual(1, installed.count(POWERSHELL_MARKER_START))
            self.assertIn(
                "Register-ArgumentCompleter -Native",
                installed,
            )
            self.assertIn(
                POWERSHELL_MARKER_START,
                profile.read_text(encoding="utf-8"),
            )
            self.assertEqual(result, result_again)

            state = uninstall_powershell_completion(profile)
            removed = profile.read_text(encoding="utf-8")

            self.assertEqual("removed", state["state"])
            self.assertNotIn(POWERSHELL_MARKER_START, removed)
            self.assertNotIn(POWERSHELL_MARKER_END, removed)
            self.assertIn("existing profile", removed)

    def test_preserves_utf16_powershell_profile_encoding(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            profile = root / "Microsoft.PowerShell_profile.ps1"
            original = "Write-Host '中文 profile'\n"
            profile.write_bytes(original.encode("utf-16"))

            install_powershell_completion(profile)

            installed = profile.read_bytes()
            self.assertTrue(installed.startswith(b"\xff\xfe"))
            self.assertIn("中文 profile", installed.decode("utf-16"))
            self.assertIn(
                POWERSHELL_MARKER_START,
                installed.decode("utf-16"),
            )

            uninstall_powershell_completion(profile)
            remaining = profile.read_bytes()
            self.assertTrue(remaining.startswith(b"\xff\xfe"))
            self.assertEqual(
                original.rstrip() + "\n",
                remaining.decode("utf-16").lstrip("\ufeff"),
            )


if __name__ == "__main__":
    unittest.main()
