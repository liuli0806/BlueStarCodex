from __future__ import annotations

import unittest
from unittest.mock import patch

from star_codex.automation import WindowInfo, find_game_window


class WindowMatchTests(unittest.TestCase):
    def test_japanese_client_is_found(self):
        windows = [
            WindowInfo(1, "AzurPromiliaJP", "AzurPromiliaJP.exe", 3072, 1728),
            WindowInfo(2, "藍色星原圖鑑星結進度查詢小程式 — DeepSeek Harness",
                       "DeepSeek Harness.exe", 2560, 1392),
        ]
        with patch("star_codex.automation.list_windows", return_value=windows):
            found = find_game_window({})
        self.assertIsNotNone(found)
        self.assertEqual(found.exe, "AzurPromiliaJP.exe")

    def test_deepseek_window_is_not_treated_as_game(self):
        windows = [
            WindowInfo(2, "藍色星原圖鑑星結進度查詢小程式 — DeepSeek Harness",
                       "DeepSeek Harness.exe", 2560, 1392),
        ]
        with patch("star_codex.automation.list_windows", return_value=windows):
            self.assertIsNone(find_game_window({}))


if __name__ == "__main__":
    unittest.main()
