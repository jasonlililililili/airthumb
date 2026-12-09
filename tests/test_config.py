import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from airthumb.config import (
    ConfigNotFoundError,
    create_user_config,
    resolve_config_path,
)


class ConfigDiscoveryTests(unittest.TestCase):
    def test_explicit_config_has_highest_priority(self):
        with TemporaryDirectory() as temp_dir:
            explicit = Path(temp_dir) / "custom.json"
            explicit.write_text("{}", encoding="utf-8")

            with patch.dict(os.environ, {"AIRTHUMB_CONFIG": "missing.json"}):
                resolved = resolve_config_path(explicit)

            self.assertEqual(explicit.resolve(), resolved)

    def test_environment_config_is_used_outside_project_directory(self):
        with TemporaryDirectory() as temp_dir:
            config = Path(temp_dir) / "global.json"
            config.write_text("{}", encoding="utf-8")

            with patch.dict(
                os.environ,
                {"AIRTHUMB_CONFIG": str(config)},
            ):
                resolved = resolve_config_path()

            self.assertEqual(config.resolve(), resolved)

    def test_user_config_is_fallback_after_current_directory(self):
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            user_config = Path(temp_dir) / "user" / "airthumb.json"
            workspace.mkdir()
            user_config.parent.mkdir()
            user_config.write_text("{}", encoding="utf-8")

            with (
                patch("airthumb.config.Path.cwd", return_value=workspace),
                patch(
                    "airthumb.config.user_config_path",
                    return_value=user_config,
                ),
                patch.dict(os.environ, {}, clear=True),
            ):
                resolved = resolve_config_path()

            self.assertEqual(user_config.resolve(), resolved)

    def test_missing_config_explains_search_order(self):
        with TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            user_config = Path(temp_dir) / "user" / "airthumb.json"

            with (
                patch("airthumb.config.Path.cwd", return_value=workspace),
                patch(
                    "airthumb.config.user_config_path",
                    return_value=user_config,
                ),
                patch.dict(os.environ, {}, clear=True),
            ):
                with self.assertRaises(ConfigNotFoundError) as context:
                    resolve_config_path()

            self.assertIn("AIRTHUMB_CONFIG", str(context.exception))
            self.assertIn("init-config", str(context.exception))

    def test_init_config_copies_to_user_location(self):
        with TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "airthumb.json"
            target = Path(temp_dir) / "profile" / "airthumb.json"
            source.write_text(
                json.dumps(
                    {
                        "defaultDevice": "iphone",
                        "recipeDirectory": "recipes",
                    }
                ),
                encoding="utf-8",
            )
            recipe_directory = Path(temp_dir) / "recipes"
            recipe_directory.mkdir()
            (recipe_directory / "home.json").write_text("{}", encoding="utf-8")

            with patch(
                "airthumb.config.user_config_path",
                return_value=target,
            ):
                created = create_user_config(source)

            self.assertEqual(target, created)
            self.assertEqual(
                {
                    "defaultDevice": "iphone",
                    "recipeDirectory": "recipes",
                },
                json.loads(target.read_text(encoding="utf-8")),
            )
            self.assertTrue(
                (target.parent / "recipes" / "home.json").is_file()
            )


if __name__ == "__main__":
    unittest.main()
