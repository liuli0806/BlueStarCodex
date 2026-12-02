"""Isolated Japanese-client page-1 scan for verification.

Safety:
- aborts unless the game is already on the grid screen;
- scans into `_tmp/jp_scan`, never the formal `data/`;
- leaves the game on the grid when finished.
"""
from __future__ import annotations

import ctypes
import json
import sys
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "_tmp" / "jp_scan"
OUT.mkdir(parents=True, exist_ok=True)
LOG = OUT / "scan.log"
LOG.write_text("", encoding="utf-8")


def log(message: str) -> None:
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(message + "\n")
        fh.flush()


try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

import tkinter as tk

_root = tk.Tk()
_root.withdraw()

from star_codex.automation import GameSource, ScanEngine, find_game_window
from star_codex.config import load_settings
from star_codex.store import CodexStore
from star_codex.vision import GRID_LEFT, classify_screen, fingerprint_diff, grid_fingerprint

try:
    settings = load_settings()
    settings.update({
        "skip_locked": True,
        "auto_next_page": False,
        "max_pages": 1,
        "ocr_language": "ja-JP",
        "fast_mode": True,
        "turbo_mode": False,
    })
    window = find_game_window(settings)
    if window is None:
        log("ERROR no AzurPromilia game window")
        raise SystemExit(2)
    log(f"WINDOW {window.title} {window.exe} {window.width}x{window.height}")
    source = GameSource(window.hwnd, fit_mode="auto")
    source.activate()
    time.sleep(0.4)
    image = source.capture()
    state = classify_screen(image).state
    log(f"STATE {state}")
    if state != "grid":
        log("ABORT_NOT_GRID: 請先切到キボ図鑑的圖鑑選擇頁")
        raise SystemExit(3)

    # Rewind to page 1. On page 1 the left arrow is absent and the fingerprint
    # does not change.
    for attempt in range(8):
        before = grid_fingerprint(image)
        source.click_ratio(*GRID_LEFT)
        time.sleep(0.35)
        image = source.capture()
        if classify_screen(image).state != "grid":
            log("ABORT_BAD_STATE while rewinding")
            raise SystemExit(4)
        changed = fingerprint_diff(before, grid_fingerprint(image))
        log(f"REWIND {attempt} {changed:.2f}")
        if changed < 1.0:
            break

    store = CodexStore(OUT / "codex.json", data_dir=OUT / "data")
    store.clear()

    def emit(kind: str, **payload) -> None:
        if kind == "log":
            log(f"LOG {payload.get('level')} {payload.get('message')}")
        elif kind == "progress":
            log(f"PROGRESS {payload.get('text')}")
        elif kind == "page_start":
            log(f"PAGE_START {payload.get('page')}")
        elif kind == "page_done":
            log(f"PAGE_DONE {payload.get('page')} {len(payload.get('records', []))} {payload.get('errors')}")
        elif kind == "activity":
            log(f"ACTIVITY {payload.get('text')}")

    engine = ScanEngine(source, store, settings, emit, threading.Event())
    result = engine.scan_page(1)
    records = [
        {"number": p.number, "name": p.name, "remaining": p.remaining, "claimed": p.claimed}
        for p in store.sorted_pets()
    ]
    (OUT / "result.json").write_text(
        json.dumps({"records": records, "errors": result.errors}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    log("RESULT " + json.dumps(records, ensure_ascii=False))
    log(f"FINAL_DONE records={len(records)} errors={result.errors}")
except SystemExit:
    raise
except Exception as exc:
    log("ERROR " + repr(exc))
    log(traceback.format_exc())
    log("FINAL_DONE error=1")
finally:
    try:
        _root.destroy()
    except Exception:
        pass
