"""Embed APbetterMap's Tkinter MapWindow inside BlueStarCodex.

The upstream window expects a Tk root. We pass a Frame whose window-oriented
methods are no-ops or delegated to the real root; all widgets still parent to
the frame, so the complete map UI lives inside our tab.
"""
from __future__ import annotations

import importlib.util
import re
import shutil
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable

from . import theme
from .config import DATA_DIR
from .widgets import PillButton, f, s

APP_DIR = Path(__file__).resolve().parents[1]
BUNDLE = Path(getattr(sys, "_MEIPASS", APP_DIR))
VENDOR = BUNDLE / "vendor" / "APbetterMap"


class MapHost(tk.Frame):
    def __init__(self, master: tk.Misc, app_root: tk.Misc) -> None:
        super().__init__(master, bg=theme.BG)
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
        self._focus_pending: tuple[str, dict[str, Any]] | None = None
        self._name_numbers: dict[str, str] | None = None
        self._portrait_cache: dict[str, str | None] = {}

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
        self.header_status = tk.Label(
            self.header, textvariable=self.status_var, bg=theme.BG, fg=theme.MUTED,
            font=f(8.5),
        )
        self.header_status.pack(side="left", padx=(s(16), 0), anchor="s", pady=(0, s(4)))
        tk.Label(
            self.header, text="APbetterMap · 非官方 · 個人非商業使用", bg=theme.BG,
            fg=theme.MUTED_LIGHT, font=f(7.8),
        ).pack(side="right", anchor="s", pady=(0, s(4)))

        self.body = tk.Frame(
            self, bg=theme.BG, highlightbackground=theme.LINE, highlightthickness=1,
        )
        self.body.pack(fill="both", expand=True, padx=s(24), pady=(0, s(18)))

        self.loading = tk.Label(
            self.body,
            text="按一下「載入地圖」開始\n第一次載入會建立地圖快取，可能需要幾秒。",
            bg=theme.BG, fg=theme.MUTED, font=f(11), justify="center",
        )
        self.loading.place(relx=0.5, rely=0.5, anchor="center")
        self.load_button = tk.Button(
            self.body, text="載入地圖", command=self.start,
            bg=theme.TEAL, fg="white", activebackground=theme.TEAL_DARK,
            activeforeground="white", relief="flat", bd=0,
            font=f(9.5, "bold"), padx=s(20), pady=s(8), cursor="hand2",
        )
        self.load_button.place(relx=0.5, y=s(260), anchor="center")
        self._localize_job = None
        self._toolbar = None
        self._active_menu = None
        self._tools_popup = None
        self._tools_panel = None
        self._tools_dialog = None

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
            if self.window.zoom < 0.15:
                self.window.zoom = 0.2
                self.window.preview_zoom = None
            self.window.store.data["theme"] = "starlight"
            self.window.portrait_provider = self._portrait_for_point
            self.window.caught_provider = self._is_point_caught
            # The upstream defaults hide the kibo layers. The integrated map
            # is a kibo location map, so turn those labels on explicitly.
            try:
                from bsm.poi import CATEGORIES

                filters = self.window.store.data["filters"]
                for label, (_icon, _color, _enabled) in CATEGORIES.items():
                    # "可捕捉奇波" is the actual capture-point layer. The
                    # candidate/ordinary-biological layers contain hundreds of
                    # duplicate spawn paths; leave those opt-in.
                    filters[label] = label == "可捕捉奇波"
            except Exception:
                pass
            # Show the full kibo map by default; caught pets are still
            # visually distinguishable (portrait ring + optional filter).
            self.window.only_unfinished_kibo.set(False)
            self.window.store.data["only_unfinished_kibo"] = False
            self.window.update_kibo_filter_label()
            self.window.layers_changed()
            self.window.request_draw()
            # Status updates are frequent; convert at the source so the user
            # never sees a Simplified flash before the periodic localize pass.
            original_status_set = self.window.status.set

            def traditional_status(value: Any) -> None:
                original_status_set(self._to_traditional(str(value)))

            self.window.status.set = traditional_status
            # Replace APbetterMap's dense toolbar/status with the app's own
            # compact toolbar, and start with the POI sidebar collapsed.
            try:
                self.window.top.pack_forget()
                self.window.status_bar.pack_forget()
            except (AttributeError, tk.TclError):
                pass
            self.window.store.data["collapsed"] = True
            self.window.layout_sidebar()
            self._build_toolbar()
            self._localize(self.host)
            self._localize_job = self.after(300, self._localize_loop)
            self.after(300, self._fit_map)
            self.after(1500, self._fit_map)
            self.after(800, self._fit_after_load)
            self.loading.place_forget()
            self.status_var.set("地圖已載入")
            if hasattr(self, "map_status_var"):
                self.map_status_var.set("已就緒")
            if self._focus_pending is not None:
                self.after(250, self._apply_focus)
        except Exception as exc:  # noqa: BLE001 - show the map error, keep the app alive
            self._error = str(exc)
            self.status_var.set("地圖載入失敗")
            self.loading.configure(text=f"地圖載入失敗\n{exc}")
            self.loading.place(relx=0.5, rely=0.5, anchor="center")

    def _build_toolbar(self) -> None:
        if self._toolbar is not None or self.window is None:
            return
        if hasattr(self, "header_status"):
            self.header_status.pack_forget()
        bar = self._toolbar = tk.Frame(
            self, bg=theme.CARD, highlightbackground=theme.LINE, highlightthickness=1,
        )
        bar.pack(fill="x", padx=s(24), pady=(0, s(8)), before=self.body)
        inner = tk.Frame(bar, bg=theme.CARD)
        inner.pack(fill="x", padx=s(10), pady=s(7))

        tk.Label(inner, text="區域", bg=theme.CARD, fg=theme.MUTED, font=f(8.2)).pack(side="left")
        choices = {"auto": "自動", "xysg": "新芽山谷", "fls": "弗利斯城邦", "xll": "夏露露村"}
        self.region_var = tk.StringVar(value=choices.get(self.window.choice, "自動"))
        region = ttk.Combobox(
            inner, textvariable=self.region_var, values=list(choices.values()),
            state="readonly", width=10, font=f(8.5),
        )
        region.pack(side="left", padx=(s(6), s(12)))
        reverse = {label: key for key, label in choices.items()}
        region.bind("<<ComboboxSelected>>", lambda _e: self.window.choose(reverse.get(self.region_var.get(), "auto")))

        self.follow_btn = PillButton(
            inner, "跟隨中" if self.window.follow else "已暫停跟隨",
            self._toggle_follow, variant="secondary", height=30, font_size=8.5,
            parent_bg=theme.CARD,
        )
        self.follow_btn.pack(side="left", padx=(0, s(6)))
        PillButton(
            inner, "回到位置", self.window.recenter, variant="secondary",
            height=30, font_size=8.5, parent_bg=theme.CARD,
        ).pack(side="left", padx=(0, s(6)))
        self.tools_btn = PillButton(
            inner, "☰ 功能選單", self._open_tools_menu, variant="primary",
            height=30, font_size=8.5, parent_bg=theme.CARD,
        )
        self.tools_btn.pack(side="left", padx=(0, s(6)))

        # Hidden widgets kept for existing label-update methods; every action
        # is available from the one always-visible 功能選單 button.
        self.points_btn = PillButton(
            inner, "顯示點位", self._toggle_sidebar, variant="secondary",
            height=30, font_size=8.5, parent_bg=theme.CARD,
        )
        self.kibo_btn = PillButton(
            inner, "未捕捉", self._toggle_kibo, variant="secondary",
            height=30, font_size=8.5, parent_bg=theme.CARD,
        )
        self.route_btn = PillButton(
            inner, f"路線：{self.window.route_label()}", self._open_route_menu,
            variant="secondary", height=30, font_size=8.5, parent_bg=theme.CARD,
        )
        self.draw_btn = PillButton(
            inner, "畫線", self.window.toggle_draw_mode, variant="secondary",
            height=30, font_size=8.5, parent_bg=theme.CARD,
        )

        self.map_status_var = tk.StringVar(value=self.status_var.get())
        tk.Label(
            inner, textvariable=self.map_status_var, bg=theme.CARD, fg=theme.MUTED,
            font=f(8.2),
        ).pack(side="right")
        self.window.status.trace_add(
            "write", lambda *_: self.map_status_var.set(self._to_traditional(self.window.status.get()))
        )

    def _to_traditional(self, text: str) -> str:
        try:
            from opencc import OpenCC

            if not hasattr(self, "_opencc"):
                self._opencc = OpenCC("s2t")
            return self._opencc.convert(text)
        except Exception:
            return text

    def _toggle_follow(self) -> None:
        if self.window is None:
            return
        self.window.toggle_follow()
        self.follow_btn.set_text("跟隨中" if self.window.follow else "已暫停跟隨")

    def _toggle_sidebar(self) -> None:
        if self.window is None:
            return
        self.window.toggle_sidebar()
        self.points_btn.set_text("隱藏點位" if not self.window.store.data.get("collapsed") else "顯示點位")

    def _import_route_image(self) -> None:
        if self.window is None:
            return
        path = filedialog.askopenfilename(
            parent=self, title="匯入路線圖到目前路線格",
            filetypes=[("路線圖", "*.png *.jpg *.jpeg *.webp"), ("所有檔案", "*.*")],
        )
        if not path:
            return
        slot = self.window.route_choice.get() or "1"
        target_dir = DATA_DIR / "routes"
        target_dir.mkdir(parents=True, exist_ok=True)
        suffix = Path(path).suffix.lower() or ".png"
        target = target_dir / f"{self.window.region}_slot{slot}{suffix}"
        try:
            shutil.copy2(path, target)
            self.window.set_route_slot_image(slot, str(target), Path(path).stem)
            self.route_btn.set_text(f"路線：{self.window.route_label()}")
            self.status_var.set(f"路線圖已匯入路線 {slot}")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("匯入路線圖失敗", str(exc), parent=self)

    def _clear_route_slot(self) -> None:
        if self.window is None:
            return
        slot = self.window.route_choice.get()
        if not slot:
            messagebox.showinfo("清空路線格", "目前是關閉狀態，請先選一個路線格。", parent=self)
            return
        if not messagebox.askyesno("清空路線格", f"清空路線 {slot} 的圖片？", parent=self):
            return
        self.window.clear_route_slot(slot)
        self.route_btn.set_text(f"路線：{self.window.route_label()}")

    def _export_route_image(self) -> None:
        if self.window is None:
            return
        source = self.window.current_route_path()
        if source is None or not Path(source).exists():
            messagebox.showinfo("匯出路線圖", "目前路線格沒有可匯出的路線圖。", parent=self)
            return
        path = filedialog.asksaveasfilename(
            parent=self, title="匯出目前路線圖", defaultextension=".png",
            filetypes=[("PNG 路線圖", "*.png"), ("所有檔案", "*.*")],
            initialfile=f"{self.window.region}_route{self.window.route_choice.get()}.png",
        )
        if not path:
            return
        try:
            shutil.copy2(source, path)
            self.status_var.set("路線圖已匯出")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("匯出路線圖失敗", str(exc), parent=self)

    def _make_route_menu(self) -> tk.Menu:
        menu = tk.Menu(
            self, tearoff=0, bg=theme.CARD, fg=theme.INK,
            activebackground=theme.TEAL_SOFT, activeforeground=theme.INK,
        )
        for key, label in self.window.route_options():
            menu.add_command(
                label=("✓ " if key == self.window.route_choice.get() else "   ") + label,
                command=lambda value=key: self._choose_route(value),
            )
        menu.add_separator()
        menu.add_command(label="顯示／隱藏點位", command=self._toggle_sidebar)
        menu.add_command(label="切換未捕捉", command=self._toggle_kibo)
        menu.add_command(label="重設地圖縮放", command=self._reset_map_view)
        menu.add_command(label="畫線／結束畫線", command=self.window.toggle_draw_mode)
        menu.add_command(label="懸浮小地圖", command=self.window.open_overlay_card)
        menu.add_separator()
        menu.add_command(label="匯入路線圖到目前格…", command=self._import_route_image)
        menu.add_command(label="匯出目前格路線圖…", command=self._export_route_image)
        menu.add_command(label="清空目前路線格", command=self._clear_route_slot)
        menu.add_command(label="匯入繪製路線 JSON…", command=self._import_routes)
        menu.add_command(label="匯出繪製路線 JSON…", command=self._export_routes)
        return menu

    def _popup_menu(self, menu: tk.Menu, button: tk.Misc) -> None:
        # Keep a Python reference; otherwise the local Menu can be collected
        # immediately after tk_popup() and never appears on some Tk builds.
        self._active_menu = menu
        menu.bind("<Unmap>", lambda _e: self._forget_menu(), add="+")
        menu.bind("<Destroy>", lambda _e: self._forget_menu(), add="+")
        try:
            x = button.winfo_rootx()
            y = button.winfo_rooty() + button.winfo_height()
            # post() keeps the menu mapped without relying on the transient
            # native grab that some Windows/Tk DPI combinations drop.
            menu.post(x, y)
        except tk.TclError:
            self._forget_menu()

    def _forget_menu(self) -> None:
        self._active_menu = None

    def _open_route_menu(self) -> None:
        self._open_tools_menu()

    def _open_tools_menu(self) -> None:
        if self.window is None:
            return
        if self._tools_dialog is not None:
            try:
                self._tools_dialog.lift()
                return
            except tk.TclError:
                self._tools_dialog = None
        self._show_tools_dialog()

    def _close_tools_dialog(self) -> None:
        dialog, self._tools_dialog = self._tools_dialog, None
        if dialog is not None:
            try:
                dialog.destroy()
            except tk.TclError:
                pass

    def _show_tools_dialog(self) -> None:
        # Deliberately NOT a Toplevel: some Windows/Tk DPI combinations clamp
        # new top-level windows to a tiny size. Place an in-app overlay with
        # explicit dimensions so it cannot be resized by the window manager.
        overlay = tk.Frame(
            self, bg=theme.CARD, highlightbackground=theme.TEAL,
            highlightthickness=2,
        )
        self._tools_dialog = overlay
        body = tk.Frame(overlay, bg=theme.CARD)
        body.pack(fill="both", expand=True, padx=s(16), pady=s(12))

        title = tk.Frame(body, bg=theme.CARD)
        title.pack(fill="x", pady=(0, s(8)))
        tk.Label(
            title, text="繪製與路線", bg=theme.CARD, fg=theme.INK,
            font=f(13, "bold"), anchor="w",
        ).pack(side="left")
        close = tk.Label(
            title, text="✕", bg=theme.CARD, fg=theme.MUTED,
            font=f(12, "bold"), cursor="hand2",
        )
        close.pack(side="right")
        close.bind("<ButtonRelease-1>", lambda _e: self._close_tools_dialog())

        tk.Label(
            body, text="路線圖", bg=theme.CARD, fg=theme.MUTED,
            font=f(9, "bold"), anchor="w",
        ).pack(fill="x", pady=(0, s(4)))
        route_row = tk.Frame(body, bg=theme.CARD)
        route_row.pack(fill="x", pady=(0, s(10)))
        for key, label in self.window.route_options():
            text = "關閉" if key == "" else f"路線 {key}"
            tk.Button(
                route_row, text=text, command=lambda value=key: self._dialog_route(value),
                relief="flat", bd=0, bg=theme.BG_SOFT, fg=theme.INK,
                activebackground=theme.TEAL_SOFT, activeforeground=theme.INK,
                font=f(8.5), padx=s(9), pady=s(4), cursor="hand2",
            ).pack(side="left", padx=(0, s(4)))

        tk.Label(
            body, text="工具", bg=theme.CARD, fg=theme.MUTED,
            font=f(9, "bold"), anchor="w",
        ).pack(fill="x", pady=(0, s(4)))
        actions = tk.Frame(body, bg=theme.CARD)
        actions.pack(fill="both", expand=True)
        specs = [
            ("畫線／結束", self.window.toggle_draw_mode),
            ("顯示／隱藏點位", self._toggle_sidebar),
            ("切換未捕捉", self._toggle_kibo),
            ("重設縮放", self._reset_map_view),
            ("懸浮小地圖", self.window.open_overlay_card),
            ("匯入路線圖", self._import_route_image),
            ("匯出路線圖", self._export_route_image),
            ("清空路線格", self._clear_route_slot),
            ("匯入繪製 JSON", self._import_routes),
            ("匯出繪製 JSON", self._export_routes),
        ]
        for index, (label, command) in enumerate(specs):
            tk.Button(
                actions, text=label, command=lambda cmd=command: self._dialog_action(cmd),
                relief="flat", bd=0, bg=theme.CARD, fg=theme.INK_SOFT,
                activebackground=theme.TEAL_SOFT, activeforeground=theme.INK,
                font=f(8.8), padx=s(8), pady=s(5), cursor="hand2", anchor="w",
            ).grid(row=index // 2, column=index % 2, sticky="ew", padx=(0, s(6)), pady=(0, s(4)))
        actions.grid_columnconfigure(0, weight=1)
        actions.grid_columnconfigure(1, weight=1)
        tk.Button(
            body, text="關閉", command=self._close_tools_dialog,
            relief="flat", bd=0, bg=theme.TEAL, fg="#FFFFFF",
            font=f(9, "bold"), padx=s(20), pady=s(6), cursor="hand2",
        ).pack(pady=(s(8), 0))

        width = max(520, min(760, self.winfo_width() - 80))
        height = max(420, min(600, self.winfo_height() - 100))
        overlay.place(relx=0.5, rely=0.48, anchor="center", width=width, height=height)
        overlay.lift()
        overlay.bind("<Escape>", lambda _e: self._close_tools_dialog())

    def _dialog_route(self, key: str) -> None:
        self._choose_route(key)

    def _dialog_action(self, action) -> None:
        action()

    def _close_tools_panel(self) -> None:
        panel, self._tools_panel = self._tools_panel, None
        if panel is not None:
            try:
                panel.destroy()
            except tk.TclError:
                pass

    def _show_tools_panel(self) -> None:
        panel = tk.Frame(
            self, bg=theme.CARD, highlightbackground=theme.LINE,
            highlightthickness=1,
        )
        panel.pack(fill="x", padx=s(24), pady=(0, s(8)), before=self.body)
        self._tools_panel = panel
        head = tk.Frame(panel, bg=theme.CARD)
        head.pack(fill="x", padx=s(12), pady=(s(8), s(4)))
        tk.Label(
            head, text="繪製與路線", bg=theme.CARD, fg=theme.INK,
            font=f(10, "bold"), anchor="w",
        ).pack(side="left")
        close = tk.Label(
            head, text="✕", bg=theme.CARD, fg=theme.MUTED,
            font=f(10, "bold"), cursor="hand2",
        )
        close.pack(side="right")
        close.bind("<ButtonRelease-1>", lambda _e: self._close_tools_panel())

        route_row = tk.Frame(panel, bg=theme.CARD)
        route_row.pack(fill="x", padx=s(12), pady=(0, s(4)))
        tk.Label(
            route_row, text="路線", bg=theme.CARD, fg=theme.MUTED,
            font=f(8.2), width=6, anchor="w",
        ).pack(side="left")
        for key, label in self.window.route_options():
            text = "關閉" if key == "" else str(key)
            tk.Button(
                route_row, text=text, command=lambda value=key: self._direct_route(value),
                relief="flat", bd=0, bg=theme.BG_SOFT, fg=theme.INK,
                activebackground=theme.TEAL_SOFT, activeforeground=theme.INK,
                font=f(8.2), padx=s(8), pady=s(2), cursor="hand2",
            ).pack(side="left", padx=(0, s(3)))

        actions = tk.Frame(panel, bg=theme.CARD)
        actions.pack(fill="x", padx=s(12), pady=(0, s(8)))
        specs = [
            ("畫線／結束", self.window.toggle_draw_mode),
            ("顯示／隱藏點位", self._toggle_sidebar),
            ("切換未捕捉", self._toggle_kibo),
            ("重設縮放", self._reset_map_view),
            ("懸浮小地圖", self.window.open_overlay_card),
            ("匯入路線圖", self._import_route_image),
            ("匯出路線圖", self._export_route_image),
            ("清空路線格", self._clear_route_slot),
            ("匯入繪製 JSON", self._import_routes),
            ("匯出繪製 JSON", self._export_routes),
        ]
        for index, (label, command) in enumerate(specs):
            tk.Button(
                actions, text=label, command=command, relief="flat", bd=0,
                bg=theme.CARD, fg=theme.INK_SOFT, activebackground=theme.TEAL_SOFT,
                activeforeground=theme.INK, font=f(8.2), padx=s(7), pady=s(3),
                cursor="hand2",
            ).grid(row=index // 5, column=index % 5, sticky="w", padx=(0, s(6)), pady=(0, s(3)))

    def _show_tools_popup(self, anchor: tk.Misc) -> None:
        self._close_tools_popup()
        popup = tk.Toplevel(self)
        self._tools_popup = popup
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        popup.configure(bg=theme.CARD)
        frame = tk.Frame(popup, bg=theme.CARD, highlightbackground=theme.LINE, highlightthickness=1)
        frame.pack(fill="both", expand=True)
        title_row = tk.Frame(frame, bg=theme.CARD)
        title_row.pack(fill="x", padx=s(10), pady=(s(8), s(4)))
        tk.Label(
            title_row, text="路線與工具", bg=theme.CARD, fg=theme.MUTED,
            font=f(8, "bold"), anchor="w",
        ).pack(side="left")
        close = tk.Label(
            title_row, text="✕", bg=theme.CARD, fg=theme.MUTED,
            font=f(8, "bold"), cursor="hand2",
        )
        close.pack(side="right")
        close.bind("<ButtonRelease-1>", lambda _e: self._close_tools_popup())

        def add(label: str, command) -> None:
            button = tk.Button(
                frame, text=label, command=command, anchor="w", relief="flat",
                bd=0, bg=theme.CARD, fg=theme.INK, activebackground=theme.TEAL_SOFT,
                activeforeground=theme.INK, font=f(8.8), padx=s(10), pady=s(4),
                cursor="hand2",
            )
            button.pack(fill="x", padx=s(4))

        for key, label in self.window.route_options():
            mark = "✓ " if key == self.window.route_choice.get() else "   "
            add(mark + label, lambda value=key: self._popup_route(value))
        tk.Frame(frame, bg=theme.LINE, height=1).pack(fill="x", padx=s(8), pady=s(4))
        add("顯示／隱藏點位", lambda: self._popup_action(self._toggle_sidebar))
        add("切換未捕捉", lambda: self._popup_action(self._toggle_kibo))
        add("重設地圖縮放", lambda: self._popup_action(self._reset_map_view))
        add("畫線／結束畫線", lambda: self._popup_action(self.window.toggle_draw_mode))
        add("懸浮小地圖", lambda: self._popup_action(self.window.open_overlay_card))
        tk.Frame(frame, bg=theme.LINE, height=1).pack(fill="x", padx=s(8), pady=s(4))
        add("匯入路線圖到目前格…", lambda: self._popup_action(self._import_route_image))
        add("匯出目前格路線圖…", lambda: self._popup_action(self._export_route_image))
        add("清空目前路線格", lambda: self._popup_action(self._clear_route_slot))
        add("匯入繪製路線 JSON…", lambda: self._popup_action(self._import_routes))
        add("匯出繪製路線 JSON…", lambda: self._popup_action(self._export_routes))
        tk.Frame(frame, bg=theme.LINE, height=1).pack(fill="x", padx=s(8), pady=s(4))
        add("存檔／匯出", lambda: self._popup_action(lambda: self.window.toggle_quick_card("save")))
        add("快捷鍵", lambda: self._popup_action(lambda: self.window.toggle_quick_card("keys")))
        add("手機同步", lambda: self._popup_action(self.window.toggle_lan))

        popup.update_idletasks()
        w = max(240, popup.winfo_reqwidth())
        h = popup.winfo_reqheight()
        x = min(max(0, anchor.winfo_rootx()), max(0, self.winfo_screenwidth() - w - 8))
        y = anchor.winfo_rooty() + anchor.winfo_height()
        if y + h > self.winfo_screenheight():
            y = max(0, anchor.winfo_rooty() - h)
        popup.geometry(f"{w}x{h}+{x}+{y}")
        popup.lift()
        popup.focus_force()
        popup.bind("<Escape>", lambda _e: self._close_tools_popup())

    def _popup_route(self, key: str) -> None:
        self._choose_route(key)
        self._close_tools_popup()

    def _popup_action(self, action) -> None:
        self._close_tools_popup()
        action()

    def _close_tools_popup(self) -> None:
        popup, self._tools_popup = self._tools_popup, None
        if popup is not None:
            try:
                popup.destroy()
            except tk.TclError:
                pass

    def _choose_route(self, key: str) -> None:
        if self.window is None:
            return
        self.window.set_route_choice(key)
        self.route_btn.set_text(f"路線：{self.window.route_label()}")

    def _direct_route(self, key: str) -> None:
        self._choose_route(key)
        self.status_var.set(f"已切換：{self.window.route_label() if self.window else ''}")

    def _export_routes(self) -> None:
        if self.window is None:
            return
        path = filedialog.asksaveasfilename(
            parent=self, title="匯出繪製路線", defaultextension=".json",
            filetypes=[("藍原科技路線", "*.json"), ("所有檔案", "*.*")],
            initialfile="藍原科技-routes.json",
        )
        if not path:
            return
        try:
            self.window.export_drawings(path)
            self.status_var.set("繪製路線已匯出")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("匯出失敗", str(exc), parent=self)

    def _import_routes(self) -> None:
        if self.window is None:
            return
        path = filedialog.askopenfilename(
            parent=self, title="匯入繪製路線",
            filetypes=[("藍原科技路線", "*.json"), ("所有檔案", "*.*")],
        )
        if not path:
            return
        if not messagebox.askyesno(
            "匯入繪製路線", "這會取代目前所有手繪路線，確定要匯入嗎？", parent=self,
        ):
            return
        try:
            self.window.import_drawings(path)
            self.status_var.set("繪製路線已匯入")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("匯入失敗", str(exc), parent=self)

    def _toggle_kibo(self) -> None:
        if self.window is None:
            return
        self.window.toggle_kibo_filter()
        self.kibo_btn.set_text("未捕捉 ✓" if self.window.only_unfinished_kibo.get() else "未捕捉")

    def _normalize_name(self, text: str) -> str:
        text = (text or "").strip().casefold()
        return re.sub(r"[\s\u3000・·:：,，.。()（）\[\]【】\-—_/、]+", "", text)

    def _name_index(self) -> dict[str, str]:
        if self._name_numbers is not None:
            return self._name_numbers
        try:
            from opencc import OpenCC

            converter = OpenCC("t2s")
        except Exception:
            converter = None
        index: dict[str, str] = {}
        for number, pet in getattr(self.app_root, "wiki", None).pets.items():
            names = [pet.name]
            if converter is not None:
                names.append(converter.convert(pet.name))
            for name in names:
                for part in re.split(r"[、，,/／]+", name):
                    key = self._normalize_name(part)
                    if key:
                        index.setdefault(key, number)
        self._name_numbers = index
        return index

    def _point_numbers(self, point: Any) -> list[str]:
        index = self._name_index()
        numbers: list[str] = []
        for part in re.split(r"[、，,/／]+", getattr(point, "name", "") or ""):
            number = index.get(self._normalize_name(part))
            if number and number not in numbers:
                numbers.append(number)
        return numbers

    def _portrait_for_point(self, point: Any) -> str | None:
        try:
            from bsm.poi import CATEGORIES, FALLBACK

            if CATEGORIES.get(point.category, FALLBACK)[0] != "kibo":
                return None
        except Exception:
            return None
        key = getattr(point, "name", "")
        if key in self._portrait_cache:
            return self._portrait_cache[key]
        result = None
        wiki = getattr(self.app_root, "wiki", None)
        for number in self._point_numbers(point):
            path = wiki.portrait_path(number) if wiki else None
            if path is not None and path.exists():
                result = str(path)
                break
        self._portrait_cache[key] = result
        return result

    def _is_point_caught(self, point: Any) -> bool:
        try:
            return bool(self.window and self.window.star_progress.is_caught(point.name))
        except Exception:
            return False

    def focus_pet(self, number: str, location: dict[str, Any] | None = None) -> None:
        """Jump the embedded map to a pet's spawn point."""
        self._focus_pending = (str(number), dict(location or {}))
        if self.window is not None:
            self.after(60, self._apply_focus)
        else:
            self.start()

    def _apply_focus(self) -> None:
        if self.window is None:
            if self._focus_pending is not None:
                self.after(150, self._apply_focus)
            return
        pending = self._focus_pending
        if pending is None:
            return
        self._focus_pending = None
        number, location = pending
        wiki = getattr(self.app_root, "wiki", None)
        pet = wiki.get(number) if wiki else None
        if not pet:
            self.status_var.set("地圖找不到此星寵資料")
            return
        aliases = {self._normalize_name(part) for part in re.split(r"[、，,/／]+", pet.name)}
        try:
            from opencc import OpenCC

            alias_names = [pet.name, OpenCC("t2s").convert(pet.name)]
        except Exception:
            alias_names = [pet.name]
        aliases |= {
            self._normalize_name(part)
            for name in alias_names
            for part in re.split(r"[、，,/／]+", name)
        }
        region_by_map = {"tc-100000": "xysg", "tc-101000": "fls", "tc-200000": "xll"}
        preferred = region_by_map.get(str(location.get("map_id") or ""))
        regions = [preferred] if preferred else []
        regions.extend(region for region in ("xysg", "fls", "xll") if region not in regions)
        try:
            from bsm.poi import CATEGORIES, FALLBACK, POIIndex

            best = None
            best_score = -1
            for region in regions:
                index = POIIndex.load(region)
                for point in index.points:
                    if CATEGORIES.get(point.category, FALLBACK)[0] != "kibo":
                        continue
                    parts = {self._normalize_name(part) for part in re.split(r"[、，,/／]+", point.name)}
                    if not (parts & aliases):
                        continue
                    score = 3 if point.category == "可捕捉奇波" else (2 if point.category == "普通生物" else 1)
                    if score > best_score:
                        best = region, point
                        best_score = score
            if best is None:
                self.status_var.set(f"地圖上找不到 NO.{number} 的位置")
                return
            region, point = best
            self.window.choice = region
            self.window.set_region(region)
            self.window.jump(point)
            self.window.zoom = max(self.window.zoom, 0.5)
            self.window.select_point(point)
            self.window.request_draw()
            self.status_var.set(f"已定位 NO.{number} · {point.name}")
        except Exception as exc:  # noqa: BLE001 - map location must not crash the app
            self.status_var.set(f"定位失敗：{exc}")

    def _reset_map_view(self) -> None:
        if self.window is None:
            return
        from bsm.mapdata import SIZE

        self.window.zoom = 0.2
        self.window.preview_zoom = None
        self.window.center = (SIZE / 2, SIZE / 2)
        self.window.follow = False
        self.window.request_draw()
        self.status_var.set("已重設地圖縮放")

    def _fit_map(self) -> None:
        if self.window is None:
            return
        try:
            from bsm.mapdata import SIZE

            width = self.window.canvas.winfo_width()
            height = self.window.canvas.winfo_height()
            if width > 200:
                target = max(0.12, min(0.22, (max(width, height) - 40) / SIZE))
                if target > self.window.zoom:
                    self.window.zoom = target
                if self.window.fix is None:
                    self.window.preview_zoom = max(self.window.preview_zoom or 0, target)
                self.window.request_draw()
        except Exception:
            pass

    def _fit_after_load(self, tries: int = 0) -> None:
        """The first map build can take 10s; fit only once real data exists."""
        if self.window is None:
            return
        try:
            maps = getattr(self.window, "maps", None) or {}
            ready = bool(maps.get(self.window.region)) and self.window.canvas.winfo_width() > 200
        except (AttributeError, tk.TclError):
            ready = False
        if ready:
            self._fit_map()
            self.window.preview_zoom = None
            self.window.request_draw()
            return
        if tries < 60:
            self.after(500, lambda: self._fit_after_load(tries + 1))

    def _localize_loop(self) -> None:
        self._localize_job = None
        if self.window is None:
            return
        self._localize(self.host)
        self._localize_job = self.after(800, self._localize_loop)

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
            for attr in ("label", "text", "tip"):
                value = getattr(item, attr, None)
                if isinstance(value, str) and value:
                    setattr(item, attr, converter.convert(value))
            if item.winfo_class() == "Menu":
                try:
                    for index in range(item.index("end") + 1):
                        label = item.entrycget(index, "label")
                        if label:
                            item.entryconfigure(index, label=converter.convert(label))
                except tk.TclError:
                    pass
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

    def refresh_progress(self) -> None:
        """Reload the codex bridge after records were cleared/edited."""
        if self.window is None:
            return
        try:
            self.window.star_progress.reload()
            self.window.layers_changed()
            self.window.request_draw()
            self.status_var.set("已同步圖鑑紀錄")
        except Exception:
            pass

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
        if self._localize_job is not None:
            try:
                self.after_cancel(self._localize_job)
            except tk.TclError:
                pass
            self._localize_job = None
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
