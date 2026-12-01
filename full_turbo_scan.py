from __future__ import annotations

import ctypes
import sys
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "_tmp" / "full_turbo"
OUT.mkdir(parents=True, exist_ok=True)
LOG = OUT / "full.log"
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

from star_codex.automation import (  # noqa: E402
    DETAIL_TOGGLE,
    GRID_LEFT,
    GameSource,
    ScanEngine,
    find_game_window,
)
from star_codex.config import load_settings  # noqa: E402
from star_codex.store import CodexStore  # noqa: E402
from star_codex.vision import classify_screen, fingerprint_diff, grid_fingerprint  # noqa: E402

try:
    started = time.time()
    settings = load_settings()
    settings.update({
        "skip_locked": True,
        "auto_next_page": True,
        "max_pages": 20,
        "fast_mode": True,
        "turbo_mode": True,
        "state_timeout": 2.5,
        "fit_mode": "auto",
    })
    window = find_game_window(settings)
    if not window:
        log("NO_GAME")
        raise SystemExit(2)
    source = GameSource(window.hwnd, fit_mode="auto")
    source.client_settle = 0.06
    source.activate()
    time.sleep(0.35)
    img = source.capture()
    state = classify_screen(img).state
    log(f"INITIAL state={state} size={img.size} t={time.time()-started:.2f}")
    if state == "detail":
        log("INITIAL_DETAIL -> expand grid")
        source.click_ratio(*DETAIL_TOGGLE)
        time.sleep(0.5)
        img = source.capture()
        state = classify_screen(img).state
        log(f"AFTER_EXPAND state={state}")
    if state != "grid":
        log("ABORT_NOT_GRID")
        raise SystemExit(3)

    # Rewind to page 1. On page 1 the left arrow is absent, so the first click
    # produces no fingerprint change and the loop stops.
    for attempt in range(8):
        before = grid_fingerprint(img)
        source.click_ratio(*GRID_LEFT)
        time.sleep(0.35)
        nxt = source.capture()
        if classify_screen(nxt).state != "grid":
            log(f"REWIND_BAD_STATE attempt={attempt}")
            raise SystemExit(4)
        changed = fingerprint_diff(before, grid_fingerprint(nxt))
        log(f"REWIND attempt={attempt} diff={changed:.2f}")
        img = nxt
        if changed < 1.0:
            break

    temp = CodexStore(OUT / "codex.json", data_dir=OUT / "data")
    temp.clear()

    def emit(kind: str, **payload) -> None:
        if kind == "log":
            log(f"[{payload.get('level', 'info')}] {payload.get('message', '')}")
        elif kind == "page_start":
            log(f"PAGE_START {payload.get('page')} t={time.time()-started:.2f}")
        elif kind == "page_done":
            log(
                f"PAGE_DONE {payload.get('page')} records={len(payload.get('records', []))} "
                f"skipped={payload.get('skipped')} errors={payload.get('errors')} "
                f"t={time.time()-started:.2f}"
            )
        elif kind == "activity":
            log(f"ACTIVITY {payload.get('text')} t={time.time()-started:.2f}")
        elif kind == "progress":
            # Only page-level progress; slot lines would make the log huge.
            pass

    engine = ScanEngine(source, temp, settings, emit, threading.Event())
    page1 = engine.scan_page(1)
    log(f"PAGE1 records={len(page1.pets)} skipped={page1.skipped_locked} errors={page1.errors} t={time.time()-started:.2f}")
    if page1.errors or len(page1.pets) < 15:
        log("ABORT_PAGE1_VALIDATION")
        log(f"FINAL_DONE error=page1 records={len(page1.pets)}")
        raise SystemExit(5)

    pages_done = 1
    all_errors = list(page1.errors)
    while pages_done < 20:
        if not engine.turn_page():
            log(f"LAST_PAGE pages={pages_done} t={time.time()-started:.2f}")
            break
        pages_done += 1
        result = engine.scan_page(pages_done)
        all_errors.extend(result.errors)
        log(
            f"PAGE {pages_done} records={len(result.pets)} skipped={result.skipped_locked} "
            f"errors={result.errors} t={time.time()-started:.2f}"
        )
        if result.errors:
            log(f"ABORT_PAGE_ERROR page={pages_done} errors={result.errors}")
            log(f"FINAL_DONE error=page pages={pages_done} records={len(temp.pets)}")
            raise SystemExit(6)

    log(f"SCAN_COMPLETE pages={pages_done} records={len(temp.pets)} errors={all_errors} t={time.time()-started:.2f}")
    real = CodexStore()
    real.merge_many(temp.sorted_pets())
    log(f"MERGED total={len(real.pets)} t={time.time()-started:.2f}")

    # Return to page 1 for the user (best effort, no data impact).
    for _ in range(pages_done + 1):
        before = grid_fingerprint(source.capture())
        source.click_ratio(*GRID_LEFT)
        time.sleep(0.3)
        after = source.capture()
        if classify_screen(after).state != "grid":
            break
        if fingerprint_diff(before, grid_fingerprint(after)) < 1.0:
            break

    log(f"FINAL_DONE seconds={time.time()-started:.2f} pages={pages_done} records={len(temp.pets)}")
except Exception as exc:
    log("ERROR " + repr(exc))
    log(traceback.format_exc())
    log(f"FINAL_DONE error=1 t={time.time()-started:.2f}")
finally:
    try:
        _root.destroy()
    except Exception:
        pass
