"""Import smoke tests for the embedded APbetterMap modules.

The map UI is lazy-loaded, so py_compile and the scanner tests cannot catch a
missing import in a module that is only imported when the map tab opens.
"""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "APbetterMap"
if str(VENDOR) not in sys.path:
    sys.path.insert(0, str(VENDOR))


class MapImportTests(unittest.TestCase):
    def test_map_modules_import(self) -> None:
        from bsm import mount, special_kibo
        from bsm.mapdata import REGIONS
        from bsm.poi import FILES, POIIndex

        self.assertTrue(REGIONS)
        self.assertTrue(FILES)
        self.assertIsNotNone(POIIndex)
        self.assertIsNotNone(special_kibo.SpecialKiboMonitor)
        self.assertIsNotNone(mount.MountMonitor)


if __name__ == "__main__":
    unittest.main()
