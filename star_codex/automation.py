from __future__ import annotations

import ctypes
import os
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageGrab, ImageOps

from .models import PetRecord, ScanPageResult
from .ocr import OcrError, all_text, extract_banner, ocr_images, parse_name, parse_number, parse_remaining
from .store import CodexStore
from .vision import (
    DETAIL_TOGGLE,
    GRID_NEXT,
    ScreenInfo,
    banner_crop,
    card_stats_at,
    cell_center,
    classify_screen,
    detect_content_box,
    detect_grid_layout,
    fingerprint_diff,
    grid_fingerprint,
    has_owned_badge,
    header_crop,
    is_black_or_blank,
    is_locked_at,
    is_locked_card,
    label_crop,
    label_crop_at,
    make_overlay,
    compose_pet_ocr,
    panel_crop,
    prepare_header,
    prepare_label,
)
from .wiki import WikiLibrary

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
advapi32 = ctypes.windll.advapi32

kernel32.GetCurrentProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
advapi32.OpenProcessToken.restype = wintypes.BOOL

SW_RESTORE = 9
SW_SHOW = 5
VK_F8 = 0x77
VK_MENU = 0x12
KEYEVENTF_KEYUP = 0x0002
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
GW_OWNER = 4
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080


class AutomationError(RuntimeError):
    pass


class ScanStopped( AutomationError ):
    pass


@dataclass
class WindowInfo:
    hwnd: int
    title: str
    exe: str
    width: int
    height: int
    minimized: bool = False

    @property
    def label(self) -> str:
        title = self.title.strip() or self.exe or "未命名視窗"
        if len(title) > 46:
            title = title[:43] + "…"
        return f"{title}  ·  {self.width}×{self.height}"


def _process_name(pid: int) -> str:
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value)
    finally:
        kernel32.CloseHandle(handle)
    return ""


def list_windows() -> list[WindowInfo]:
    result: list[WindowInfo] = []
    own_pid = os.getpid()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        if user32.GetWindow(hwnd, GW_OWNER):
            return True
        exstyle = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if exstyle & WS_EX_TOOLWINDOW:
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        title_buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title_buf, length + 1)
        title = title_buf.value.strip()
        if not title:
            return True

        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value or int(pid.value) == own_pid:
            return True

        rect = wintypes.RECT()
        if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
            return True
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if width < 640 or height < 360:
            return True
        result.append(
            WindowInfo(
                hwnd=int(hwnd),
                title=title,
                exe=_process_name(int(pid.value)),
                width=int(width),
                height=int(height),
                minimized=bool(user32.IsIconic(hwnd)),
            )
        )
        return True

    user32.EnumWindows(callback, 0)
    return result


def find_game_window(settings: dict[str, Any]) -> WindowInfo | None:
    windows = list_windows()
    process = str(settings.get("game_process", "AzurPromilia.exe")).lower()
    process_stem = Path(process).stem if process else ""
    terms = [str(t).lower() for t in settings.get("game_title_terms", []) if str(t).strip()]
    candidates: list[WindowInfo] = []
    title_candidates: list[WindowInfo] = []
    for window in windows:
        exe_stem = Path(window.exe).stem.lower()
        if process and (window.exe.lower() == process or exe_stem.startswith(process_stem)):
            candidates.append(window)
        elif any(term in window.title.lower() for term in terms):
            # The assistant's own Tk window also contains "藍色星原"; never
            # fall back to DeepSeek Harness when the game is not running.
            if window.exe.lower() not in {"deepseek harness.exe", "python.exe", "pythonw.exe"}:
                title_candidates.append(window)
    if candidates:
        candidates.sort(key=lambda w: (not w.minimized, w.width * w.height), reverse=True)
        return candidates[0]
    if not title_candidates:
        return None
    title_candidates.sort(key=lambda w: (not w.minimized, w.width * w.height), reverse=True)
    return title_candidates[0]


def hwnd_client_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        raise AutomationError("無法讀取遊戲視窗大小。")
    width, height = rect.right - rect.left, rect.bottom - rect.top
    point = wintypes.POINT(0, 0)
    if not user32.ClientToScreen(hwnd, ctypes.byref(point)):
        raise AutomationError("無法取得遊戲視窗位置。")
    return int(point.x), int(point.y), int(width), int(height)


def foreground_hwnd() -> int:
    return int(user32.GetForegroundWindow())


