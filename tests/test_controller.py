import unittest
from unittest.mock import patch

from airthumb.controller import Controller
from airthumb.devices import DeviceAdapter
from airthumb.errors import StaleGenerationError


class FakeDevice(DeviceAdapter):
    platform = "ios"

    def __init__(self, name, config):
        super().__init__(name, config)
        self.taps = []
        self.text = []

    def ensure_started(self):
        return None

    def status(self):
        return {"state": "ready"}

    def source(self):
        return {
            "value": {
                "type": "Application",
                "label": "",
                "frame": "{{0, 0}, {393, 852}}",
                "isVisible": "1",
                "children": [
                    {
                        "type": "Button",
                        "label": "Continue",
                        "frame": "{{100, 200}, {100, 50}}",
                        "isVisible": "1",
                        "isEnabled": "1",
                    },
                    {
                        "type": "TextField",
                        "label": "Amount",
                        "value": "0",
                        "frame": "{{100, 300}, {200, 50}}",
                        "isVisible": "1",
                        "isEnabled": "1",
                    },
                ],
            }
        }

    def active_app(self):
        return "test.app"

    def viewport(self):
        return 393, 852

    def screenshot(self):
        return b"png"

    def tap(self, x, y):
        self.taps.append((x, y))

    def type_into(self, element, text):
        self.text.append((element.index, text))

    def clear_and_type(self, element, text):
        self.text.append((element.index, text))

    def swipe(self, start, end):
        return None

    def home(self):
        return None

    def back(self):
        return None

    def launch(self, bundle_or_package):
        return None


class ControllerTests(unittest.TestCase):
    def setUp(self):
        config = {
            "defaultDevice": "test",
            "devices": {"test": {"type": "fake"}},
            "maxElements": 100,
        }
        with patch("airthumb.controller.create_device", side_effect=FakeDevice):
            self.controller = Controller(config)
        self.device = self.controller._devices["test"]

    def test_action_uses_cached_numbered_coordinate(self):
        observation = self.controller.observe()
        continue_button = next(
            element for element in observation.elements if element.text == "Continue"
        )

        self.controller.perform_actions(
            {
                "generation": observation.generation,
                "actions": [{"op": "tap", "id": continue_button.index}],
                "refresh": False,
            }
        )

        self.assertEqual([(150, 225)], self.device.taps)

    def test_direct_point_tap_does_not_require_ui_tree_observation(self):
        self.controller.perform_actions(
            {
                "actions": [{"op": "tap", "point": [196, 426]}],
                "refresh": False,
            }
        )

        self.assertEqual([(196, 426)], self.device.taps)
        self.assertNotIn("test", self.controller._observations)

    def test_visual_grid_zoom_maps_cell_to_viewport_point(self):
        self.controller.visual_reset("test", 3)
        self.controller.visual_zoom("test", 5)

        self.controller.perform_actions(
            {
                "actions": [{"op": "tap", "visualCell": 5}],
                "refresh": False,
            }
        )

        self.assertEqual([(196, 426)], self.device.taps)
        state = self.controller.visual_state("test")
        self.assertEqual(1, state["depth"])
        self.assertEqual(1, state["historyDepth"])

    def test_stale_generation_is_rejected(self):
        observation = self.controller.observe()

        with self.assertRaises(StaleGenerationError):
            self.controller.perform_actions(
                {
                    "generation": observation.generation - 1,
                    "actions": [{"op": "tap", "id": 1}],
                }
            )

    def test_replace_uses_field_without_new_source_dump(self):
        observation = self.controller.observe()
        amount = next(
            element for element in observation.elements if element.text == "Amount"
        )

        self.controller.perform_actions(
            {
                "generation": observation.generation,
                "actions": [
                    {"op": "replace", "id": amount.index, "text": "120"}
                ],
                "refresh": False,
            }
        )

        self.assertEqual([(amount.index, "120")], self.device.text)

    def test_batch_wait_reuses_matching_observation_for_final_refresh(self):
        with patch.object(
            self.controller, "observe", wraps=self.controller.observe
        ) as observe:
            result = self.controller.perform_actions(
                {
                    "actions": [
                        {"op": "wait", "contains": "Continue", "timeoutMs": 100}
                    ]
                }
            )

        self.assertEqual(1, observe.call_count)
        self.assertIsNotNone(result["observation"])

    def test_recipe_without_explicit_refresh_observes_only_at_end(self):
        recipe = {
            "steps": [
                {"op": "home"},
                {"op": "back"},
            ]
        }
        with (
            patch("airthumb.controller.load_recipe", return_value=recipe),
            patch.object(
                self.controller, "observe", wraps=self.controller.observe
            ) as observe,
        ):
            result = self.controller.run_recipe("two-steps", {})

        self.assertEqual(1, observe.call_count)
        self.assertIsNotNone(result["observation"])
        self.assertTrue(
            all(step["observation"] is None for step in result["results"])
        )

    def test_recipe_refresh_false_does_not_refresh_after_actions(self):
        recipe = {"steps": [{"op": "home", "refresh": True}]}
        with (
            patch("airthumb.controller.load_recipe", return_value=recipe),
            patch.object(
                self.controller, "observe", wraps=self.controller.observe
            ) as observe,
        ):
            result = self.controller.run_recipe(
                "no-refresh", {"refresh": False}
            )

        self.assertEqual(0, observe.call_count)
        self.assertNotIn("observation", result)


if __name__ == "__main__":
    unittest.main()
