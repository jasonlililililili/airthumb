import unittest
from io import BytesIO

from PIL import Image

from airthumb.errors import DeviceError
from airthumb.visual import VisualState, cell_region, parse_region, render_grid


class VisualGridTests(unittest.TestCase):
    def test_center_cell_region_is_recursive_and_normalized(self):
        first = cell_region((0.0, 0.0, 1.0, 1.0), 3, 5)
        second = cell_region(first, 3, 5)

        self.assertAlmostEqual(1 / 3, first[0])
        self.assertAlmostEqual(1 / 3, first[1])
        self.assertAlmostEqual(1 / 9, second[2])
        self.assertAlmostEqual(4 / 9, second[0])

    def test_visual_state_zoom_undo_and_tap_cell(self):
        state = VisualState(device="iphone")
        state.zoom(5)
        self.assertEqual(
            (196, 426),
            state.cell_point(5, (393, 852)),
        )

        state.undo()

        self.assertEqual((0.0, 0.0, 1.0, 1.0), state.region)
        self.assertEqual(0, state.depth)

    def test_render_grid_downsizes_and_crops_screenshot(self):
        source = BytesIO()
        Image.new("RGB", (1200, 1800), (30, 80, 120)).save(source, "PNG")

        rendered = render_grid(
            source.getvalue(),
            region=(0.0, 0.0, 0.5, 0.5),
            grid=3,
            max_edge=600,
        )
        with Image.open(BytesIO(rendered)) as image:
            self.assertLessEqual(max(image.size), 600)
            self.assertEqual("JPEG", image.format)

    def test_render_without_grid_only_compresses_screenshot(self):
        source = BytesIO()
        Image.new("RGB", (1200, 1800), (30, 80, 120)).save(source, "PNG")

        rendered = render_grid(
            source.getvalue(),
            grid=None,
            max_edge=600,
        )
        with Image.open(BytesIO(rendered)) as image:
            self.assertEqual((400, 600), image.size)

    def test_invalid_region_is_rejected(self):
        with self.assertRaises(DeviceError):
            parse_region("0,0,2,1")

    def test_cached_jpeg_is_returned_unchanged_when_it_needs_no_resize(self):
        source = BytesIO()
        Image.new("RGB", (120, 180), (30, 80, 120)).save(
            source, "JPEG"
        )
        original = source.getvalue()

        rendered = render_grid(
            original,
            grid=None,
            max_edge=960,
        )

        self.assertIs(original, rendered)


if __name__ == "__main__":
    unittest.main()
