# -*- mode: python ; coding: utf-8 -*-
import sys
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

sys.path.insert(0, "vendor/APbetterMap")
hiddenimports = [
    "cv2", "mss", "opencc", "PIL._tkinter_finder",
    "logging.handlers", "concurrent.futures", "http.server",
    "http.cookiejar", "http.cookies", "xml.etree.ElementTree",
    "urllib.request", "urllib.error", "zipfile", "statistics",
    "ipaddress", "uuid", "tempfile",
]
hiddenimports += collect_submodules("bsm")

datas = [
    ("assets", "assets"),
    ("ocr_json.ps1", "."),
    ("data-manifest.json", "."),
    # Package the CURRENT APbetterMap runtime. The old _build/vendor_src
    # copy was stale and caused source-vs-packaged behavior differences.
    ("vendor/APbetterMap/bsm", "vendor/APbetterMap/bsm"),
    ("vendor/APbetterMap/assets", "vendor/APbetterMap/assets"),
    ("vendor/APbetterMap/app.py", "vendor/APbetterMap"),
    ("vendor/APbetterMap/README.md", "vendor/APbetterMap"),
]
datas += collect_data_files("opencc")

a = Analysis(
    ["app.py"],
    pathex=[".", "vendor/APbetterMap"],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="藍原科技震撼人心",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon="assets/icon.ico",
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="藍原科技震撼人心",
)
