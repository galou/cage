from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from crop_calendar_images import (
    crop_box_for_drag,
    export_dimensions,
    move_crop,
    parse_ratio,
    read_project_export_width,
    read_project_ratio,
    resize_crop,
    suggest_ratio,
)


class CropBoxTests(unittest.TestCase):
    def test_parse_ratio(self):
        self.assertEqual(parse_ratio("3:2"), 1.5)
        self.assertEqual(parse_ratio("1.5"), 1.5)

    def test_suggest_ratio_uses_most_common_image_ratio(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            Image.new("RGB", (1200, 800)).save(root / "landscape-a.jpg")
            Image.new("RGB", (900, 600)).save(root / "landscape-b.jpg")
            Image.new("RGB", (800, 800)).save(root / "square.jpg")
            self.assertEqual(suggest_ratio(list(root.iterdir())), 1.5)

    def test_read_project_ratio(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "project.json"
            path.write_text('{"ratio": 1.3333333333333333}')
            self.assertAlmostEqual(read_project_ratio(path), 4 / 3)

    def test_export_dimensions_follow_ratio(self):
        self.assertEqual(export_dimensions(1456, 3 / 2), (1456, 971))

    def test_read_project_export_width(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "project.json"
            path.write_text('{"export_width_pixels": 1200}')
            self.assertEqual(read_project_export_width(path), 1200)

    def test_crop_is_three_to_two_and_inside_image(self):
        box = crop_box_for_drag((0, 0), (1000, 1000), (1600, 1000))
        self.assertEqual(box, (0, 167, 1000, 833))
        self.assertAlmostEqual((box[2] - box[0]) / (box[3] - box[1]), 3 / 2, places=2)

    def test_crop_is_clamped_when_dragged_outside_image(self):
        box = crop_box_for_drag((-100, -100), (500, 300), (400, 300))
        self.assertGreaterEqual(box[0], 0)
        self.assertGreaterEqual(box[1], 0)
        self.assertLessEqual(box[2], 400)
        self.assertLessEqual(box[3], 300)

    def test_move_crop_stays_inside_image(self):
        self.assertEqual(move_crop((100, 100, 700, 500), (500, 500), (800, 600)), (200, 200, 800, 600))

    def test_resize_crop_preserves_ratio(self):
        box = resize_crop((100, 100, 700, 500), "bottom-right", (800, 600), (1000, 800))
        self.assertAlmostEqual((box[2] - box[0]) / (box[3] - box[1]), 3 / 2, places=2)

    def test_resize_lower_left_past_boundary_preserves_ratio(self):
        box = resize_crop((300, 100, 900, 500), "bottom-left", (-1000, 500), (1000, 800))
        self.assertEqual(box[0], 0)
        self.assertEqual(box[2], 900)
        self.assertAlmostEqual((box[2] - box[0]) / (box[3] - box[1]), 3 / 2, places=2)
