"""Regression test for the detached Windows update installer."""
import base64
from pathlib import Path
import shutil
import unittest
from unittest import mock

from star_codex import updater


class InstallerEncodingTests(unittest.TestCase):
    def test_helper_is_bom_and_encoded_command(self) -> None:
        # Keep the fixture inside the workspace; the DSH temp sandbox denies
        # creating a Chinese-named directory under %TEMP%.
        root = Path.cwd() / "_test_updater_tmp"
        shutil.rmtree(root, ignore_errors=True)
        root.mkdir()
        update_dir = root / "updates"
        app_dir = root / "藍原科技震撼人心"
        app_dir.mkdir()
        exe_path = app_dir / "藍原科技震撼人心.exe"
        zip_path = update_dir / "LanYuanTech-v1.7.5-win64.zip"
        with mock.patch.object(updater, "UPDATE_DIR", update_dir), \
                mock.patch.object(updater.subprocess, "Popen") as popen:
            script = updater.launch_installer(zip_path, app_dir, exe_path, 1234)
        raw = script.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "helper must be UTF-8 BOM")
        args = popen.call_args.args[0]
        self.assertIn("-EncodedCommand", args)
        encoded = args[args.index("-EncodedCommand") + 1]
        decoded = base64.b64decode(encoded).decode("utf-16-le")
        self.assertIn("藍原科技震撼人心", decoded)
        self.assertIn("LanYuanTech-v1.7.5-win64.zip", decoded)
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
