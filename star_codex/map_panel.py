"""Embed APbetterMap's Tkinter MapWindow inside BlueStarCodex.

The upstream window expects a Tk root. We pass a Frame whose window-oriented
methods are no-ops or delegated to the real root; all widgets still parent to
the frame, so the complete map UI lives inside our tab.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any, Callable

import cv2
from PIL import Image, ImageTk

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
        self._page_active = False
        self._window_active = True
        self._localize_ticks = 0
        self._region_job = None

        self.header = tk.Frame(
            self, bg=theme.CARD, highlightbackground=theme.LINE,
            highlightthickness=1,
        )
        self.header.pack(fill="x", padx=s(24), pady=(s(14), s(10)))
        tk.Frame(self.header, bg=theme.TEAL, width=s(4)).pack(
            side="left", fill="y", padx=(0, s(14)), pady=s(2),
        )
        title_wrap = tk.Frame(self.header, bg=theme.CARD)
        title_wrap.pack(side="left", anchor="w", pady=s(12))
        tk.Label(
            title_wrap, text="即時地圖", bg=theme.CARD, fg=theme.INK,
            font=f(23, "bold"),
        ).pack(anchor="w")
        tk.Label(
            title_wrap, text="即時定位、互動點位與捕捉地圖；掃描時自動暫停。",
            bg=theme.CARD, fg=theme.MUTED, font=f(9.5),
        ).pack(anchor="w", pady=(s(2), 0))
        self.status_var = tk.StringVar(value="尚未啟動")
        self.header_status = tk.Label(
            self.header, textvariable=self.status_var, bg=theme.BG_SOFT, fg=theme.TEAL_DARK,
            font=f(8.5, "bold"), padx=s(10), pady=s(4),
        )
        self.header_status.pack(side="left", padx=(s(18), 0), pady=s(16))
        self.region_var = tk.StringVar(value="")
        self.header_region = tk.Label(
            self.header, textvariable=self.region_var, bg=theme.CARD, fg=theme.MUTED,
            font=f(8.3), padx=s(8), pady=s(4),
        )
        self.header_region.pack(side="left", padx=(s(6), 0), pady=s(16))
        tk.Label(
            self.header, text="◈  APbetterMap  ·  非官方  ·  個人非商業使用", bg=theme.CARD,
            fg=theme.MUTED_LIGHT, font=f(7.8),
        ).pack(side="right", padx=s(14), pady=s(16))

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
            self.region_names = map_ui.REGIONS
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
            self._localize_ticks = 0
            self._localize_job = self.after(300, self._localize_loop)
            self._apply_activity()
            self._region_job = self.after(300, self._poll_region_badge)
            self.after(300, self._fit_map)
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
        tk.Frame(inner, bg=theme.LINE, width=1, height=24).pack(
            side="left", padx=(0, s(8)),
        )
        self.points_btn = PillButton(
            inner, "▦ 顯示點位", self._toggle_sidebar, variant="secondary",
            height=30, font_size=8.5, parent_bg=theme.CARD,
        )
        self.points_btn.pack(side="left", padx=(0, s(6)))
        self.kibo_btn = PillButton(
            inner, "◈ 未滿 5 次", self._toggle_kibo, variant="secondary",
            height=30, font_size=8.5, parent_bg=theme.CARD,
        )
        self.kibo_btn.pack(side="left", padx=(0, s(6)))

        more = tk.Menu(
            self, tearoff=0, bg=theme.CARD, fg=theme.INK,
            activebackground=theme.TEAL_SOFT, activeforeground=theme.INK,
            relief="flat", bd=1,
        )
        more.add_command(label="懸浮小地圖", command=self.window.open_overlay_card)
        more.add_command(label="特殊奇波提醒", command=self.window.toggle_special_kibo)
        more.add_command(label="附近自動標記", command=self.window.toggle_auto_mark)
        more.add_command(label="重新校正小地圖", command=self.window.reset_calibration)
        more.add_command(label="手動框選小地圖", command=self.open_manual_calibration)
        more.add_command(label="保存診斷", command=self.save_diagnostics)
        more.add_command(label="畫線", command=self.window.toggle_draw_mode)
        more.add_separator()
        more.add_command(label="存檔 / 匯出", command=lambda: self.window.toggle_quick_card("save"))
        more.add_command(label="快捷鍵", command=lambda: self.window.toggle_quick_card("keys"))
        more.add_command(label="切換主題", command=self.window.toggle_theme)

        def open_more() -> None:
            try:
                x = more_btn.winfo_rootx()
                y = more_btn.winfo_rooty() + more_btn.winfo_height()
                more.tk_popup(x, y)
            finally:
                more.grab_release()

        more_btn = PillButton(
            inner, "⋯ 更多", open_more, variant="secondary", height=30,
            font_size=8.5, parent_bg=theme.CARD,
        )
        more_btn.pack(side="left")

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

    def _toggle_kibo(self) -> None:
        if self.window is None:
            return
        self.window.toggle_kibo_filter()
        self.kibo_btn.set_text("◈ 未滿 5 次 ✓" if self.window.only_unfinished_kibo.get() else "◈ 未滿 5 次")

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
        """Wait for the first map build before fitting; otherwise it stays tiny."""
        if self.window is None:
            return
        try:
            maps = getattr(self.window, "maps", None) or {}
            ready = bool(maps.get(self.window.region)) and self.window.canvas.winfo_width() > 200
        except (AttributeError, tk.TclError):
            ready = False
        if ready:
            self._fit_map()
            if self.window.zoom < 0.15:
                self.window.zoom = 0.15
            # APbetterMap ignores self.zoom while fix is None; preview_zoom is
            # the only value view_zoom() honours in that state.
            if self.window.fix is None:
                self.window.preview_zoom = 0.15
            else:
                self.window.preview_zoom = None
            self.window.request_draw()
            return
        if tries < 60:
            self.after(500, lambda: self._fit_after_load(tries + 1))

    def _poll_region_badge(self) -> None:
        self._region_job = None
        if self.window is None or not self._page_active:
            return
        region = getattr(self.window, "region", None)
        names = getattr(self, "region_names", {})
        mounted = " · 騎乘中" if getattr(self.window, "mounted", False) else ""
        self.region_var.set(f"區域 · {names.get(region, region or '自動')}{mounted}")
        self._region_job = self.after(1000, self._poll_region_badge)

    def _localize_loop(self) -> None:
        self._localize_job = None
        if self.window is None or not self._page_active or not self._window_active:
            return
        # The upstream UI only creates a bounded number of new labels after
        # load. Do not recursively walk the whole widget tree forever.
        self._localize_ticks += 1
        if self._localize_ticks > 8:
            return
        self._localize(self.host)
        self._localize_job = self.after(1500, self._localize_loop)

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

    def set_page_active(self, active: bool) -> None:
        self._page_active = bool(active)
        self._apply_activity()

    def set_window_active(self, active: bool) -> None:
        self._window_active = bool(active)
        self._apply_activity()

    def _overlay_in_use(self) -> bool:
        overlay = getattr(self.window, "overlay", None)
        if overlay is None:
            return False
        try:
            return bool(overlay.settings.get("enabled") or overlay.preview)
        except (AttributeError, tk.TclError):
            return False

    def _apply_activity(self) -> None:
        if not self._started or self.window is None or self.worker is None:
            return
        active = self._page_active and self._window_active
        keep_capture = active or self._overlay_in_use()
        if keep_capture:
            if not self.is_scanning():
                self.worker.pause.clear()
            self.window.ui_suspended = False
            if active and self._localize_job is None:
                self._localize_ticks = 0
                self._localize_job = self.after(300, self._localize_loop)
            if active and self._region_job is None:
                self._region_job = self.after(300, self._poll_region_badge)
            self.window.request_draw()
        else:
            self.worker.pause.set()
            self.window.ui_suspended = True
            if self._localize_job is not None:
                try:
                    self.after_cancel(self._localize_job)
                except tk.TclError:
                    pass
                self._localize_job = None

    def open_manual_calibration(self) -> None:
        if self.window is None or self.worker is None:
            messagebox.showinfo("手動框選小地圖", "地圖尚未載入。", parent=self.app_root)
            return
        if self.is_scanning():
            messagebox.showinfo("手動框選小地圖", "掃描期間不能改校正。", parent=self.app_root)
            return
        capture = getattr(self.worker, "capture", None)
        if capture is None:
            messagebox.showinfo("手動框選小地圖", "地圖尚未開始擷取，請稍後再試。", parent=self.app_root)
            return
        try:
            from bsm.capture import find_game, window_client
        except Exception as exc:
            messagebox.showerror("手動框選小地圖", str(exc), parent=self.app_root)
            return
        hwnd = capture.hwnd or find_game()
        client = window_client(hwnd) if hwnd else None
        if not client:
            messagebox.showwarning("手動框選小地圖", "找不到遊戲視窗，請先讓遊戲保持視窗化／無邊框並在前景。", parent=self.app_root)
            return
        self.worker.pause.set()
        left, top, width, height = client
        try:
            shot = capture._grab({"left": left, "top": top, "width": width, "height": height})
        except Exception as exc:
            self.worker.pause.clear()
            messagebox.showerror("手動框選小地圖", f"無法擷取遊戲畫面：{exc}", parent=self.app_root)
            return
        image = Image.fromarray(cv2.cvtColor(shot, cv2.COLOR_BGR2RGB))
        scale = min(1.0, 1100 / image.width, 700 / image.height)
        view = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)
        dialog = tk.Toplevel(self.app_root)
        dialog.title("手動框選小地圖")
        dialog.configure(bg=theme.BG)
        dialog.transient(self.app_root)
        tk.Label(
            dialog, text="請框住遊戲左上角的小地圖圓形範圍（框線盡量貼齊外圈），放開後套用。",
            bg=theme.BG, fg=theme.MUTED, font=f(9),
        ).pack(anchor="w", padx=s(16), pady=(s(12), s(6)))
        canvas = tk.Canvas(dialog, width=view.width, height=view.height, bg="#11151D", highlightthickness=0)
        canvas.pack(padx=s(16), pady=(0, s(8)))
        photo = ImageTk.PhotoImage(view)
        canvas.create_image(0, 0, anchor="nw", image=photo)
        canvas.image = photo
        selection = {"start": None, "rect": None}
        rect_id = {"id": None}

        def on_press(event):
            selection["start"] = event.x, event.y
            if rect_id["id"] is not None:
                canvas.delete(rect_id["id"])
            rect_id["id"] = canvas.create_rectangle(event.x, event.y, event.x, event.y, outline="#38D6C4", width=2)

        def on_drag(event):
            if not selection["start"]:
                return
            canvas.coords(rect_id["id"], *selection["start"], event.x, event.y)

        def on_release(event):
            if not selection["start"]:
                return
            x1, y1 = selection["start"]
            x2, y2 = event.x, event.y
            x1, x2 = sorted((max(0, x1), min(view.width, x2)))
            y1, y2 = sorted((max(0, y1), min(view.height, y2)))
            if x2 - x1 < 20 or y2 - y1 < 20:
                return
            selection["rect"] = (x1, y1, x2, y2)

        def apply():
            rect = selection["rect"]
            if rect is None:
                messagebox.showinfo("手動框選小地圖", "請先在畫面上拖曳框選小地圖。", parent=dialog)
                return
            x1, y1, x2, y2 = rect
            cx = (x1 + x2) / 2 / scale
            cy = (y1 + y2) / 2 / scale
            diameter = max(x2 - x1, y2 - y1) / scale
            radius = diameter / 2
            if radius < 20 or radius > min(width, height) / 2:
                messagebox.showwarning("手動框選小地圖", "框選範圍不合理，請重新框選。", parent=dialog)
                return
            capture.circle = (cx, cy, radius)
            capture.check_cache = False
            capture.next_calibration = 1e18
            capture.last_good = __import__("time").perf_counter()
            try:
                capture._save_calibration(f"{width}x{height}")
            except Exception:
                pass
            dialog.destroy()
            self.worker.pause.clear()
            self.status_var.set("手動校正已套用")
            self.window.request_draw()

        def cancel():
            dialog.destroy()
            self.worker.pause.clear()

        for event, handler in (("<ButtonPress-1>", on_press), ("<B1-Motion>", on_drag), ("<ButtonRelease-1>", on_release)):
            canvas.bind(event, handler)
        buttons = tk.Frame(dialog, bg=theme.BG)
        buttons.pack(fill="x", padx=s(16), pady=(0, s(12)))
        PillButton(buttons, "取消", cancel, variant="secondary", height=32, font_size=9, parent_bg=theme.BG).pack(side="right")
        PillButton(buttons, "套用框選", apply, variant="primary", height=32, font_size=9, parent_bg=theme.BG).pack(side="right", padx=(0, s(8)))
        dialog.protocol("WM_DELETE_WINDOW", cancel)

    def save_diagnostics(self) -> None:
        if self.window is None:
            messagebox.showinfo("保存診斷", "地圖尚未載入。", parent=self.app_root)
            return
        window = self.window
        worker = self.worker
        snapshot = getattr(worker, "diag_snapshot", {}) if worker is not None else {}
        fix = getattr(window, "fix", None)
        payload = {
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "app": "藍原科技震撼人心",
            "map_region": getattr(window, "region", None),
            "map_choice": getattr(window, "choice", None),
            "map_zoom": getattr(window, "zoom", None),
            "map_center": tuple(getattr(window, "center", ()) or ()),
            "selected": getattr(getattr(window, "selected", None), "name", None),
            "fix": ({"region": fix.region, "x": fix.x, "y": fix.y,
                     "score": fix.score, "margin": fix.margin}
                    if fix is not None else None),
            "loaded_regions": sorted(getattr(window, "maps", {}) or {}),
            "filters": dict(window.store.data.get("filters", {})),
            "only_unfinished_kibo": bool(window.only_unfinished_kibo.get()),
            "special_kibo_enabled": bool(window.special_kibo_enabled),
            "star_progress": {
                "caught": window.star_progress.caught_count,
            },
            "worker": snapshot,
        }
        target_dir = DATA_DIR / "diagnostics"
        target_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = target_dir / f"map-diag-{stamp}.json"
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        logs = []
        for path in (DATA_DIR.parent / "logs" / "bsm.log", DATA_DIR / "last_error.log"):
            try:
                logs.append(f"--- {path} ---\n{path.read_text(encoding='utf-8', errors='replace')[-30000:]}")
            except OSError:
                pass
        if logs:
            target.with_suffix(".log.txt").write_text("\n\n".join(logs), encoding="utf-8")
        messagebox.showinfo(
            "保存診斷",
            f"已保存：\n{target}\n\n只包含地圖狀態、校正值與日誌，不含遊戲截圖。",
            parent=self.app_root,
        )

    def pause(self) -> None:
        if self.worker is not None:
            self.worker.pause.set()
            self.status_var.set("星結掃描中，小地圖暫停")

    def resume(self) -> None:
        self._apply_activity()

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
        if self._region_job is not None:
            try:
                self.after_cancel(self._region_job)
            except tk.TclError:
                pass
            self._region_job = None
        self.window = None
        self.worker = None