def process_elevated(pid: int | None = None) -> bool | None:
    """Return whether a process runs with an elevated token, if it can be queried."""
    TOKEN_QUERY = 0x0008
    TokenElevation = 20
    handle = kernel32.GetCurrentProcess() if pid is None else kernel32.OpenProcess(
        PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid)
    )
    if not handle:
        return None
    close_handle = pid is not None
    try:
        token = wintypes.HANDLE()
        if not ctypes.windll.advapi32.OpenProcessToken(handle, TOKEN_QUERY, ctypes.byref(token)):
            return None
        try:
            elevation = wintypes.DWORD()
            size = wintypes.DWORD()
            ok = ctypes.windll.advapi32.GetTokenInformation(
                token,
                TokenElevation,
                ctypes.byref(elevation),
                ctypes.sizeof(elevation),
                ctypes.byref(size),
            )
            return bool(elevation.value) if ok else None
        finally:
            kernel32.CloseHandle(token)
    finally:
        if close_handle:
            kernel32.CloseHandle(handle)


def window_elevated(hwnd: int) -> bool | None:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(int(hwnd), ctypes.byref(pid))
    if not pid.value:
        return None
    return process_elevated(int(pid.value))


def activate_window(hwnd: int, timeout: float = 1.2) -> bool:
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    end = time.time() + timeout
    attempt = 0
    while time.time() < end:
        if foreground_hwnd() == hwnd:
            return True
        if attempt == 0:
            current_tid = kernel32.GetCurrentThreadId()
            fg = foreground_hwnd()
            fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
            attached = False
            if fg_tid and fg_tid != current_tid:
                attached = bool(user32.AttachThreadInput(current_tid, fg_tid, True))
            try:
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
                user32.SetFocus(hwnd)
            finally:
                if attached:
                    user32.AttachThreadInput(current_tid, fg_tid, False)
        elif attempt == 1:
            # The ALT trick often satisfies Windows' foreground lock.
            user32.keybd_event(VK_MENU, 0, 0, 0)
            user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
            user32.SetForegroundWindow(hwnd)
        else:
            user32.SetForegroundWindow(hwnd)
        attempt += 1
        time.sleep(0.12)
    return foreground_hwnd() == hwnd


def install_stop_hotkey(stop_event: threading.Event, key: int = VK_F8) -> threading.Thread:
    def worker() -> None:
        # Ignore a key that was already held when the scan began.
        while user32.GetAsyncKeyState(key) & 0x8000:
            time.sleep(0.04)
        while not stop_event.is_set():
            if user32.GetAsyncKeyState(key) & 0x8000:
                stop_event.set()
                return
            time.sleep(0.04)

    thread = threading.Thread(target=worker, name="starcodex-hotkey", daemon=True)
    thread.start()
    return thread


class GameSource:
    """Screen capture + mouse control for a real game window."""

    def __init__(self, hwnd: int, fit_mode: str = "auto") -> None:
        self.hwnd = int(hwnd)
        self.client_settle = 0.12
        self.fit_mode = fit_mode if fit_mode in {"auto", "letterbox", "stretch"} else "auto"
        self._content_box: tuple[int, int, int, int] | None = None

    def refresh(self) -> None:
        if not user32.IsWindow(self.hwnd):
            raise AutomationError("遊戲視窗已關閉，請重新選擇視窗。")

    def describe(self) -> str:
        self.refresh()
        left, top, width, height = hwnd_client_rect(self.hwnd)
        return f"{width}×{height} @ ({left},{top})"

    def activate(self) -> None:
        self.refresh()
        if not activate_window(self.hwnd):
            raise AutomationError("無法將遊戲視窗切到前景。請先點一下遊戲視窗，再開始掃描。")

    def capture(self) -> Image.Image:
        self.refresh()
        left, top, width, height = hwnd_client_rect(self.hwnd)
        if width < 320 or height < 200:
            raise AutomationError("遊戲視窗太小，無法讀取畫面。")
        img = None
        for attempt in range(8):
            if attempt:
                time.sleep(0.30)
                self.refresh()
                left, top, width, height = hwnd_client_rect(self.hwnd)
            try:
                candidate = ImageGrab.grab(
                    bbox=(left, top, left + width, top + height), all_screens=True
                ).convert("RGB")
            except OSError as exc:
                raise AutomationError(f"截取畫面失敗：{exc}") from exc
            if not is_black_or_blank(candidate):
                img = candidate
                break
        if img is None:
            raise AutomationError(
                "連續讀到全黑畫面。若是點擊後的過場，請稍候再試；"
                "若持續黑屏，請把遊戲改成「無邊框視窗」或「視窗化」模式。"
            )
        if self.fit_mode in {"auto", "letterbox"}:
            box = detect_content_box(img)
            if box != (0, 0, img.width, img.height) and box[2] > 100 and box[3] > 100:
                self._content_box = box
                img = img.crop((box[0], box[1], box[0] + box[2], box[1] + box[3]))
            else:
                self._content_box = (0, 0, img.width, img.height)
        else:
            self._content_box = (0, 0, img.width, img.height)
        return img

    def click_ratio(self, rx: float, ry: float) -> None:
        if not user32.IsWindow(self.hwnd):
            raise AutomationError("遊戲視窗已關閉。")
        if foreground_hwnd() != self.hwnd:
            self.activate()
        if foreground_hwnd() != self.hwnd:
            raise AutomationError("遊戲視窗不在前景，已停止以避免誤點其他程式。")

        cursor = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(cursor))
        if abs(cursor.x) <= 1 and abs(cursor.y) <= 1:
            raise AutomationError("偵測到滑鼠移到左上角，已中止自動操作。")

        left, top, width, height = hwnd_client_rect(self.hwnd)
        content_x, content_y, content_w, content_h = self._content_box or (0, 0, width, height)
        x = left + content_x + max(0, min(content_w - 1, int(rx * content_w)))
        y = top + content_y + max(0, min(content_h - 1, int(ry * content_h)))
        user32.SetCursorPos(x, y)
        time.sleep(0.04)
        user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        time.sleep(0.035)
        user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        time.sleep(self.client_settle)


