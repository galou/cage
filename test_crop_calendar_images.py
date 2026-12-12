import unittest

from crop_calendar_images import crop_box_for_drag, move_crop, resize_crop


class CropBoxTests(unittest.TestCase):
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
