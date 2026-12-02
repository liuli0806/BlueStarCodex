from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from star_codex.ocr import OcrLine, parse_name, parse_number, parse_remaining, parse_tasks
from star_codex.store import CodexStore
from star_codex.models import PetRecord
from star_codex.vision import classify_screen, is_locked_card
from star_codex.wiki import WikiLibrary

ROOT = Path(__file__).resolve().parent.parent


class ParsingTests(unittest.TestCase):
    def test_number(self):
        cases = {
            "NO.I 小 芽 狐": "1",
            "NO.IO 嘟 嚕": "10",
            "No. 10 IB": "10",
            "no.10 嘟嚕": "10",
            "NO.11A": "11A",
            "NO.12A": "12A",
            "N0.10": "10",
            "NO.1O": "10",
            "NO.1011hVll": "",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(parse_number(text), expected)

    def test_name(self):
        self.assertEqual(parse_name("NO.I 小 芽 狐", "1"), "小芽狐")
        self.assertEqual(parse_name("NO.IO 嘟 嚕", "10"), "嘟嚕")
        self.assertEqual(parse_name("No.10 嘟嚕", "10"), "嘟嚕")
        self.assertEqual(parse_name("NO.11A", "11A"), "")

    def test_japanese_completion_and_task_numbers(self):
        self.assertEqual(parse_remaining("スターリンク報酬をすべて受け取りました。"), (0, True))
        self.assertEqual(parse_remaining("、 / 夕 IJ 報 酬 受 廿 取 D 乚 。"), (0, True))
        self.assertEqual(parse_remaining("ビリバーのアクティブスキルを3回発動する"), (None, False))
        self.assertEqual(parse_remaining("残りあと4回"), (4, False))

    def test_remaining(self):
        self.assertEqual(parse_remaining("星結成功可獲得 · 還可獲得4次數獎勵一"), (4, False))
        self.assertEqual(parse_remaining("星結獎勵已全部領取完畢"), (0, True))
        self.assertEqual(parse_remaining("星結成功可獲得 X50"), (None, False))
        self.assertEqual(parse_remaining("還可獲得 3 次數獎勵"), (3, False))
        # Japanese client (AzurPromiliaJP) banner variants.
        self.assertEqual(parse_remaining("星絆成功ボーナス X50 残りあと4回"), (4, False))
        self.assertEqual(parse_remaining("星絆成功朮一久,残D4回"), (4, False))
        self.assertEqual(parse_remaining("星絆成功ボーナス 残り4回"), (4, False))
        self.assertEqual(parse_remaining("すべて受け取り済み"), (0, True))

    def test_tasks(self):
        lines = [
            OcrLine("累 計 施 放 小 芽 狐 主 動 戰 鬥 技 能 3 次", y=10),
            OcrLine("50 / 60", y=50),
            OcrLine("將 小 芽 狐 的 六 維 潛 能 全 部 提 升 至 A 級", y=80),
            OcrLine("5 / 6", y=120),
        ]
        tasks = parse_tasks(lines)
        self.assertEqual(len(tasks), 2)
        self.assertEqual((tasks[0].current, tasks[0].target), (50, 60))
        self.assertIn("六", tasks[1].text)


class UpdaterTests(unittest.TestCase):
    def test_version_and_asset_selection(self):
        from star_codex import updater

        self.assertTrue(updater.is_newer("v1.2.0", "1.1.2"))
        self.assertFalse(updater.is_newer("1.1.2", "1.1.2"))
        self.assertFalse(updater.is_newer("1.0.9", "1.1.2"))
        asset = updater.pick_asset([
            {"name": "source.zip", "browser_download_url": "x"},
            {"name": "BlueStarCodex-v1.2.0-win64.zip", "browser_download_url": "y"},
        ])
        self.assertEqual(asset["name"], "BlueStarCodex-v1.2.0-win64.zip")


class UncaughtTests(unittest.TestCase):
    def test_wiki_placeholder_is_uncaught(self):
        pet = PetRecord(number="215", name="測試星寵", source="wiki")
        self.assertTrue(pet.is_uncaught)
        self.assertEqual(pet.status_key, "uncaught")
        self.assertEqual(pet.status_text, "未捕捉")
        self.assertEqual(pet.remaining_text, "—")

    def test_real_unknown_is_not_uncaught(self):
        pet = PetRecord(number="1", name="小芽狐", remaining=None, source="auto")
        self.assertFalse(pet.is_uncaught)
        self.assertEqual(pet.status_key, "unknown")
        self.assertEqual(pet.status_text, "未讀取")


class VisionTests(unittest.TestCase):
    def test_screen_states(self):
        self.assertEqual(classify_screen(Image.open(ROOT / "samples" / "grid.png")).state, "grid")
        self.assertEqual(classify_screen(Image.open(ROOT / "samples" / "pet1.png")).state, "detail")
        self.assertEqual(classify_screen(Image.open(ROOT / "samples" / "pet10.png")).state, "detail")

    def test_locked_cards(self):
        grid = Image.open(ROOT / "samples" / "grid.png")
        expected = [
            (0, 2), (0, 4), (0, 5), (1, 0), (1, 2), (1, 6),
        ]
        for row in range(3):
            for col in range(8):
                with self.subTest(row=row, col=col):
                    self.assertEqual(is_locked_card(grid, row, col), (row, col) in expected)


class WikiTests(unittest.TestCase):
    def test_library(self):
        wiki = WikiLibrary()
        self.assertGreaterEqual(len(wiki), 200)
        self.assertEqual(wiki.get("1").name, "小芽狐")
        ten = wiki.get("10")
        self.assertIsNotNone(ten)
        self.assertEqual(ten.name, "嘟嚕")
        self.assertTrue(ten.icon_path and ten.icon_path.exists())
        self.assertIn("新芽山谷", ten.regions)
        self.assertGreaterEqual(ten.capture_count, 1)
        self.assertIn("promilia.wiki/map", ten.map_url)
        self.assertEqual(wiki.get("010").name, "嘟嚕")
        maps = sum(1 for pet in wiki.pets.values() if pet.locations)
        self.assertGreater(maps, 100)
        ordered = wiki.ordered_numbers()
        # Page 3, slots 4 and 19 are the two A-variants the JP OCR often drops.
        self.assertEqual(ordered[2 * 24 + 3], "49A")
        self.assertEqual(ordered[2 * 24 + 18], "61A")


class BridgeTests(unittest.TestCase):
    def test_caught_and_completed_are_exported_separately(self):
        from star_codex import bridge

        path = Path(__file__).parent / "_test_star_progress.json"
        old = bridge.PROGRESS_FILE
        bridge.PROGRESS_FILE = path
        try:
            store = CodexStore(Path(__file__).parent / "_test_bridge_codex.json")
            store.clear()
            store.merge(PetRecord(number="1", name="小芽狐", remaining=4))
            store.merge(PetRecord(number="10", name="嘟嚕", remaining=0, claimed=True))
            payload = bridge.export_progress(store)
            self.assertEqual(len(payload["caught"]), 2)
            self.assertEqual(len(payload["completed"]), 1)
            self.assertIn("小芽狐", payload["caught_names"])
            self.assertIsNotNone(bridge.PROGRESS_FILE)
            store.clear()
            empty = bridge.export_progress(store)
            self.assertEqual(empty["caught"], [])
            self.assertEqual(empty["completed"], [])
            self.assertEqual(empty["caught_names"], [])
        finally:
            bridge.PROGRESS_FILE = old
            path.unlink(missing_ok=True)
            (Path(__file__).parent / "_test_bridge_codex.json").unlink(missing_ok=True)


class StoreTests(unittest.TestCase):
    def test_failed_scan_does_not_erase_known_value(self):
        store = CodexStore(Path(__file__).parent / "_test_codex.json")
        store.clear()
        store.merge(PetRecord(number="1", name="小芽狐", remaining=4))
        store.merge(PetRecord(number="1", name="小芽狐", remaining=None))
        self.assertEqual(store.get("1").remaining, 4)
        store.clear()
        try:
            store.path.unlink()
        except OSError:
            pass

    def test_manual_value_survives_ocr_unknown(self):
        path = Path(__file__).parent / "_test_manual_value.json"
        store = CodexStore(path)
        store.clear()
        store.merge(PetRecord(number="7", name="河狸仔", remaining=2, source="manual"))
        store.merge(PetRecord(number="7", name="河狸仔", remaining=None, source="auto"))
        pet = store.get("7")
        self.assertEqual(pet.remaining, 2)
        self.assertEqual(pet.source, "manual")
        try:
            path.unlink()
        except OSError:
            pass

    def test_missing_banner_removes_stale_value(self):
        path = Path(__file__).parent / "_test_missing_banner.json"
        store = CodexStore(path)
        store.clear()
        store.merge(PetRecord(number="12A", name="苗雞", remaining=10, page=1, slot=13))
        removed = store.remove_numbers(["12A"])
        self.assertEqual([pet.number for pet in removed], ["12A"])
        self.assertIsNone(store.get("12A"))
        try:
            path.unlink()
        except OSError:
            pass

    def test_locked_slot_removes_stale_record(self):
        path = Path(__file__).parent / "_test_locked_slot.json"
        store = CodexStore(path)
        store.clear()
        store.merge(PetRecord(number="61", name="森境鹿", page=3, slot=18, remaining=5))
        removed = store.remove_slots(3, [18, 19])
        self.assertEqual([pet.number for pet in removed], ["61"])
        self.assertIsNone(store.get("61"))
        try:
            path.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    unittest.main()