class MockSource:
    """Small deterministic source used by the self-test.

    It simulates a one-page codex with two pets. Clicks are mapped by their
    normalized position so the real scanning workflow can be exercised without
    launching the game.
    """

    def __init__(self, grid: Image.Image, details: dict[tuple[int, int], Image.Image]) -> None:
        self.grid = grid
        self.details = details
        self.state = "grid"
        self.current: tuple[int, int] | None = None
        self.allow_next = False

    def activate(self) -> None:
        return

    def capture(self) -> Image.Image:
        if self.state == "detail" and self.current is not None:
            return self.details[self.current].copy()
        return self.grid.copy()

    def is_locked_card(self, row: int, col: int) -> bool:
        return (row, col) not in self.details

    def click_ratio(self, rx: float, ry: float) -> None:
        if self.state == "grid":
            if rx > 0.95:
                return
            for row in range(3):
                for col in range(8):
                    cx, cy = cell_center(self.grid, row, col)
                    w, h = self.grid.size
                    if abs(rx * w - cx) < 0.04 * w and abs(ry * h - cy) < 0.08 * h:
                        if (row, col) in self.details:
                            self.current = (row, col)
                            self.state = "detail"
                        break
        elif self.state == "detail":
            if abs(rx - DETAIL_TOGGLE[0]) < 0.03 and abs(ry - DETAIL_TOGGLE[1]) < 0.04:
                self.state = "grid"
                self.current = None


