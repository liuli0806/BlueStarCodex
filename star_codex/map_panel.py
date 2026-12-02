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
        self.header.pack(fill="x", padx=s(24), pady=(s(14), s(8)))
        title_wrap = tk.Frame(self.header, bg=theme.BG)
        title_wrap.pack(side="left", anchor="w")
        tk.Label(
            title_wrap, text="即時地圖", bg=theme.BG, fg=theme.INK,
            font=f(23, "bold"),
        ).pack(anchor="w")
        tk.Label(
            title_wrap, text="即時定位、互動點位、路線與掃圖；星結掃描時會自動暫停。",
            bg=theme.BG, fg=theme.MUTED, font=f(9.5),
        ).pack(anchor="w", pady=(s(2), 0))
        self.status_var = tk.StringVar(value="尚未啟動")
        tk.Label(
            self.header, textvariable=self.status_var, bg=theme.BG, fg=theme.MUTED,
            font=f(8.5),
        ).pack(side="left", padx=(s(16), 0), anchor="s", pady=(0, s(4)))
        tk.Label(
            self.header, text="APbetterMap · 非官方 · 個人非商業使用", bg=theme.BG,
            fg=theme.MUTED_LIGHT, font=f(7.8),
        ).pack(side="right", anchor="s", pady=(0, s(4)))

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

            from bsm import star_sync, ui as map_ui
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
            original_palette = map_ui.set_palette
            map_ui.set_palette = lambda _name: original_palette("starlight")
            try:
                self.window = MapWindow(
                    self.host, settings, self.worker, lambda maps: None,
                    self.hotkey, self.done_hotkey,
                )
            finally:
                map_ui.set_palette = original_palette
            self.window.store.data["theme"] = "starlight"
            self._localize(self.host)
            self.after(300, lambda: self._localize(self.host))
            self.loading.place_forget()
            self.status_var.set("地圖已載入")
        except Exception as exc:  # noqa: BLE001 - show the map error, keep the app alive
            self._error = str(exc)
            self.status_var.set("地圖載入失敗")
            self.loading.configure(text=f"地圖載入失敗\n{exc}")
            self.loading.place(relx=0.5, rely=0.5, anchor="center")

    def _localize(self, widget: tk.Misc) -> None:
        """Convert the upstream Simplified UI labels to Traditional."""
        try:
            from opencc import OpenCC

            converter = OpenCC("s2t")
        except Exception:
            return

        def visit(item: tk.Misc) -> None:
            try:
                text = item.cget("text")
            except (tk.TclError, TypeError):
                text = None
            if isinstance(text, str) and text.strip():
                try:
                    item.configure(text=converter.convert(text))
                except tk.TclError:
                    pass
            try:
                variable = item.cget("textvariable")
            except (tk.TclError, TypeError):
                variable = ""
            if variable:
                try:
                    value = item.getvar(variable)
                    if isinstance(value, str) and value:
                        item.setvar(variable, converter.convert(value))
                except (tk.TclError, TypeError):
                    pass
            # APbetterMap's custom Canvas controls cache their labels in
            # Python attributes; convert those too or paint() will restore
            # Simplified text on the next hover/resize.
            for attr in ("label", "text"):
                value = getattr(item, attr, None)
                if isinstance(value, str) and value:
                    setattr(item, attr, converter.convert(value))
            if item.winfo_class() == "Canvas":
                for canvas_item in item.find_all():
                    try:
                        text = item.itemcget(canvas_item, "text")
                    except tk.TclError:
                        continue
                    if text:
                        try:
                            item.itemconfigure(canvas_item, text=converter.convert(text))
                        except tk.TclError:
                            pass
                paint = getattr(item, "paint", None)
                if callable(paint):
                    try:
                        paint()
                    except tk.TclError:
                        pass
            rows = getattr(item, "rows", None)
            if rows and hasattr(item, "set_rows"):
                try:
                    from dataclasses import replace
                    item.set_rows(
                        tuple(replace(row, label=converter.convert(row.label)) for row in rows),
                        getattr(item, "selected", None),
                    )
                except (tk.TclError, TypeError):
                    pass
            for child in item.winfo_children():
                visit(child)

        visit(widget)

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
