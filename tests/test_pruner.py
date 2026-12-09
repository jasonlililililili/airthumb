import unittest

from airthumb.pruner import prune_source, screen_key


class PrunerTests(unittest.TestCase):
    def test_prunes_wda_tree_and_numbers_actionable_elements(self):
        source = {
            "value": {
                "type": "Application",
                "frame": "{{0, 0}, {393, 852}}",
                "isVisible": "1",
                "children": [
                    {
                        "type": "Button",
                        "label": "Add",
                        "frame": "{{570, 900}, {120, 60}}",
                        "isVisible": "1",
                        "isEnabled": "1",
                    },
                    {
                        "type": "Other",
                        "label": "Top container",
                        "frame": "{{0, 0}, {393, 852}}",
                        "isVisible": "1",
                    },
                    {
                        "type": "Icon",
                        "label": "Octopus",
                        "frame": "{{25, 100}, {60, 60}}",
                        "isVisible": "1",
                        "isEnabled": "1",
                    },
                    {
                        "type": "Button",
                        "label": "Hidden",
                        "frame": "{{10, 10}, {100, 50}}",
                        "isVisible": "0",
                    },
                ],
            }
        }

        elements = prune_source(source, "ios", (393, 852), max_elements=100)

        self.assertEqual(["Octopus"], [element.text for element in elements])
        self.assertEqual(1, elements[0].index)
        self.assertTrue(elements[0].actionable)
        self.assertEqual((55, 130), elements[0].center)

    def test_prunes_android_xml(self):
        source = """<?xml version="1.0"?>
<hierarchy rotation="0">
  <node class="android.widget.FrameLayout" enabled="true"
        visible-to-user="true" bounds="[0,0][1080,2400]">
    <node class="android.widget.Button" text="Continue" enabled="true"
          clickable="true" visible-to-user="true" content-desc=""
          resource-id="com.example:id/continue"
          bounds="[100,1800][980,1940]" />
    <node class="android.widget.TextView" text="Ready" enabled="true"
          clickable="false" visible-to-user="true" content-desc=""
          resource-id="" bounds="[100,100][300,160]" />
  </node>
</hierarchy>"""

        elements = prune_source(source, "android", (1080, 2400))

        self.assertEqual(["Ready", "Continue"], [element.text for element in elements])
        self.assertTrue(elements[1].actionable)
        self.assertEqual("com.example:id/continue", elements[1].resource_id)

    def test_prunes_ua2_class_tag_android_xml(self):
        source = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy index="0" class="hierarchy" rotation="0" width="1080" height="2340">
  <android.widget.FrameLayout index="0" package="com.example.app"
        class="android.widget.FrameLayout" text="" enabled="true"
        displayed="true" bounds="[0,0][1080,2340]">
    <android.widget.TextView index="0" package="com.example.app"
          class="android.widget.TextView" text="OneDrive" content-desc="OneDrive"
          resource-id="com.example:id/icon" clickable="true" enabled="true"
          displayed="true" bounds="[100,200][300,400]" />
    <android.widget.Button index="1" package="com.example.app"
          class="android.widget.Button" text="Hidden" enabled="true"
          clickable="true" displayed="false" bounds="[100,500][300,600]" />
  </android.widget.FrameLayout>
</hierarchy>"""

        elements = prune_source(source, "android", (1080, 2340))

        self.assertEqual(["OneDrive"], [element.text for element in elements])
        self.assertEqual("TextView", elements[0].role)
        self.assertTrue(elements[0].actionable)

    def test_screen_key_changes_when_visible_content_changes(self):
        source = {
            "value": {
                "type": "Application",
                "frame": "{{0, 0}, {393, 852}}",
                "children": [
                    {
                        "type": "Button",
                        "label": "Add",
                        "frame": "{{20, 100}, {100, 50}}",
                        "isVisible": "1",
                        "isEnabled": "1",
                    }
                ],
            }
        }
        first = prune_source(source, "ios", (393, 852))
        source["value"]["children"][0]["label"] = "Done"
        second = prune_source(source, "ios", (393, 852))

        self.assertNotEqual(screen_key("app", first), screen_key("app", second))


if __name__ == "__main__":
    unittest.main()