class ScanEngine:
    def __init__(
        self,
        source: GameSource | MockSource,
        store: CodexStore,
        settings: dict[str, Any],
        emit: Callable[..., None],
        stop_event: threading.Event,
    ) -> None:
        self.source = source
        self.store = store
        self.settings = settings
        self.emit = emit
        self.stop_event = stop_event
        self.timeout = float(settings.get("state_timeout", 3.2))
        self.language = str(settings.get("ocr_language", "zh-Hant-HK"))
        self.skip_locked = bool(settings.get("skip_locked", True))
        self.skip_completed = bool(settings.get("skip_completed", True))
        self.fast_mode = bool(settings.get("fast_mode", True))
        self.turbo_mode = bool(settings.get("turbo_mode", False))
        self.poll_interval = 0.08 if self.turbo_mode else (0.10 if self.fast_mode else 0.18)
        self.detail_settle = 0.0 if self.turbo_mode else (0.10 if self.fast_mode else 0.20)
        if self.turbo_mode and hasattr(source, "client_settle"):
            source.client_settle = 0.06
        self.scanned_count = 0
        self.page_count = 0
        self.grid_layout = None
        self.wiki = WikiLibrary()

    # -- helpers ---------------------------------------------------------
    def log(self, message: str, level: str = "info") -> None:
        self.emit("log", message=message, level=level)

    def check_stop(self) -> None:
        if self.stop_event.is_set():
            raise ScanStopped("已停止掃描")

    def sleep(self, seconds: float) -> None:
        end = time.time() + max(0.0, seconds)
        while time.time() < end:
            self.check_stop()
            time.sleep(min(0.06, max(0.0, end - time.time())))

    def _capture(self) -> tuple[Image.Image, ScreenInfo]:
        img = self.source.capture()
        return img, classify_screen(img)

    def _wait_state(self, wanted: str, timeout: float | None = None) -> tuple[Image.Image, ScreenInfo] | None:
        timeout = self.timeout if timeout is None else timeout
        end = time.time() + timeout
        last: tuple[Image.Image, ScreenInfo] | None = None
        while time.time() < end:
            self.check_stop()
            last = self._capture()
            if last[1].state == wanted:
                return last
            self.sleep(self.poll_interval)
        return None

    def _wait_grid_stable(self, timeout: float = 2.0) -> Image.Image | None:
        """Wait until the card grid stops moving (page/card transition finished)."""
        end = time.time() + timeout
        last_fp: Any = None
        last_img: Image.Image | None = None
        while time.time() < end:
            self.check_stop()
            img = self.source.capture()
            if classify_screen(img).state == "grid":
                fp = grid_fingerprint(img)
                if last_fp is not None and fingerprint_diff(last_fp, fp) < 0.45:
                    return img
                last_fp = fp
                last_img = img
            else:
                last_fp = None
            self.sleep(0.15)
        return last_img

    def _enter_small_grid(self, img: Image.Image, layout: Any) -> None:
        """From the 6/7-column total codex, open a detail then the 8-column
        expanded codex. The user no longer has to click the first pet."""
        candidates = []
        for row in range(layout.rows):
            for col in range(layout.cols):
                cx, cy = layout.xs[col], layout.ys[row]
                sat, edge = card_stats_at(img, cx, cy)
                badge = has_owned_badge(img, cx, cy)
                candidates.append((badge, sat + edge * 4, cx, cy))
        owned = [item for item in candidates if item[0]]
        if owned:
            candidates = owned
        candidates.sort(key=lambda item: item[1], reverse=True)

        for _badge, _score, cx, cy in candidates[: max(1, layout.total)]:
            self.check_stop()
            self.source.click_ratio(cx, cy)
            self.sleep(0.45)
            current, info = self._capture()
            if info.state == "detail":
                self.source.click_ratio(*DETAIL_TOGGLE)
                self.sleep(0.50)
                back, back_info = self._capture()
                if back_info.state == "grid":
                    new_layout = detect_grid_layout(back)
                    if new_layout is not None:
                        self.grid_layout = new_layout
                        self.log(f"已展開小型圖鑑：{new_layout.cols}×{new_layout.rows}", "ok")
                    return
                # Some clients animate longer; poll briefly.
                result = self._wait_state("grid", timeout=2.0)
                if result:
                    self.grid_layout = detect_grid_layout(result[0]) or self.grid_layout
                    return
            # A locked/total card may not open; try the next one.
        raise AutomationError("無法從總圖鑑進入詳細頁；請確認圖鑑頁沒有被遮住。")

    def ensure_grid(self) -> Image.Image:
        if hasattr(self.source, "activate"):
            self.source.activate()
        img, info = self._capture()
        if isinstance(self.source, MockSource):
            if info.state == "grid":
                return self._wait_grid_stable() or img
            if info.state == "detail":
                self.source.click_ratio(*DETAIL_TOGGLE)
                result = self._wait_state("grid", timeout=max(2.0, self.timeout))
                if result:
                    return result[0]
            raise AutomationError("目前畫面不是星臨圖誌。")
        layout = detect_grid_layout(img)
        if info.state == "grid" or (layout is not None and layout.rows == 3 and layout.cols >= 5):
            # The JP total codex is 6/7 columns; first open the small expanded
            # codex (8 columns) that the scanner knows how to traverse.
            if layout is not None and layout.cols < 8:
                self.log(f"偵測到總圖鑑 {layout.cols}×{layout.rows}，自動展開小型圖鑑。")
                self._enter_small_grid(img, layout)
                img, info = self._capture()
                layout = detect_grid_layout(img)
            self.grid_layout = layout
            stable = self._wait_grid_stable()
            if stable is not None:
                self.grid_layout = detect_grid_layout(stable) or layout
                return stable
            return img
        if info.state == "detail":
            self.log("目前在星寵詳情頁，先展開圖鑑選擇。")
            self.source.click_ratio(*DETAIL_TOGGLE)
            result = self._wait_state("grid", timeout=max(2.0, self.timeout))
            if result:
                layout = detect_grid_layout(result[0])
                if layout is not None and layout.cols < 8:
                    self._enter_small_grid(result[0], layout)
                    result = self._capture()
                self.grid_layout = detect_grid_layout(result[0]) or layout
                stable = self._wait_grid_stable()
                if stable is not None:
                    self.grid_layout = detect_grid_layout(stable) or self.grid_layout
                    return stable
                return result[0]
            raise AutomationError("無法展開圖鑑選擇頁。請手動回到圖鑑頁再試。")
        raise AutomationError("目前畫面不是星臨圖誌。請先打開星臨圖誌的圖鑑選擇頁。")

    # -- single pet ------------------------------------------------------
    def scan_single(self) -> PetRecord:
        self.source.activate()
        img, info = self._capture()
        if info.state != "detail":
            raise AutomationError("目前不是星寵詳情頁。請先點開一隻星寵，再按「掃描目前星寵」。")
        header = header_crop(img)
        banner = banner_crop(img)
        self.emit("activity", text="正在辨識目前星寵…")
        composed = compose_pet_ocr(header, banner)
        result = ocr_images([composed], ["combined"], self.language)
        lines = result.get("combined", [])
        text = all_text(lines)
        number = parse_number(text)
        if not number:
            fallback = ocr_images([prepare_header(header)], ["header"], self.language)
            text = all_text(fallback.get("header", [])) + "\n" + text
            number = parse_number(text)
        if not number:
            raise AutomationError("無法辨識星寵編號。請確認編號有完整顯示，或重新截圖。")
        name = self.wiki.name(number) or parse_name(text, number)
        remaining, claimed = parse_remaining(text)
        banner_text = extract_banner(lines)
        note = ""
        if remaining is None:
            has_banner = any(marker in text for marker in ("星結", "星絆", "次數", "領取完畢", "残", "受取"))
            note = "未能辨識星結次數" if has_banner else "此頁沒有星結橫幅（可能尚未開放或不適用）"
        record = PetRecord(
            number=number,
            name=name,
            remaining=remaining,
            claimed=claimed,
            raw_banner=banner_text,
            updated_at="",
            source="manual",
            portrait="",
            note=note,
        )
        self.store.merge(record)
        self.store.save()
        self.emit("record", record=record)
        self.emit("activity", text=f"已更新 NO.{number} {name or ''}".strip())
        return record

    # -- page ------------------------------------------------------------
    def scan_page(self, page_no: int) -> ScanPageResult:
        self.check_stop()
        self.source.activate()
        grid_img = self.ensure_grid()
        preview = make_overlay(grid_img, classify_screen(grid_img))
        preview.thumbnail((1280, 720), Image.LANCZOS)
        self.emit("preview", image=preview, state="grid")
        self.emit("page_start", page=page_no)
        pending: list[dict[str, Any]] = []
        locked_slots: list[int] = []
        result = ScanPageResult(page=page_no)

        layout = None if isinstance(self.source, MockSource) else (detect_grid_layout(grid_img) or self.grid_layout)
        if layout is not None:
            rows, cols = layout.rows, layout.cols
        else:
            rows = int(self.settings.get("grid_rows", 3))
            cols = int(self.settings.get("grid_cols", 8))
        total = rows * cols
        slot = 0
        for row in range(rows):
            for col in range(cols):
                self.check_stop()
                slot += 1
                self.emit(
                    "progress",
                    page=page_no,
                    slot=slot,
                    total=total,
                    text=f"第 {page_no} 頁 · 第 {slot}/{total} 格",
                )
                checker = getattr(self.source, "is_locked_card", None)
                if layout is not None:
                    cx, cy = layout.xs[col], layout.ys[row]
                    locked = checker(row, col) if callable(checker) else is_locked_at(grid_img, cx, cy)
                    rx, ry = cx, cy
                else:
                    locked = checker(row, col) if callable(checker) else is_locked_card(grid_img, row, col)
                    px, py = cell_center(grid_img, row, col)
                    rx, ry = px / grid_img.width, py / grid_img.height
                if self.skip_locked and locked:
                    result.skipped_locked += 1
                    locked_slots.append(slot)
                    continue
                if self.skip_completed:
                    expected = self._expected_number(page_no, slot)
                    existing = self.store.get(expected) if expected else None
                    if (existing is not None and existing.remaining is not None
                            and existing.remaining <= 0):
                        self.log(f"第 {slot} 格 NO.{expected} 已領完，跳過。", "info")
                        continue
                detail = None
                for attempt in range(2):
                    self.check_stop()
                    self.source.click_ratio(rx, ry)
                    if self.turbo_mode:
                        # The game's open animation is ~0.45-0.55s; sample once
                        # at 0.52s, then fall back to state polling if it is not
                        # ready. This cuts several captures per pet.
                        self.sleep(0.52)
                        detail = self._capture()
                        if detail[1].state != "detail":
                            detail = self._wait_state("detail", timeout=min(2.0, self.timeout))
                    else:
                        detail = self._wait_state("detail", timeout=max(4.2, self.timeout))
                    if detail:
                        break
                    current, current_info = self._capture()
                    if current_info.state == "grid":
                        self.log(f"第 {slot} 格沒有開啟詳情，重試一次。", "warn")
                        continue
                    # Black/loading frames are common on the first open. Wait
                    # once more without clicking again; a second click while
                    # the detail page is animating can close it or hit a tab.
                    self.log(f"第 {slot} 格仍是 {current_info.state}，再等待載入。", "warn")
                    detail = self._wait_state("detail", timeout=max(3.0, self.timeout))
                    if detail:
                        break
                    current, current_info = self._capture()
                    if current_info.state == "grid":
                        self.log(f"第 {slot} 格仍未開啟，重試一次。", "warn")
                        continue
                    self.log(f"第 {slot} 格無法辨識詳情頁（{current_info.state}），跳過此格。", "warn")
                    break

                if not detail:
                    result.errors.append(f"第 {slot} 格無法開啟詳情")
                    try:
                        self.ensure_grid()
                    except AutomationError:
                        raise
                    continue

                detail_img, _info = detail
                # Give a successful click time to finish loading. Only a
                # confirmed grid means the click was missed; black/unknown
                # frames are normally a longer loading animation and must not
                # trigger another click.
                deadline = time.time() + max(2.8, self.timeout + 0.8)
                reclick_attempts = 0
                detail_state = "unknown"
                while True:
                    self.check_stop()
                    self.sleep(self.detail_settle)
                    try:
                        candidate = self.source.capture()
                    except AutomationError as exc:
                        if time.time() >= deadline:
                            self.log(f"第 {slot} 格等待詳細頁時截圖失敗：{exc}", "warn")
                            detail_state = "capture_error"
                            break
                        self.sleep(0.25)
                        continue
                    detail_state = classify_screen(candidate).state
                    if detail_state == "detail":
                        detail_img = candidate
                        break
                    if detail_state == "grid" and reclick_attempts < 2:
                        reclick_attempts += 1
                        self.log(
                            f"第 {slot} 格回到圖鑑，重新點擊（{reclick_attempts}/2）。",
                            "warn",
                        )
                        self.source.click_ratio(rx, ry)
                        self.sleep(0.35)
                        continue
                    if time.time() >= deadline:
                        self.log(
                            f"第 {slot} 格等待詳細頁逾時（最後狀態：{detail_state}）。",
                            "warn",
                        )
                        break
                    # Loading, fade, black frame: wait rather than clicking
                    # the card again.
                    self.sleep(0.22)
                if detail_state != "detail":
                    result.errors.append(f"第 {slot} 格詳細頁消失／逾時")
                    try:
                        self.ensure_grid()
                    except AutomationError:
                        raise
                    continue
                if slot == 1 or slot % 4 == 0:
                    preview = make_overlay(detail_img, classify_screen(detail_img))
                    preview.thumbnail((1280, 720), Image.LANCZOS)
                    self.emit("preview", image=preview, state="detail")
                number_hint = ""
                try:
                    existing = self._find_by_slot(page_no, slot)
                    number_hint = existing.number if existing else ""
                except Exception:
                    number_hint = ""
                pending.append(
                    {
                        "slot": slot,
                        "row": row,
                        "col": col,
                        "header": header_crop(detail_img),
                        "banner": banner_crop(detail_img),
                        "panel": panel_crop(detail_img),
                        "label": prepare_label(
                            label_crop_at(grid_img, rx, ry) if layout is not None
                            else label_crop(grid_img, row, col)
                        ),
                        "number_hint": number_hint,
                    }
                )

                self.source.click_ratio(*DETAIL_TOGGLE)
                if self.turbo_mode:
                    self.sleep(0.38)
                    back = self._capture()
                    returned = back if back[1].state == "grid" else self._wait_state("grid", timeout=min(1.8, self.timeout))
                    if returned:
                        self.sleep(0.06)
                else:
                    returned = self._wait_state("grid", timeout=max(2.0, self.timeout))
                if not returned:
                    # One retry helps when the first click lands during an animation.
                    self.source.click_ratio(*DETAIL_TOGGLE)
                    if not self._wait_state("grid", timeout=2.0):
                        raise AutomationError("無法從星寵詳情回到圖鑑選擇。請手動回到圖鑑頁後再試。")
                if not self.turbo_mode:
                    if self.fast_mode:
                        self.sleep(0.16)
                    else:
                        self._wait_grid_stable()

        if locked_slots:
            removed = self.store.remove_slots(page_no, locked_slots)
            if removed:
                self.log(
                    f"第 {page_no} 頁有 {len(removed)} 筆舊紀錄位於未解鎖格，已移除。",
                    "warn",
                )

        self.emit("activity", text=f"第 {page_no} 頁拍攝完成，正在辨識 {len(pending)} 隻星寵…")
        result.pets = self._ocr_pending(page_no, pending, result)
        self.page_count += 1
        self.emit(
            "page_done",
            page=page_no,
            records=result.pets,
            skipped=result.skipped_locked,
            errors=list(result.errors),
        )
        return result

    def _find_by_slot(self, page_no: int, slot: int) -> PetRecord | None:
        for pet in self.store.pets.values():
            if pet.page == page_no and pet.slot == slot:
                return pet
        return None

    def _expected_number(self, page_no: int, slot: int) -> str:
        rows = int(self.settings.get("grid_rows", 3))
        cols = int(self.settings.get("grid_cols", 8))
        index = (page_no - 1) * rows * cols + (slot - 1)
        ordered = self.wiki.ordered_numbers()
        if index < 0 or index >= len(ordered):
            return ""
        return ordered[index]

    def _ocr_pending(self, page_no: int, pending: list[dict[str, Any]], result: ScanPageResult) -> list[PetRecord]:
        if not pending:
            return []
        images = []
        names = []
        for item in pending:
            images.append(compose_pet_ocr(item["header"], item["banner"]))
            names.append(f"p{page_no}_s{item['slot']}_combined")
        try:
            ocr_result = ocr_images(images, names, self.language)
        except OcrError as exc:
            raise AutomationError(str(exc)) from exc

        records: list[PetRecord] = []
        failed_numbers: list[dict[str, Any]] = []
        for item in pending:
            lines = ocr_result.get(f"p{page_no}_s{item['slot']}_combined", [])
            text = all_text(lines)
            number = parse_number(text)
            expected = self._expected_number(page_no, int(item["slot"]))
            if expected:
                if not number:
                    number = expected
                    self.log(f"第 {item['slot']} 格編號未讀到，依 wiki 順序補回 NO.{expected}。", "warn")
                elif number != expected and number.rstrip("ABC") == expected.rstrip("ABC"):
                    # The JP UI often renders the A suffix very small; OCR
                    # reads NO.49A as NO.49 / NO.61A as NO.61. The codex order
                    # disambiguates the two variants without trusting the
                    # count from the wrong card.
                    self.log(f"第 {item['slot']} 格編號 NO.{number} 修正為 NO.{expected}。", "warn")
                    number = expected
            if not number:
                failed_numbers.append(item)
                continue
            name = self.wiki.name(number) or parse_name(text, number)
            remaining, claimed = parse_remaining(text)
            has_banner = any(marker in text for marker in ("星結", "星絆", "次數", "領取完畢", "残", "受取"))
            note = ""
            if remaining is None:
                note = "未能辨識星結次數，已保留上一次結果" if has_banner else "此頁沒有星結橫幅（可能尚未開放或不適用）"

            record = PetRecord(
                number=number,
                name=name,
                remaining=remaining,
                claimed=claimed,
                tasks=[],
                raw_banner=extract_banner(lines),
                page=page_no,
                slot=int(item["slot"]),
                portrait="",
                updated_at="",
                source="auto",
                note=note,
            )
            records.append(record)

        if failed_numbers:
            records.extend(self._retry_numbers(page_no, failed_numbers, ocr_result))

        # If a banner was unreadable, retry with a larger crop and the whole
        # right-hand panel. This only runs for the rare failed pets.
        failed_banners = [record for record in records if record.remaining is None]
        if failed_banners:
            self.log(f"有 {len(failed_banners)} 隻星結次數讀取失敗，改用放大橫幅／右側面板重試。", "warn")
            pending_by_slot = {int(item["slot"]): item for item in pending}
            extra_images = []
            extra_names = []
            for record in failed_banners:
                item = pending_by_slot.get(record.slot)
                if not item:
                    continue
                banner_large = item["banner"].convert("RGB")
                banner_large = banner_large.resize(
                    (banner_large.width * 2, banner_large.height * 2), Image.LANCZOS
                )
                extra_images.append(ImageOps.autocontrast(banner_large, cutoff=1))
                extra_names.append(f"p{page_no}_s{record.slot}_banner2")
                extra_images.append(item["panel"].convert("RGB"))
                extra_names.append(f"p{page_no}_s{record.slot}_panel")
            try:
                retry = ocr_images(extra_images, extra_names, self.language)
            except OcrError:
                retry = {}
            for record in failed_banners:
                banner_lines = retry.get(f"p{page_no}_s{record.slot}_banner2", [])
                panel_lines = retry.get(f"p{page_no}_s{record.slot}_panel", [])
                text = all_text(banner_lines) + "\n" + all_text(panel_lines)
                remaining, claimed = parse_remaining(text)
                if remaining is not None:
                    record.remaining = remaining
                    record.claimed = claimed
                    record.note = ""
                    record.raw_banner = extract_banner(banner_lines) or extract_banner(panel_lines)
                    self.log(f"重試成功：NO.{record.number} 剩餘 {remaining} 次。", "ok")

        # A missing banner is meaningful: NO.12A has no star-bond bar, so an
        # old value previously misread from "0/10" must not survive the merge.
        clear_numbers = []
        for record in records:
            if record.remaining is not None or record.raw_banner:
                continue
            if "沒有星結橫幅" not in (record.note or ""):
                continue
            existing = self.store.get(record.number)
            if existing is not None and existing.source == "manual":
                # A manual progress update is authoritative; an OCR miss must
                # not erase it.
                continue
            clear_numbers.append(record.number)
        if clear_numbers:
            removed = self.store.remove_numbers(clear_numbers)
            if removed:
                self.log(f"清除 {len(removed)} 筆沒有星結橫幅的舊數值。", "warn")

        self.store.merge_many(records)
        self.scanned_count += len(records)
        return records

    def _retry_numbers(
        self,
        page_no: int,
        items: list[dict[str, Any]],
        previous: dict[str, list[Any]],
    ) -> list[PetRecord]:
        self.log(f"有 {len(items)} 隻編號辨識失敗，改用英文 OCR 與卡片標籤重試。", "warn")
        images = []
        names = []
        for item in items:
            images.append(prepare_header(item["header"]))
            names.append(f"p{page_no}_s{item['slot']}_h_en")
            images.append(item["label"])
            names.append(f"p{page_no}_s{item['slot']}_label_en")
        try:
            retry = ocr_images(images, names, "en-US")
        except OcrError:
            retry = {}
        records: list[PetRecord] = []
        for item in items:
            header_text = all_text(retry.get(f"p{page_no}_s{item['slot']}_h_en", []))
            label_text = all_text(retry.get(f"p{page_no}_s{item['slot']}_label_en", []))
            number = parse_number(header_text) or parse_number(label_text) or str(item.get("number_hint") or "")
            if not number:
                self.log(f"第 {item['slot']} 格無法辨識編號，已跳過。", "error")
                continue
            combined_lines = previous.get(f"p{page_no}_s{item['slot']}_combined", [])
            combined_text = all_text(combined_lines)
            remaining, claimed = parse_remaining(combined_text)
            records.append(
                PetRecord(
                    number=number,
                    name=self.wiki.name(number) or parse_name(header_text, number),
                    remaining=remaining,
                    claimed=claimed,
                    raw_banner=extract_banner(combined_lines),
                    page=page_no,
                    slot=int(item["slot"]),
                    updated_at="",
                    source="auto",
                    note="" if remaining is not None else "未能辨識星結次數，已保留上一次結果",
                )
            )
        return records

    # -- page turning ----------------------------------------------------
    def turn_page(self) -> bool:
        self.check_stop()
        before_img = self.ensure_grid()
        before = grid_fingerprint(before_img)
        self.source.click_ratio(*GRID_NEXT)
        end = time.time() + max(2.2, self.timeout)
        last = before
        while time.time() < end:
            self.check_stop()
            self.sleep(0.2)
            current_img = self.source.capture()
            info = classify_screen(current_img)
            if info.state != "grid":
                continue
            last = grid_fingerprint(current_img)
            if fingerprint_diff(before, last) >= 3.2:
                self._wait_grid_stable()
                return True
        # A second click can rescue a click that landed mid-animation.
        self.source.click_ratio(*GRID_NEXT)
        end = time.time() + 2.0
        while time.time() < end:
            self.check_stop()
            self.sleep(0.2)
            current_img = self.source.capture()
            if classify_screen(current_img).state != "grid":
                continue
            last = grid_fingerprint(current_img)
            if fingerprint_diff(before, last) >= 3.2:
                self._wait_grid_stable()
                return True
        return False

    def scan_all(self, start_page: int = 1) -> dict[str, Any]:
        pages_done = 0
        total_pets = 0
        errors: list[str] = []
        stopped = False
        max_pages = max(1, int(self.settings.get("max_pages", 20)))
        auto_next = bool(self.settings.get("auto_next_page", True))
        try:
            self.ensure_grid()
            for offset in range(max_pages):
                page_no = start_page + offset
                result = self.scan_page(page_no)
                pages_done += 1
                total_pets += len(result.pets)
                errors.extend(result.errors)
                if not auto_next:
                    break
                if offset == max_pages - 1:
                    break
                self.emit("activity", text=f"第 {page_no} 頁完成，翻到下一頁…")
                if not self.turn_page():
                    self.log("已到圖鑑最後一頁。")
                    break
        except ScanStopped:
            stopped = True
            self.log("已停止掃描。", "warn")
        return {
            "pages": pages_done,
            "pets": total_pets,
            "errors": errors,
            "stopped": stopped,
        }
