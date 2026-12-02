"""Embed APbetterMap's Tkinter MapWindow inside BlueStarCodex.

The upstream window expects a Tk root. We pass a Frame whose window-oriented
methods are no-ops or delegated to the real root; all widgets still parent to
the frame, so the complete map UI lives inside our tab.
"""
from __future__ import annotations

import importlib.util
import sys
import threading
import tkinter as tk
from pathlib import Path
from typing import Any, Callable

from . import theme
from .widgets import s, f

APP_DIR = Path(__file__).resolve().parents[1]
BUNDLE = Path(getattr(sys, "_MEIPASS", APP_DIR))
VENDOR = BUNDLE / "vendor" / "APbetterMap"


class MapHost(tk.Frame):
    def __init__(self, master: tk.Misc, app_root: tk.Misc) -> None:
        super().__init__(master, bg="#111820")
        self.app_root = app_root
        self.title = lambda *a, **k: None
        self.geometry = lambda *a, **k: None
        self.minsize = lambda *a, **k: None
        self.wm_attributes = lambda *a, **k: None
        self.protocol = lambda *a, **k: None
        self.report_callback_exception = lambda *a, **k: None
        self.after = app_root.after
        self.bind = app_root.bind
        self.state = app_root.state


class MapPanel(tk.Frame):
    """Lazy loader for the embedded APbetterMap map."""

    def __init__(self, master: tk.Misc, app_root: tk.Misc, scanning: Callable[[], bool]) -> None:
        super().__init__(master, bg=theme.BG)
        self.app_root = app_root
        self.is_scanning = scanning
        self.window: Any = None
        self.worker: Any = None
        self.hotkey: Any = None
        self.done_hotkey: Any = None
        self._thread: threading.Thread | None = None
        self._started = False
        self._error: str | None = None

        self.header = tk.Frame(self, bg=theme.BG)
        self.header.pack(fill="x", padx=s(24), pady=(s(18), s(8)))
        tk.Label(
            self.header, text="即時地圖", bg=theme.BG, fg=theme.INK,
            font=f(17, "bold"),
        ).pack(side="left")
        self.status_var = tk.StringVar(value="尚未啟動")
        tk.Label(
            self.header, textvariable=self.status_var, bg=theme.BG, fg=theme.MUTED,
            font=f(8.5),
        ).pack(side="left", padx=(s(12), 0))
        tk.Label(
            self.header, text="APbetterMap · 非官方 · 個人非商業使用", bg=theme.BG,
            fg=theme.MUTED_LIGHT, font=f(7.8),
        ).pack(side="right")

        self.body = tk.Frame(self, bg="#111820", highlightthickness=0)
        self.body.pack(fill="both", expand=True, padx=s(24), pady=(0, s(18)))

        self.loading = tk.Label(
            self.body,
            text="按一下「載入地圖」開始\n第一次載入會建立地圖快取，可能需要幾秒。",
            bg="#111820", fg="#A8B7C7", font=f(11), justify="center",
        )
        self.loading.place(relx=0.5, rely=0.5, anchor="center")
        self.load_button = tk.Button(
            self.body, text="載入地圖", command=self.start,
            bg=theme.TEAL, fg="white", activebackground=theme.TEAL_DARK,
            activeforeground="white", relief="flat", bd=0,
            font=f(9.5, "bold"), padx=s(20), pady=s(8), cursor="hand2",
        )
        self.load_button.place(relx=0.5, y=s(260), anchor="center")

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self.loading.configure(text="正在載入 APbetterMap…")
        self.load_button.place_forget()
        self.status_var.set("載入中…")
        self.after(40, self._do_start)

    def _do_start(self) -> None:
        try:
            if not VENDOR.is_dir():
                raise RuntimeError("找不到 vendor/APbetterMap")
            if str(VENDOR) not in sys.path:
                sys.path.insert(0, str(VENDOR))

            from bsm import star_sync
            from bsm.config import load
            from bsm.hotkey import GlobalHotkey
            from bsm.ui import MapWindow

            from .config import DATA_DIR
            star_sync.BRIDGE = DATA_DIR / "star_progress.json"

            spec = importlib.util.spec_from_file_location("apbetter_app", VENDOR / "app.py")
            if spec is None or spec.loader is None:
                raise RuntimeError("無法載入 APbetterMap app.py")
            apapp = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(apapp)

            self.host = MapHost(self.body, self.app_root)
            self.host.pack(fill="both", expand=True)
            settings = load()
            self.worker = apapp.LiveWorker(float(settings["hz"]), None)
            self.worker.prefer = settings.get("last_region")
            if self.is_scanning():
                self.worker.pause.set()
            self._thread = threading.Thread(
                target=self.worker.run, daemon=True, name="apbettermap-live"
            )
            self._thread.start()
            self.hotkey = GlobalHotkey()
            self.done_hotkey = GlobalHotkey(binding_id=2)
            self.window = MapWindow(
                self.host, settings, self.worker, lambda maps: None,
                self.hotkey, self.done_hotkey,
            )
            self.loading.place_forget()
            self.status_var.set("地圖已載入")
        except Exception as exc:  # noqa: BLE001 - show the map error, keep the app alive
            self._error = str(exc)
            self.status_var.set("地圖載入失敗")
            self.loading.configure(text=f"地圖載入失敗\n{exc}")
            self.loading.place(relx=0.5, rely=0.5, anchor="center")

    def pause(self) -> None:
        if self.worker is not None:
            self.worker.pause.set()
            self.status_var.set("星結掃描中，小地圖暫停")

    def resume(self) -> None:
        if self.worker is not None:
            self.worker.pause.clear()
            self.status_var.set("小地圖已恢復")

    def close(self) -> None:
        # Do not call MapWindow.close() here: it destroys its host Frame, and
        # the app's root.destroy() would then try to destroy that Tcl command
        # set a second time. Stop the worker/hotkeys and let root.destroy()
        # tear down the embedded widgets once.
        try:
            if self.worker is not None:
                self.worker.stop.set()
            if self.hotkey is not None:
                self.hotkey.stop()
            if self.done_hotkey is not None:
                self.done_hotkey.stop()
        except Exception:
            pass
        self.window = None
        self.worker = None
