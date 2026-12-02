from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from star_codex.vision import classify_screen, detect_content_box, detect_grid_layout, is_locked_at

ROOT = Path(__file__).resolve().parent.parent


def black_canvas(width: int, height: int) -> Image.Image:
    return Image.new("RGB", (width, height), (0, 0, 0))


class ViewportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = Image.open(ROOT / "samples" / "grid.png").convert("RGB")
        cls.content = source.resize((1600, 900), Image.LANCZOS)

    def test_full_16_9_is_not_cropped(self):
        box = detect_content_box(self.content)
        self.assertEqual(box, (0, 0, 1600, 900))
        real = Image.open(ROOT / "samples" / "grid.png").convert("RGB")
        self.assertEqual(detect_content_box(real), (0, 0, real.width, real.height))

    def test_16_10_letterbox(self):
        canvas = black_canvas(1600, 1000)
        canvas.paste(self.content, (0, 50))
        left, top, width, height = detect_content_box(canvas)
        self.assertLessEqual(abs(top - 52), 2)
        self.assertLessEqual(abs(width - 1596), 2)
        self.assertLessEqual(abs(height - 896), 4)

    def test_21_9_pillarbox(self):
        canvas = black_canvas(2560, 1080)
        wide = self.content.resize((1920, 1080), Image.LANCZOS)
        canvas.paste(wide, (320, 0))
        left, top, width, height = detect_content_box(canvas)
        self.assertLessEqual(abs(left - 322), 2)
        self.assertLessEqual(abs(top - 2), 2)
        self.assertLessEqual(abs(width - 1916), 4)
        self.assertLessEqual(abs(height - 1076), 4)

    def test_4_3_letterbox(self):
        canvas = black_canvas(1440, 1080)
        four_three = self.content.resize((1440, 810), Image.LANCZOS)
        canvas.paste(four_three, (0, 135))
        left, top, width, height = detect_content_box(canvas)
        self.assertLessEqual(abs(top - 137), 2)
        self.assertLessEqual(abs(height - 806), 4)

    def test_japanese_total_codex_layout(self):
        img = Image.open(ROOT / "samples" / "jp_total.webp").convert("RGB")
        layout = detect_grid_layout(img)
        self.assertIsNotNone(layout)
        self.assertEqual(layout.rows, 3)
        self.assertGreaterEqual(layout.cols, 6)
        self.assertEqual(classify_screen(img).state, "grid")

    def test_japanese_small_grid_locked_cards(self):
        img = Image.open(ROOT / "samples" / "jp_small.webp").convert("RGB")
        layout = detect_grid_layout(img)
        self.assertIsNotNone(layout)
        self.assertEqual((layout.cols, layout.rows), (8, 3))
        unlocked = {
            (0, 6), (1, 4), (1, 5), (2, 3), (2, 4),
        }
        for row, y in enumerate(layout.ys):
            for col, x in enumerate(layout.xs):
                with self.subTest(row=row, col=col):
                    self.assertEqual(is_locked_at(img, x, y), (row, col) not in unlocked)

    def test_japanese_page3_selected_silhouettes_are_locked(self):
        img = Image.open(ROOT / "samples" / "jp_page3.png").convert("RGB")
        layout = detect_grid_layout(img)
        self.assertIsNotNone(layout)
        self.assertEqual((layout.cols, layout.rows), (8, 3))
        unlocked = {
            (0, 2), (1, 2), (1, 3), (1, 4), (1, 6),
        }
        for row, y in enumerate(layout.ys):
            for col, x in enumerate(layout.xs):
                with self.subTest(row=row, col=col):
                    self.assertEqual(is_locked_at(img, x, y), (row, col) not in unlocked)
        # NO.61 / NO.61A are both silhouettes; the selected gold border must
        # not make NO.61A clickable.
        self.assertTrue(is_locked_at(img, layout.xs[1], layout.ys[2]))
        self.assertTrue(is_locked_at(img, layout.xs[2], layout.ys[2]))

    def test_ratio_mapping_inside_letterbox(self):
        canvas = black_canvas(1600, 1000)
        canvas.paste(self.content, (0, 50))
        left, top, width, height = detect_content_box(canvas)
        # A normalized card center must land at the same place inside the content.
        rx, ry = 0.2142, 0.3355
        x = left + int(rx * width)
        y = top + int(ry * height)
        self.assertLess(abs(x - 343), 4)
        self.assertLess(abs(y - 351), 5)


if __name__ == "__main__":
    unittest.main()
