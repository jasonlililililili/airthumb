import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from airthumb.errors import PolicyError
from airthumb.recipes import enforce_action_policy, list_recipes, load_recipe


class RecipeTests(unittest.TestCase):
    def test_payment_action_requires_human_approval(self):
        step = {
            "op": "tap",
            "selector": "用Apple Pay付款",
            "risk": "payment",
        }

        with self.assertRaises(PolicyError):
            enforce_action_policy(step, approved=False)

        enforce_action_policy(step, approved=True)

    def test_payment_label_is_guarded_even_without_explicit_risk(self):
        with self.assertRaises(PolicyError):
            enforce_action_policy(
                {"op": "tap", "selector": "Pay now"},
                approved=False,
            )

    def test_loads_recipe_from_flat_directory(self):
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir)
            (path / "home.json").write_text(
                '{"steps": [{"op": "home"}]}',
                encoding="utf-8",
            )

            self.assertEqual(["home"], list_recipes(path))
            self.assertEqual("home", load_recipe(path, "home")["steps"][0]["op"])


if __name__ == "__main__":
    unittest.main()
