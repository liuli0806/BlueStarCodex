from __future__ import annotations

import argparse
import ctypes
import json
import os
import queue
import sys
import threading
import time
import traceback
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import tkinter as tk

from PIL import Image, ImageOps, ImageTk

# Make the app usable both as `python app.py` and from a shortcut.
APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass


from star_codex import __version__, bridge, data_update, history, theme, updater
from star_codex.automation import (
    AutomationError,
    GameSource,
    ScanEngine,
    activate_window,
    find_game_window,
    install_stop_hotkey,
    list_windows,
    process_elevated,
    window_elevated,
    ScanStopped,
)
from star_codex.config import (
    DATA_DIR,
    DEBUG_DIR,
    PORTRAIT_DIR,
    ensure_dirs,
    load_settings,
    save_settings,
)
from star_codex.map_panel import MapPanel
from star_codex.models import PetRecord, now_iso, pretty_time
from star_codex.store import CodexStore, number_sort_key
from star_codex.vision import classify_screen, make_overlay
from star_codex.wiki import WikiLibrary
from star_codex.widgets import (
    Chip,
    PillButton,
    ProgressBar,
    RoundedCard,
    ScrollFrame,
    SidebarNav,
    Switch,
    placeholder_portrait,
    rounded_photo,
)

from star_codex.theme import s, f


APP_TITLE = "藍原科技震撼人心"
FILTERS = [
    ("all", "全部"),
    ("uncaught", "未捕捉"),
    ("todo", "待完成"),
    ("done", "已領完"),
    ("unknown", "未讀取"),
]


def _now_clock() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _natural_window_sort(item) -> tuple:
    exe = (item.exe or "").lower()
    title = (item.title or "").lower()
    game = 0 if "azurpromilia" in exe or "藍色星原" in title or "azur promilia" in title else 1
    return (game, -item.width * item.height, title)


def _safe_trim(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


class StatCard:
    def __init__(self, parent: tk.Misc, title: str, accent: str, soft: str, icon_text: str) -> None:
        self.card = RoundedCard(parent, fill=theme.CARD, border=theme.LINE, radius=16, shadow=True, height=s(88))
        body = self.card.body
        body.grid_columnconfigure(1, weight=1)
        self.icon = tk.Canvas(body, width=s(40), height=s(40), bg=theme.CARD, highlightthickness=0)
        self.icon.grid(row=0, column=0, rowspan=2, padx=(s(16), s(12)), pady=s(16), sticky="n")
        self.icon.create_oval(s(1), s(1), s(39), s(39), fill=soft, outline="")
        self.icon.create_text(s(20), s(19), text=icon_text, fill=accent, font=f(15, "bold"))
        self.value_var = tk.StringVar(value="0")
        self.sub_var = tk.StringVar(value=title)
        self.value_label = tk.Label(
            body, textvariable=self.value_var, bg=theme.CARD, fg=theme.INK,
            font=f(22, "bold"), anchor="w",
        )
        self.value_label.grid(row=0, column=1, sticky="sw", pady=(s(12), 0))
        self.sub_label = tk.Label(
            body, textvariable=self.sub_var, bg=theme.CARD, fg=theme.MUTED,
            font=f(9.5), anchor="w",
        )
        self.sub_label.grid(row=1, column=1, sticky="nw", pady=(0, s(10)), padx=(0, s(8)))

    def set(self, value: str, sub: str | None = None) -> None:
        self.value_var.set(value)
        if sub is not None:
            self.sub_var.set(sub)


class PetCard:
    def __init__(self, app: "StarCodexApp", parent: tk.Misc, pet: PetRecord) -> None:
        self.app = app
        self.pet = pet
        self.selected = False
        self.card = RoundedCard(
            parent,
            fill=theme.CARD,
            border=theme.LINE,
            radius=15,
            shadow=True,
            height=s(100),
        )
        self.card.grid_propagate(False)
        self.card.pack_propagate(False)
        body = self.card.body
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)
        body.grid_rowconfigure(1, weight=1)

        size = s(64)
        self.photo = app.portrait_for(pet, size)
        self.portrait_label = tk.Label(body, image=self.photo, bg=theme.CARD, bd=0)
        self.portrait_label.grid(row=0, column=0, rowspan=2, padx=(s(13), s(12)), pady=s(13), sticky="nsw")

        top = tk.Frame(body, bg=theme.CARD)
        top.grid(row=0, column=1, sticky="new", pady=(s(13), 0))
        top.grid_columnconfigure(0, weight=1)
        self.number_label = tk.Label(
            top, text=pet.number_label, bg=theme.CARD, fg=theme.MUTED_LIGHT,
            font=f(8.5, "bold", family=theme.FONT_EN), anchor="w",
        )
        self.number_label.grid(row=0, column=0, sticky="w")
        status_colors = {
            "todo": (theme.GOLD_SOFT, theme.GOLD_DARK),
            "done": (theme.GREEN_SOFT, theme.GREEN),
            "unknown": (theme.BG_SOFT, theme.MUTED),
            "uncaught": (theme.BG_SOFT, theme.MUTED),
        }
        sf, sc = status_colors[pet.status_key]
        self.badge = tk.Label(
            top, text=pet.status_text, bg=sf, fg=sc, font=f(8, "bold"),
            padx=s(7), pady=s(2),
        )
        self.badge.grid(row=0, column=1, sticky="e", padx=(s(4), s(12)))
        self.name_label = tk.Label(
            body, text=app.pet_name(pet), bg=theme.CARD, fg=theme.INK,
            font=f(12.5, "bold"), anchor="w",
        )
        self.name_label.grid(row=1, column=1, sticky="nw", pady=(s(1), s(10)))

        right = tk.Frame(body, bg=theme.CARD, width=s(86))
        right.grid(row=0, column=2, rowspan=2, sticky="nse", padx=(0, s(13)), pady=s(10))
        right.grid_propagate(False)
        if pet.is_uncaught:
            caption, big, unit, color = "狀態", "—", "未捕捉", theme.MUTED
        elif pet.remaining is None:
            caption = "狀態"
            big = "—"
            unit = "無星結" if "沒有星結橫幅" in (pet.note or "") else "未讀取"
            color = theme.MUTED
        elif pet.remaining <= 0:
            caption, big, unit, color = "剩餘次數", "0", "已領完", theme.GREEN
        else:
            caption, big, unit, color = "剩餘次數", str(pet.remaining), "次", theme.GOLD_DARK
        self.remain_caption = tk.Label(
            right, text=caption, bg=theme.CARD, fg=theme.MUTED_LIGHT,
            font=f(7.2), anchor="e",
        )
        self.remain_caption.pack(anchor="e")
        self.remain_label = tk.Label(right, text=big, bg=theme.CARD, fg=color, font=f(21, "bold"), anchor="e")
        self.remain_label.pack(anchor="e", pady=(s(1), 0))
        self.unit_label = tk.Label(right, text=unit, bg=theme.CARD, fg=theme.MUTED, font=f(8.5), anchor="e")
        self.unit_label.pack(anchor="e")

        self._bind_click(self.card)
        self._bind_click(self.card.canvas)
        self._bind_click(body)
        for widget in (self.portrait_label, self.number_label, self.name_label, self.remain_caption, self.remain_label, self.unit_label, self.badge, top, right):
            self._bind_click(widget)
        self.card.canvas.bind("<Enter>", self._on_enter)
        self.card.canvas.bind("<Leave>", self._on_leave)
        self.card.configure(cursor="hand2")

    def _bind_click(self, widget: tk.Misc) -> None:
        widget.bind("<ButtonRelease-1>", self._select)
        try:
            widget.configure(cursor="hand2")
        except tk.TclError:
            pass

    def _select(self, _event: tk.Event) -> None:
        self.app.select_pet(self.pet.number)

    def _on_enter(self, _event: tk.Event) -> None:
        if not self.selected:
            self.card.set_border(theme.TEAL_MID, 1)

    def _on_leave(self, _event: tk.Event) -> None:
        if not self.selected:
            self.card.set_border(theme.LINE, 1)

    def set_selected(self, selected: bool) -> None:
        if selected == self.selected:
            return
        self.selected = selected
        self.card.set_border(theme.TEAL if selected else theme.LINE, 2 if selected else 1)
        self.card.set_fill(theme.TEAL_SOFT if selected else theme.CARD)
        for widget in (self.card.body, self.portrait_label, self.name_label, self.number_label,
                       self.remain_caption, self.remain_label, self.unit_label):
            try:
                widget.configure(bg=theme.TEAL_SOFT if selected else theme.CARD)
            except tk.TclError:
                pass
        for child in self.card.body.winfo_children():
            if isinstance(child, tk.Frame):
                child.configure(bg=theme.TEAL_SOFT if selected else theme.CARD)
        self.photo = self.app.portrait_for(
            self.pet, s(64), bg=theme.TEAL_SOFT if selected else theme.CARD
        )
        self.portrait_label.configure(image=self.photo, bg=theme.TEAL_SOFT if selected else theme.CARD)


class Inspector:
    def __init__(self, app: "StarCodexApp", parent: tk.Misc) -> None:
        self.app = app
        self.card = RoundedCard(parent, fill=theme.CARD, border=theme.LINE, radius=18, shadow=True)
        self.body = self.card.body
        self.body.configure(padx=s(18), pady=s(16))

        self.scroll = ScrollFrame(self.body, bg=theme.CARD)
        self.scroll.pack(fill="both", expand=True)
        self.empty = tk.Frame(self.scroll.inner, bg=theme.CARD)
        self.detail = tk.Frame(self.scroll.inner, bg=theme.CARD)
        self.empty.pack(fill="both", expand=True)

        icon = tk.Canvas(self.empty, width=s(92), height=s(92), bg=theme.CARD, highlightthickness=0)
        icon.pack(pady=(s(36), s(16)))
        icon.create_oval(s(4), s(4), s(88), s(88), fill=theme.TEAL_SOFT, outline="")
        icon.create_text(s(46), s(43), text="✦", fill=theme.TEAL, font=f(30, "bold"))
        tk.Label(self.empty, text="選一隻星寵", bg=theme.CARD, fg=theme.INK, font=f(16, "bold")).pack()
        tk.Label(
            self.empty, text="掃描完成後，這裡會顯示星結次數\n與 wiki 捕捉地圖。",
            bg=theme.CARD, fg=theme.MUTED, font=f(9.5), justify="center", pady=s(8),
        ).pack()
        self.go_scan = PillButton(self.empty, "前往掃描", self.app.show_scan_page, variant="secondary", height=36, font_size=9.5, parent_bg=theme.CARD)
        self.go_scan.pack(pady=(s(12), 0))

        # detail children
        self.portrait_label = tk.Label(self.detail, bg=theme.CARD, bd=0)
        self.portrait_label.pack(pady=(0, s(8)))
        self.no_label = tk.Label(self.detail, text="NO.—", bg=theme.CARD, fg=theme.MUTED, font=f(9, "bold", family=theme.FONT_EN))
        self.no_label.pack()
        self.name_label = tk.Label(self.detail, text="", bg=theme.CARD, fg=theme.INK, font=f(17, "bold"))
        self.name_label.pack(pady=(s(1), s(1)))
        self.meta_label = tk.Label(self.detail, text="", bg=theme.CARD, fg=theme.MUTED_LIGHT, font=f(8))
        self.meta_label.pack(pady=(0, s(4)))
        self.status_label = tk.Label(self.detail, text="", bg=theme.BG_SOFT, fg=theme.MUTED, font=f(8.5, "bold"), padx=s(9), pady=s(3))
        self.status_label.pack(pady=(0, s(8)))

        self.remain_card = RoundedCard(self.detail, fill=theme.GOLD_SOFT, border=theme.GOLD_SOFT, radius=12, shadow=False, height=s(74), parent_bg=theme.CARD)
        self.remain_card.pack(fill="x")
        rb = self.remain_card.body
        rb.grid_columnconfigure(0, weight=1)
        self.remain_caption = tk.Label(rb, text="剩餘星結次數", bg=theme.GOLD_SOFT, fg=theme.GOLD_DARK, font=f(8.5, "bold"))
        self.remain_caption.grid(row=0, column=0, sticky="sw", padx=(s(12), 0), pady=(s(10), 0))
        self.remain_big = tk.Label(rb, text="—", bg=theme.GOLD_SOFT, fg=theme.GOLD_DARK, font=f(23, "bold"))
        self.remain_big.grid(row=1, column=0, sticky="nw", padx=(s(12), 0), pady=(0, s(6)))
        self.remain_hint = tk.Label(rb, text="", bg=theme.GOLD_SOFT, fg=theme.GOLD_DARK, font=f(8))
        self.remain_hint.grid(row=0, column=1, rowspan=2, sticky="e", padx=(0, s(12)))

        manual = tk.Frame(self.detail, bg=theme.CARD)
        manual.pack(fill="x", pady=(s(6), 0))
        tk.Label(manual, text="手動更新剩餘次數", bg=theme.CARD, fg=theme.MUTED, font=f(8)).pack(side="left")
        self.manual_pet: PetRecord | None = None
        self.manual_var = tk.StringVar(value="")
        self.manual_spin = ttk.Spinbox(
            manual, from_=0, to=20, width=4, textvariable=self.manual_var,
            style="Codex.TSpinbox", font=f(8.5),
        )
        self.manual_spin.pack(side="left", padx=(s(6), s(4)))
        PillButton(
            manual, "儲存", self._save_manual_progress, variant="secondary",
            height=24, font_size=7.6, parent_bg=theme.CARD, padx=7,
        ).pack(side="left", padx=(0, s(4)))
        PillButton(
            manual, "已領完", lambda: self._save_manual_progress(0), variant="ghost",
            height=24, font_size=7.6, parent_bg=theme.CARD, padx=7,
        ).pack(side="left")
        self.manual_hint = tk.Label(
            manual, text="0 = 已捕捉滿", bg=theme.CARD, fg=theme.MUTED_LIGHT, font=f(7),
        )
        self.manual_hint.pack(side="right")

        self.map_title = tk.Label(self.detail, text="捕捉地點 · wiki 地圖", bg=theme.CARD, fg=theme.MUTED, font=f(9, "bold"), anchor="w")
        self.map_title.pack(fill="x", pady=(s(10), s(3)))
        self.map_host = tk.Frame(self.detail, bg=theme.CARD)
        self.map_host.pack(fill="x")

        self.note_label = tk.Label(
            self.detail, text="", bg=theme.CARD, fg=theme.MUTED_LIGHT,
            font=f(8), wraplength=s(250), justify="left", anchor="w",
        )
        self.note_label.pack(fill="x", pady=(s(6), 0))
        self.footer = tk.Frame(self.detail, bg=theme.CARD)
        self.footer.pack(fill="x", side="bottom", pady=(s(8), 0))
        self.game_button = PillButton(
            self.footer, "切到遊戲視窗", self.app.focus_game, variant="secondary",
            height=34, font_size=9, parent_bg=theme.CARD,
        )
        self.game_button.pack(fill="x")

    def _save_manual_progress(self, value: int | None = None) -> None:
        if self.manual_pet is None:
            return
        if value is None:
            try:
                value = int(self.manual_var.get().strip())
            except (TypeError, ValueError):
                self.app.toast("請輸入 0–20 的整數")
                return
        value = max(0, min(20, int(value)))
        self.app.update_manual_progress(self.manual_pet.number, value)

    def show_empty(self) -> None:
        self.detail.pack_forget()
        self.empty.pack(fill="both", expand=True)
        self.scroll.canvas.yview_moveto(0)

    def show_pet(self, pet: PetRecord) -> None:
        self.empty.pack_forget()
        self.detail.pack(fill="x", expand=False)
        self.detail.update_idletasks()
        self.scroll.canvas.yview_moveto(0)
        self.photo = self.app.portrait_for(pet, s(96), radius=s(18))
        self.portrait_label.configure(image=self.photo)
        self.no_label.configure(text=pet.number_label)
        self.manual_pet = pet
        self.manual_var.set("" if pet.remaining is None else str(pet.remaining))
        wiki_pet = self.app.wiki.get(pet.number)
        self.name_label.configure(text=self.app.pet_name(pet))
        self.meta_label.configure(text=wiki_pet.meta_text if wiki_pet else "")
        status_colors = {
            "todo": (theme.GOLD_SOFT, theme.GOLD_DARK),
            "done": (theme.GREEN_SOFT, theme.GREEN),
            "unknown": (theme.BG_SOFT, theme.MUTED),
            "uncaught": (theme.BG_SOFT, theme.MUTED),
        }
        bg, fg = status_colors[pet.status_key]
        self.status_label.configure(text=pet.status_text, bg=bg, fg=fg)
        self.remain_caption.configure(text="捕捉狀態" if pet.is_uncaught else "剩餘星結次數")
        if pet.is_uncaught:
            remain_bg, remain_fg, big, hint = theme.BG_SOFT, theme.MUTED, "—", "尚未捕捉"
        elif pet.remaining is None:
            remain_bg, remain_fg, big, hint = theme.BG_SOFT, theme.MUTED, "—", "尚未讀取"
        elif pet.remaining <= 0:
            remain_bg, remain_fg, big, hint = theme.GREEN_SOFT, theme.GREEN, "0", "獎勵已領完"
        else:
            remain_bg, remain_fg, big, hint = theme.GOLD_SOFT, theme.GOLD_DARK, str(pet.remaining), "次可領取"
        self.remain_card.set_fill(remain_bg)
        for widget in (self.remain_caption, self.remain_big, self.remain_hint):
            widget.configure(bg=remain_bg, fg=remain_fg)
        self.remain_big.configure(text=big)
        self.remain_hint.configure(text=hint)
        for child in self.map_host.winfo_children():
            child.destroy()
        if wiki_pet and wiki_pet.locations:
            for location in wiki_pet.locations[:2]:
                row = tk.Frame(self.map_host, bg=theme.CARD)
                row.pack(fill="x", pady=(0, s(4)))
                count = int(location.get("count") or 0)
                name = str(location.get("map_name") or "捕捉地圖")
                tk.Label(row, text=name, bg=theme.CARD, fg=theme.INK_SOFT, font=f(8.8, "bold"), anchor="w").pack(side="left")
                tk.Label(row, text=f"{count} 點", bg=theme.CARD, fg=theme.MUTED_LIGHT, font=f(8)).pack(side="left", padx=(s(6), 0))
                url = str(location.get("map_url") or wiki_pet.wiki_url or "")
                actions = tk.Frame(row, bg=theme.CARD)
                actions.pack(side="right")
                if url:
                    PillButton(
                        actions, "Wiki", lambda u=url: self.app.open_url(u),
                        variant="secondary", height=26, font_size=7.8,
                        parent_bg=theme.CARD, padx=8,
                    ).pack(side="left", padx=(0, s(4)))
                PillButton(
                    actions, "我們的地圖",
                    lambda p=pet, loc=dict(location): self.app.open_map_for_pet(p, loc),
                    variant="primary", height=26, font_size=7.8,
                    parent_bg=theme.CARD, padx=8,
                ).pack(side="left")
            source = "圖片／地圖：promilia.wiki"
            tk.Label(self.map_host, text=source, bg=theme.CARD, fg=theme.MUTED_LIGHT, font=f(7.5), anchor="w").pack(fill="x", pady=(s(1), 0))
        elif wiki_pet:
            row = tk.Frame(self.map_host, bg=theme.CARD)
            row.pack(fill="x")
            tk.Label(row, text="wiki 尚無座標資料", bg=theme.CARD, fg=theme.MUTED_LIGHT, font=f(8.5), anchor="w").pack(side="left")
            if wiki_pet.wiki_url:
                PillButton(
                    row, "Wiki 頁面", lambda u=wiki_pet.wiki_url: self.app.open_url(u),
                    variant="ghost", height=24, font_size=7.8, parent_bg=theme.CARD, padx=8,
                ).pack(side="right")
        else:
            tk.Label(self.map_host, text="本地 wiki 圖庫沒有此編號", bg=theme.CARD, fg=theme.MUTED_LIGHT, font=f(8.5), anchor="w").pack(fill="x")
        if pet.is_uncaught:
            note = "尚未捕捉；掃描到這隻並解鎖後會更新狀態。"
        elif "沒有星結橫幅" in (pet.note or ""):
            note = "此頁沒有星結橫幅（可能尚未開放或不適用）。"
        else:
            note = pet.raw_banner if ("星結" in pet.raw_banner or "次數" in pet.raw_banner) else ""
        note = note or "數值依遊戲「還可獲得 N 次數獎勵」辨識。"
        self.note_label.configure(text=_safe_trim(note, 70))
        self.game_button.set_enabled(bool(self.app.resolve_source(silent=True)))


class StarCodexApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        ensure_dirs()
        self.S = max(0.75, self.winfo_fpixels("1i") / 96.0)
        theme.set_scale(self.S)
        self.title(APP_TITLE)
        self.configure(bg=theme.BG)
        self._set_window_geometry()
        theme.apply_style(self)
        self.settings = load_settings()
        self.store = CodexStore()
        self.wiki = WikiLibrary()
        self.selected_number: str | None = None
        self.filter_key = "all"
        self.sort_key = tk.StringVar(value="編號")
        self.search_var = tk.StringVar(value="")
        self._search_placeholder = True
        self.page_var = tk.IntVar(value=1)
        self.window_var = tk.StringVar(value="")
        self.window_info = None
        self.windows_by_label: dict[str, object] = {}
        self.requires_admin = False
        self.game_elevated: bool | None = None
        self.self_elevated: bool | None = None
        self.aspect_ok = True
        self.aspect_nonstandard = False
        self.game_aspect = 16 / 9
        self.preview_pil: Image.Image | None = None
        self.preview_photo: ImageTk.PhotoImage | None = None
        self._preview_render_job = None
        self.scan_thread: threading.Thread | None = None
        self.scan_events: queue.Queue = queue.Queue()
        self.stop_event: threading.Event | None = None
        self.scanning = False
        self._scan_finalized = False
        self._scan_mode = ""
        self._current_scan_page = 1
        self._portrait_cache: dict[tuple[str, int, str], ImageTk.PhotoImage] = {}
        self._nav_items: dict[str, SidebarNav] = {}
        self._pet_cards: dict[str, PetCard] = {}
        self._overview_cols = 0
        self._overview_dirty = True
        self._responsive_job = None
        self._responsive_narrow: bool | None = None
        self._update_busy = False
        self._update_cancel = None
        self._update_thread: threading.Thread | None = None
        self._data_update_busy = False
        self._data_update_thread: threading.Thread | None = None
        self.data_update_status_var = tk.StringVar(value="")
        self.update_status_var = tk.StringVar(value="")
        self.overview_page = 0
        self.overview_page_size = 30
        self._filtered_total = 0
        self._resize_job = None
        self._toast_job = None

        self._build_shell()
        self._build_overview()
        self._build_scan_page()
        self._build_guide_page()
        self._build_settings_page()
        self._build_map_page()
        self.show_page("overview")
        self.after(60, self._apply_responsive_layout)
        bridge.export_progress(self.store)
        self.after(80, self._poll_events)
        self.after(200, self._bring_app_forward)
        self.after(350, self._initial_refresh)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<F8>", lambda _e: self.request_stop())
        self.bind("<Configure>", self._on_window_configure, add="+")
        self.bind("<Map>", self._on_window_visibility, add="+")
        self.bind("<Unmap>", self._on_window_visibility, add="+")

    # ------------------------------------------------------------------
    # window / shell
    # ------------------------------------------------------------------
    def _set_window_geometry(self) -> None:
        w = min(s(1280), int(self.winfo_screenwidth() * 0.94))
        h = min(s(800), int(self.winfo_screenheight() * 0.92))
        w = max(w, min(s(1060), self.winfo_screenwidth()))
        h = max(h, min(s(680), self.winfo_screenheight()))
        x = max(0, (self.winfo_screenwidth() - w) // 2)
        y = max(0, (self.winfo_screenheight() - h) // 2 - s(16))
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.minsize(min(s(1080), self.winfo_screenwidth()), min(s(700), self.winfo_screenheight()))

    def _initial_refresh(self) -> None:
        self.refresh_windows(select_default=True)
        # The list was already built by the initial show_page("overview").
        self.refresh_overview(rebuild_list=False)

    def _build_shell(self) -> None:
        self.sidebar = tk.Frame(self, bg=theme.SIDEBAR, width=s(216))
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)
        self._build_sidebar()

        self.main = tk.Frame(self, bg=theme.BG)
        self.main.pack(side="left", fill="both", expand=True)
        self.page_host = tk.Frame(self.main, bg=theme.BG)
        self.page_host.pack(fill="both", expand=True)
        self.statusbar = tk.Frame(self.main, bg=theme.BG, height=s(30))
        self.statusbar.pack(fill="x", side="bottom")
        self.statusbar.pack_propagate(False)
        self.status_dot = tk.Canvas(self.statusbar, width=s(10), height=s(10), bg=theme.BG, highlightthickness=0)
        self.status_dot.pack(side="left", padx=(s(28), s(6)))
        self.status_dot.create_oval(s(2), s(2), s(8), s(8), fill=theme.TEAL, outline="")
        self.status_var = tk.StringVar(value="就緒")
        tk.Label(self.statusbar, textvariable=self.status_var, bg=theme.BG, fg=theme.MUTED, font=f(8.5)).pack(side="left")
        tk.Label(
            self.statusbar, text="F8 停止掃描  ·  v" + __version__,
            bg=theme.BG, fg=theme.MUTED_LIGHT, font=f(8.5),
        ).pack(side="right", padx=s(28))

        self.pages: dict[str, tk.Frame] = {}
        for key in ("overview", "scan", "map", "guide", "settings"):
            page = tk.Frame(self.page_host, bg=theme.BG)
            self.pages[key] = page

    def _build_sidebar(self) -> None:
        brand = tk.Frame(self.sidebar, bg=theme.SIDEBAR, height=s(108))
        brand.pack(fill="x")
        brand.pack_propagate(False)
        logo = tk.Canvas(brand, width=s(46), height=s(46), bg=theme.SIDEBAR, highlightthickness=0)
        logo.place(x=s(20), y=s(28))
        logo.create_oval(s(1), s(1), s(45), s(45), fill=theme.SIDEBAR_SOFT, outline=theme.TEAL_DARK)
        logo.create_text(s(23), s(22), text="✦", fill=theme.TEAL_MID, font=f(19, "bold"))
        tk.Label(brand, text="藍原科技", bg=theme.SIDEBAR, fg="#FFFFFF", font=f(15, "bold")).place(x=s(76), y=s(27))
        tk.Label(brand, text="震撼人心", bg=theme.SIDEBAR, fg=theme.SIDEBAR_MUTED, font=f(9)).place(x=s(78), y=s(54))

        tk.Frame(self.sidebar, bg="#245048", height=1).pack(fill="x", padx=s(18), pady=(0, s(12)))

        nav_specs = [
            ("overview", "總覽"),
            ("scan", "掃描中心"),
            ("map", "即時地圖"),
            ("guide", "使用說明"),
            ("settings", "設定"),
        ]
        for key, label in nav_specs:
            item = SidebarNav(self.sidebar, label, lambda k=key: self.show_page(k))
            item.pack(padx=s(16), pady=s(2))
            self._nav_items[key] = item

        tk.Frame(self.sidebar, bg=theme.SIDEBAR).pack(fill="both", expand=True)

        self.sidebar_status = RoundedCard(
            self.sidebar, fill=theme.SIDEBAR_SOFT, border="#28554B",
            radius=13, shadow=False, height=s(104), parent_bg=theme.SIDEBAR,
        )
        self.sidebar_status.pack(fill="x", padx=s(14), pady=(0, s(12)))
        sb = self.sidebar_status.body
        tk.Label(sb, text="遊戲連線", bg=theme.SIDEBAR_SOFT, fg=theme.SIDEBAR_MUTED, font=f(8.5)).pack(anchor="w", padx=s(12), pady=(s(10), s(2)))
        row = tk.Frame(sb, bg=theme.SIDEBAR_SOFT)
        row.pack(fill="x", padx=s(12))
        self.side_dot = tk.Canvas(row, width=s(8), height=s(8), bg=theme.SIDEBAR_SOFT, highlightthickness=0)
        self.side_dot.pack(side="left", padx=(0, s(6)))
        self.side_dot.create_oval(0, 0, s(8), s(8), fill=theme.MUTED_LIGHT, outline="")
        self.side_conn_var = tk.StringVar(value="未偵測")
        tk.Label(row, textvariable=self.side_conn_var, bg=theme.SIDEBAR_SOFT, fg="#FFFFFF", font=f(9.5, "bold")).pack(side="left")
        self.side_detail_var = tk.StringVar(value="按下方重新偵測")
        tk.Label(sb, textvariable=self.side_detail_var, bg=theme.SIDEBAR_SOFT, fg=theme.SIDEBAR_MUTED, font=f(8), wraplength=s(168), justify="left").pack(anchor="w", padx=s(12), pady=(s(2), 0))
        refresh = tk.Label(sb, text="重新偵測", bg=theme.SIDEBAR_SOFT, fg=theme.TEAL_MID, font=f(8, "bold"), cursor="hand2")
        refresh.pack(anchor="w", padx=s(12), pady=(s(3), s(6)))
        refresh.bind("<ButtonRelease-1>", lambda e: self.refresh_windows(select_default=True, announce=True))

        update_row = tk.Frame(self.sidebar, bg=theme.SIDEBAR)
        update_row.pack(fill="x", padx=s(20), pady=(0, s(4)))
        tk.Label(
            update_row, text="Windows OCR  ·  v" + __version__,
            bg=theme.SIDEBAR, fg="#5E8378", font=f(7.5),
        ).pack(side="left")
        update_link = tk.Label(
            update_row, text="檢查更新", bg=theme.SIDEBAR, fg=theme.TEAL_MID,
            font=f(7.5, "bold"), cursor="hand2",
        )
        update_link.pack(side="right")
        update_link.bind("<ButtonRelease-1>", lambda _e: self.check_updates())
        tk.Label(
            self.sidebar, textvariable=self.update_status_var,
            bg=theme.SIDEBAR, fg=theme.SIDEBAR_MUTED, font=f(7),
        ).pack(anchor="w", padx=s(20), pady=(0, s(10)))

    def show_page(self, key: str) -> None:
        for name, page in self.pages.items():
            if name != key:
                page.pack_forget()
        target = self.pages[key]
        if not target.winfo_ismapped():
            target.pack(fill="both", expand=True)
        target.tkraise()
        target.update_idletasks()
        for name, item in self._nav_items.items():
            item.set_active(name == key)
        self.current_page_key = key
        if key == "overview":
            self.refresh_overview(rebuild_list=self._overview_dirty)
        elif key == "map":
            self.map_panel.start()
            self.map_panel.set_page_active(True)
        else:
            self.map_panel.set_page_active(False)
        self._update_status_bar()

    def _on_window_visibility(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        def apply() -> None:
            try:
                active = self.state() != "iconic"
            except tk.TclError:
                active = True
            self.map_panel.set_window_active(active)
        self.after(50, apply)

    def show_scan_page(self) -> None:
        self.show_page("scan")

    def _update_status_bar(self) -> None:
        if self.scanning:
            self.status_var.set("掃描中 · 按 F8 或停止按鈕可中止")
            self.status_dot.delete("all")
            self.status_dot.create_oval(s(2), s(2), s(8), s(8), fill=theme.GOLD, outline="")
        else:
            self.status_var.set("就緒")
            self.status_dot.delete("all")
            self.status_dot.create_oval(s(2), s(2), s(8), s(8), fill=theme.TEAL, outline="")

    # ------------------------------------------------------------------
    # overview
    # ------------------------------------------------------------------
    def _build_overview(self) -> None:
        page = self.pages["overview"]
        outer = tk.Frame(page, bg=theme.BG)
        outer.pack(fill="both", expand=True, padx=s(26), pady=(s(18), s(8)))
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(3, weight=1)

        header = tk.Frame(outer, bg=theme.BG)
        header.grid(row=0, column=0, sticky="ew", pady=(0, s(14)))
        header.grid_columnconfigure(0, weight=1)
        self._overview_header = header
        title_wrap = tk.Frame(header, bg=theme.BG)
        title_wrap.grid(row=0, column=0, sticky="w")
        self._overview_title = title_wrap
        tk.Label(title_wrap, text="星結進度總覽", bg=theme.BG, fg=theme.INK, font=f(23, "bold")).pack(anchor="w")
        self.subtitle_var = tk.StringVar(value="掌握每隻星寵還差幾次星結。")
        tk.Label(title_wrap, textvariable=self.subtitle_var, bg=theme.BG, fg=theme.MUTED, font=f(9.5)).pack(anchor="w", pady=(s(2), 0))
        actions = tk.Frame(header, bg=theme.BG)
        actions.grid(row=0, column=1, sticky="e")
        self._overview_actions = actions
        PillButton(actions, "重新整理", self.refresh_overview, variant="secondary", height=36, font_size=9.5, parent_bg=theme.BG).pack(side="left", padx=(0, s(8)))
        PillButton(actions, "前往掃描", self.show_scan_page, variant="primary", height=36, font_size=9.5, parent_bg=theme.BG).pack(side="left")

        stats = tk.Frame(outer, bg=theme.BG)
        stats.grid(row=1, column=0, sticky="ew", pady=(0, s(12)))
        self._stats_frame = stats
        for i in range(4):
            stats.grid_columnconfigure(i, weight=1, uniform="stats")
        self.stat_total = StatCard(stats, "已收錄星寵", theme.TEAL, theme.TEAL_SOFT, "✦")
        self.stat_todo = StatCard(stats, "待完成星結", theme.GOLD_DARK, theme.GOLD_SOFT, "◷")
        self.stat_done = StatCard(stats, "星結已領完", theme.GREEN, theme.GREEN_SOFT, "✓")
        self.stat_remaining = StatCard(stats, "剩餘總次數", theme.RED, theme.RED_SOFT, "↻")
        self._stat_cards = [self.stat_total, self.stat_todo, self.stat_done, self.stat_remaining]
        for i, card in enumerate(self._stat_cards):
            card.card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else s(6), 0 if i == 3 else s(6)))

        filters = tk.Frame(outer, bg=theme.BG)
        filters.grid(row=2, column=0, sticky="ew", pady=(0, s(10)))
        filters.grid_columnconfigure(1, weight=1)
        self._filters_frame = filters
        search_card = RoundedCard(filters, fill=theme.CARD, border=theme.LINE, radius=18, shadow=False, height=s(36), width=s(232), parent_bg=theme.BG)
        search_card.grid(row=0, column=0, sticky="w")
        self._search_card = search_card
        sb = search_card.body
        tk.Label(sb, text="⌕", bg=theme.CARD, fg=theme.MUTED, font=f(13)).pack(side="left", padx=(s(10), s(4)))
        self.search_var.trace_add("write", self._on_search_changed)
        self.search_entry = tk.Entry(
            sb, textvariable=self.search_var, bg=theme.CARD, fg=theme.INK,
            insertbackground=theme.INK, relief="flat", bd=0, highlightthickness=0,
            font=f(9.5), width=18,
        )
        self.search_entry.pack(side="left", fill="both", expand=True, padx=(0, s(10)), pady=s(4))
        self.search_placeholder = tk.Label(
            sb, text="搜尋編號或名稱", bg=theme.CARD, fg=theme.MUTED_LIGHT,
            font=f(9), cursor="xterm",
        )
        self.search_placeholder.place(x=s(32), rely=0.5, anchor="w")
        self.search_placeholder.bind("<Button-1>", lambda e: self.search_entry.focus_set())
        self.search_entry.bind("<FocusIn>", self._on_search_focus)
        self.search_entry.bind("<FocusOut>", self._on_search_blur)
        self._update_search_placeholder()

        chipbar = tk.Frame(filters, bg=theme.BG)
        chipbar.grid(row=0, column=1, sticky="w", padx=s(12))
        self._filter_chipbar = chipbar
        self.filter_chips: dict[str, Chip] = {}
        for key, label in FILTERS:
            chip = Chip(chipbar, label, lambda k=key: self.set_filter(k), active=(key == "all"), parent_bg=theme.BG)
            chip.pack(side="left", padx=(0, s(6)))
            self.filter_chips[key] = chip

        sort_wrap = tk.Frame(filters, bg=theme.BG)
        sort_wrap.grid(row=0, column=2, sticky="e")
        self._sort_wrap = sort_wrap
        tk.Label(sort_wrap, text="排序", bg=theme.BG, fg=theme.MUTED, font=f(8.5)).pack(side="left", padx=(0, s(5)))
        self.sort_combo = ttk.Combobox(
            sort_wrap, textvariable=self.sort_key, values=["編號", "剩餘次數", "最近掃描"],
            state="readonly", width=9, font=f(9),
        )
        self.sort_combo.pack(side="left")
        self.sort_combo.bind("<<ComboboxSelected>>", self._on_sort_changed)

        body = tk.Frame(outer, bg=theme.BG)
        body.grid(row=3, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, minsize=s(340))
        body.grid_rowconfigure(0, weight=1)
        self.overview_body = body

        self.list_holder = tk.Frame(body, bg=theme.BG)
        self.list_holder.grid(row=0, column=0, sticky="nsew", padx=(0, s(16)))
        self.list_holder.grid_rowconfigure(0, weight=1)
        self.list_holder.grid_columnconfigure(0, weight=1)
        self.pet_list_scroll = ScrollFrame(self.list_holder, bg=theme.BG)
        self.pet_list_scroll.grid(row=0, column=0, sticky="nsew")
        self.pet_list_scroll.canvas.bind("<Configure>", self._on_list_resize, add="+")

        self.list_footer = tk.Frame(self.list_holder, bg=theme.BG)
        self.list_footer.grid(row=1, column=0, sticky="ew", pady=(s(6), 0))
        self.list_footer.grid_columnconfigure(1, weight=1)
        self.page_prev = PillButton(
            self.list_footer, "‹ 上一頁", lambda: self.change_overview_page(-1),
            variant="secondary", height=30, font_size=8.5, parent_bg=theme.BG,
        )
        self.page_prev.grid(row=0, column=0, sticky="w")
        self.page_label = tk.Label(
            self.list_footer, text="第 1/1 頁", bg=theme.BG, fg=theme.MUTED,
            font=f(8.5),
        )
        self.page_label.grid(row=0, column=1)
        self.page_next = PillButton(
            self.list_footer, "下一頁 ›", lambda: self.change_overview_page(1),
            variant="secondary", height=30, font_size=8.5, parent_bg=theme.BG,
        )
        self.page_next.grid(row=0, column=2, sticky="e")

        self.inspector_host = tk.Frame(body, bg=theme.BG, width=s(340))
        self.inspector_host.grid(row=0, column=1, sticky="nsew")
        self.inspector_host.grid_propagate(False)
        self.inspector_host.pack_propagate(False)
        self.inspector_host.grid_rowconfigure(0, weight=1)
        self.inspector_host.grid_columnconfigure(0, weight=1)
        self.inspector = Inspector(self, self.inspector_host)
        self.inspector.card.pack(fill="both", expand=True)
        self.inspector.show_empty()

    def _on_window_configure(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        if self._responsive_job is not None:
            try:
                self.after_cancel(self._responsive_job)
            except tk.TclError:
                pass
        self._responsive_job = self.after(120, self._apply_responsive_layout)

    def _apply_responsive_layout(self) -> None:
        self._responsive_job = None
        width = self.winfo_width()
        narrow = width < s(950)
        if narrow == self._responsive_narrow:
            return
        self._responsive_narrow = narrow
        self._layout_overview_header(narrow)
        self._layout_overview_stats(narrow)
        self._layout_overview_filters(narrow)

    def _layout_overview_header(self, narrow: bool) -> None:
        if not hasattr(self, "_overview_header"):
            return
        header = self._overview_header
        actions = self._overview_actions
        if narrow:
            actions.grid(row=1, column=0, columnspan=2, sticky="w", pady=(s(8), 0))
        else:
            actions.grid(row=0, column=1, columnspan=1, sticky="e", pady=0)
        header.grid_columnconfigure(0, weight=1)
        header.grid_columnconfigure(1, weight=0)

    def _layout_overview_stats(self, narrow: bool) -> None:
        if not hasattr(self, "_stats_frame"):
            return
        frame = self._stats_frame
        cols = 2 if narrow else 4
        for index, card in enumerate(self._stat_cards):
            row, col = divmod(index, cols)
            card.card.grid(
                row=row, column=col, sticky="nsew",
                padx=(0 if col == 0 else s(6), 0 if col == cols - 1 else s(6)),
                pady=(0 if row == 0 else s(6), 0),
            )
        for column in range(4):
            frame.grid_columnconfigure(
                column,
                weight=1 if column < cols else 0,
                uniform="stats" if column < cols else "",
            )

    def _layout_overview_filters(self, narrow: bool) -> None:
        if not hasattr(self, "_filters_frame"):
            return
        if narrow:
            self._search_card.grid(row=0, column=0, sticky="w")
            self._sort_wrap.grid(row=0, column=1, sticky="e")
            self._filter_chipbar.grid(
                row=1, column=0, columnspan=2, sticky="w", padx=0, pady=(s(6), 0)
            )
            self._filters_frame.grid_columnconfigure(1, weight=1)
        else:
            self._search_card.grid(row=0, column=0, sticky="w")
            self._filter_chipbar.grid(row=0, column=1, columnspan=1, sticky="w", padx=s(12), pady=0)
            self._sort_wrap.grid(row=0, column=2, columnspan=1, sticky="e")
            self._filters_frame.grid_columnconfigure(1, weight=1)

    def _on_list_resize(self, event: tk.Event) -> None:
        if self._resize_job:
            self.after_cancel(self._resize_job)
        self._resize_job = self.after(180, self._rebuild_for_width, event.width)

    def _rebuild_for_width(self, width: int) -> None:
        cols = self._columns_for_width(width)
        if cols != self._overview_cols:
            self._overview_cols = cols
            self.refresh_pet_list()

    def _columns_for_width(self, width: int | None = None) -> int:
        if width is None:
            width = self.pet_list_scroll.canvas.winfo_width()
        if width < 10:
            width = s(680)
        if width < s(520):
            return 1
        cols = max(2, min(3, int((width + s(12)) // s(315))))
        return cols

    def _on_search_changed(self, *_args) -> None:
        self._update_search_placeholder()
        self.overview_page = 0
        self.refresh_pet_list()
        self._refresh_inspector()

    def _on_search_focus(self, _event: tk.Event) -> None:
        self._search_placeholder = False
        if hasattr(self, "search_placeholder"):
            self.search_placeholder.place_forget()

    def _on_search_blur(self, _event: tk.Event) -> None:
        self._search_placeholder = not bool(self.search_var.get().strip())
        self._update_search_placeholder()

    def _update_search_placeholder(self) -> None:
        if not hasattr(self, "search_placeholder"):
            return
        if self.search_var.get().strip():
            self.search_placeholder.place_forget()
        elif not self.focus_get() == self.search_entry:
            self.search_placeholder.place(x=s(32), rely=0.5, anchor="w")

    def set_filter(self, key: str) -> None:
        self.filter_key = key
        self.overview_page = 0
        for k, chip in self.filter_chips.items():
            chip.set_active(k == key)
        self.refresh_pet_list()
        self._refresh_inspector()

    def _all_codex_pets(self) -> list[PetRecord]:
        """All local-wiki pets, with unscanned ones as uncaught placeholders."""
        records = dict(self.store.pets)
        ordered = self.wiki.ordered_numbers()
        pets: list[PetRecord] = []
        for number in ordered:
            record = records.pop(number, None)
            if record is not None:
                pets.append(record)
                continue
            wiki_pet = self.wiki.get(number)
            pets.append(
                PetRecord(
                    number=number,
                    name=wiki_pet.name if wiki_pet else "",
                    source="wiki",
                    note="尚未捕捉；掃描後更新",
                )
            )
        pets.extend(records.values())
        pets.sort(key=lambda p: number_sort_key(p.number))
        return pets

    def _filtered_pets(self) -> list[PetRecord]:
        pets = self._all_codex_pets()
        query = self.search_var.get().strip().lower()
        if self.filter_key == "uncaught":
            pets = [p for p in pets if p.is_uncaught]
        elif self.filter_key == "todo":
            pets = [p for p in pets if p.status_key == "todo"]
        elif self.filter_key == "done":
            pets = [p for p in pets if p.status_key == "done"]
        elif self.filter_key == "unknown":
            pets = [p for p in pets if p.status_key == "unknown"]
        if query:
            pets = [
                p for p in pets
                if query in p.number.lower()
                or query in self.pet_name(p).lower()
                or query in f"no.{p.number}"
            ]
        sort_mode = self.sort_key.get()
        if sort_mode == "剩餘次數":
            pets.sort(key=lambda p: (p.remaining is None, -(p.remaining or 0), number_sort_key(p.number)))
        elif sort_mode == "最近掃描":
            pets.sort(key=lambda p: p.updated_at or "", reverse=True)
        else:
            pets.sort(key=lambda p: number_sort_key(p.number))
        return pets

    def refresh_overview(self, *, rebuild_list: bool = True) -> None:
        stats = self.store.stats()
        total_codex = len(self.wiki) or len(self._all_codex_pets())
        uncaught = max(0, total_codex - stats["total"])
        self.stat_total.set(str(stats["total"]), f"已捕捉／共 {total_codex}")
        self.stat_todo.set(str(stats["todo"]), "待完成星結")
        self.stat_done.set(str(stats["done"]), "星結已領完")
        self.stat_remaining.set(str(stats["remaining_total"]), "剩餘總次數")
        if self.store.updated_at:
            self.subtitle_var.set(
                f"未捕捉 {uncaught} / {total_codex} 隻 · 上次掃描：{pretty_time(self.store.updated_at)}"
            )
        else:
            self.subtitle_var.set(f"未捕捉 {uncaught} / {total_codex} 隻 · 尚未掃描，全部預設未捕捉")
        if rebuild_list:
            self.refresh_pet_list()
        self._refresh_inspector()
        self._refresh_sidebar_status()

    def refresh_pet_list(self) -> None:
        if not hasattr(self, "pet_list_scroll"):
            return
        inner = self.pet_list_scroll.inner
        for child in inner.winfo_children():
            child.destroy()
        self._pet_cards.clear()
        all_pets = self._filtered_pets()
        self._filtered_total = len(all_pets)
        page_size = max(1, int(self.overview_page_size))
        total_pages = max(1, (len(all_pets) + page_size - 1) // page_size)
        self.overview_page = max(0, min(self.overview_page, total_pages - 1))
        start = self.overview_page * page_size
        pets = all_pets[start:start + page_size]

        if self.selected_number and not any(p.number == self.selected_number for p in all_pets):
            self.selected_number = all_pets[0].number if all_pets else None
        if pets and self.selected_number and not any(p.number == self.selected_number for p in pets):
            self.selected_number = pets[0].number

        self._update_pagination(total_pages)
        cols = self._columns_for_width()
        self._overview_cols = cols
        for col in range(cols):
            inner.grid_columnconfigure(col, weight=1, uniform="petcards")
        for col in range(cols, 4):
            inner.grid_columnconfigure(col, weight=0)

        if not pets:
            self.list_footer.grid_remove()
            self._build_empty_list(inner, cols)
            self._overview_dirty = False
            return

        self.list_footer.grid()
        gap = s(12)
        for index, pet in enumerate(pets):
            row, col = divmod(index, cols)
            card = PetCard(self, inner, pet)
            card.card.grid(
                row=row, column=col, sticky="nsew",
                padx=(0 if col == 0 else gap // 2, 0 if col == cols - 1 else gap // 2),
                pady=(0, gap),
            )
            card.set_selected(pet.number == self.selected_number)
            self._pet_cards[pet.number] = card
        self._overview_dirty = False

    def _update_pagination(self, total_pages: int) -> None:
        if not hasattr(self, "page_label"):
            return
        self.page_label.configure(
            text=f"第 {self.overview_page + 1}/{total_pages} 頁 · 共 {self._filtered_total} 隻"
        )
        self.page_prev.set_enabled(self.overview_page > 0)
        self.page_next.set_enabled(self.overview_page + 1 < total_pages)

    def change_overview_page(self, delta: int) -> None:
        if not self._filtered_total:
            return
        total_pages = max(1, (self._filtered_total + self.overview_page_size - 1) // self.overview_page_size)
        target = max(0, min(total_pages - 1, self.overview_page + delta))
        if target == self.overview_page:
            return
        self.overview_page = target
        self.refresh_pet_list()
        self._refresh_inspector()
        self.pet_list_scroll.scroll_to_top()

    def _on_sort_changed(self, _event: tk.Event) -> None:
        self.overview_page = 0
        self.refresh_pet_list()
        self._refresh_inspector()

    def _build_empty_list(self, inner: tk.Frame, cols: int) -> None:
        if not self.store.pets:
            card = RoundedCard(inner, fill=theme.CARD, border=theme.LINE, radius=18, shadow=True, height=s(300))
            card.grid(row=0, column=0, columnspan=cols, sticky="nsew")
            body = card.body
            icon = tk.Canvas(body, width=s(76), height=s(76), bg=theme.CARD, highlightthickness=0)
            icon.pack(pady=(s(38), s(10)))
            icon.create_oval(s(2), s(2), s(74), s(74), fill=theme.TEAL_SOFT, outline="")
            icon.create_text(s(38), s(35), text="✦", fill=theme.TEAL, font=f(27, "bold"))
            tk.Label(body, text="還沒有掃描紀錄", bg=theme.CARD, fg=theme.INK, font=f(18, "bold")).pack()
            tk.Label(
                body,
                text="把遊戲開到「星臨圖誌」→「圖鑑選擇」第一頁，\n再到掃描中心按「自動掃描全部」。",
                bg=theme.CARD, fg=theme.MUTED, font=f(9.5), justify="center", pady=s(8),
            ).pack()
            map_count = sum(1 for pet in self.wiki.pets.values() if pet.capture_count)
            tk.Label(
                body, text=f"Wiki 圖庫已載入 {len(self.wiki)} 隻星寵 · {map_count} 隻有捕捉地圖",
                bg=theme.CARD, fg=theme.MUTED_LIGHT, font=f(8),
            ).pack()
            buttons = tk.Frame(body, bg=theme.CARD)
            buttons.pack(pady=(s(4), s(24)))
            PillButton(buttons, "查看使用說明", lambda: self.show_page("guide"), variant="secondary", height=36, font_size=9.5, parent_bg=theme.CARD).pack(side="left", padx=(0, s(8)))
            PillButton(buttons, "前往掃描", self.show_scan_page, variant="primary", height=36, font_size=9.5, parent_bg=theme.CARD).pack(side="left")
        else:
            msg = "沒有符合篩選條件的星寵。" if self.filter_key != "all" or self.search_var.get().strip() else "目前沒有資料。"
            tk.Label(inner, text=msg, bg=theme.BG, fg=theme.MUTED, font=f(10)).grid(
                row=0, column=0, columnspan=cols, pady=s(50), sticky="n"
            )

    def _refresh_inspector(self) -> None:
        pets = self._all_codex_pets()
        pet = next((p for p in pets if p.number == self.selected_number), None)
        if pet is None and pets:
            pet = pets[0]
            self.selected_number = pet.number
        if pet:
            self.inspector.show_pet(pet)
            for number, card in self._pet_cards.items():
                if (number == self.selected_number) != card.selected:
                    card.set_selected(number == self.selected_number)
        else:
            self.selected_number = None
            self.inspector.show_empty()

    def update_manual_progress(self, number: str, remaining: int) -> None:
        """Persist a user correction and protect it from later OCR misses."""
        remaining = max(0, min(20, int(remaining)))
        wiki_pet = self.wiki.get(number)
        ordered = list(self.wiki.ordered_numbers())
        try:
            index = ordered.index(str(number))
        except ValueError:
            index = -1
        page = index // 24 + 1 if index >= 0 else 1
        slot = index % 24 + 1 if index >= 0 else 0
        old = self.store.get(number)
        record = PetRecord(
            number=str(number),
            name=wiki_pet.name if wiki_pet else (old.name if old else ""),
            remaining=remaining,
            claimed=remaining <= 0,
            tasks=list(old.tasks) if old else [],
            raw_banner=old.raw_banner if old else "",
            page=page,
            slot=slot,
            portrait=old.portrait if old else "",
            updated_at=now_iso(),
            note="手動更新",
            source="manual",
        )
        self.store.merge(record)
        self.store.save()
        bridge.export_progress(self.store)
        try:
            self.map_panel.refresh_progress()
        except Exception:
            pass
        self.refresh_overview()
        self.toast(f"NO.{number} 已更新為剩餘 {remaining} 次")

    def select_pet(self, number: str) -> None:
        if self.selected_number == number:
            return
        self.selected_number = number
        for key, card in self._pet_cards.items():
            card.set_selected(key == number)
        pet = next((p for p in self._all_codex_pets() if p.number == number), None)
        if pet:
            self.inspector.show_pet(pet)

    def pet_name(self, pet: PetRecord) -> str:
        return self.wiki.name(pet.number) or pet.display_name

    def open_map_for_pet(self, pet: PetRecord, location: dict[str, object]) -> None:
        """Open the embedded map and jump to this pet's spawn point."""
        self.show_page("map")
        self.map_panel.focus_pet(pet.number, location)

    def open_url(self, url: str) -> None:
        if not url or not url.startswith(("https://", "http://")):
            return
        try:
            webbrowser.open(url)
        except Exception as exc:  # noqa: BLE001 - browser problems must not crash the app
            self.toast(f"無法開啟連結：{exc}")

    # ------------------------------------------------------------------
    # wiki / map data updater
    # ------------------------------------------------------------------
    def check_data_updates(self) -> None:
        if self.scanning:
            self.toast("掃描中，請先停止再更新圖資")
            return
        if self._data_update_busy:
            self.toast("圖資檢查或下載正在進行")
            return
        self._data_update_busy = True
        self.data_update_status_var.set("檢查圖資中…")
        self._data_update_thread = threading.Thread(
            target=self._data_check_worker, daemon=True, name="starcodex-data-check",
        )
        self._data_update_thread.start()

    def _data_check_worker(self) -> None:
        try:
            remote = data_update.fetch_manifest()
            self.after(0, lambda: self._on_data_checked(remote, None))
        except Exception as exc:  # noqa: BLE001
            self.after(0, lambda: self._on_data_checked(None, str(exc)))

    def _on_data_checked(self, remote, error: str | None) -> None:
        if error or remote is None:
            self._data_update_busy = False
            self.data_update_status_var.set("圖資檢查失敗")
            messagebox.showinfo(
                "更新圖資",
                f"無法取得圖資清單。\n\n{error or '未知錯誤'}\n\n目前仍使用內建資料。",
                parent=self,
            )
            return
        current = data_update.current_manifest()
        if not data_update.is_newer(remote, current):
            self._data_update_busy = False
            self.data_update_status_var.set(f"圖資已是最新：{remote.version}")
            messagebox.showinfo(
                "更新圖資",
                f"目前圖資已是最新。\n\n版本：{remote.version}\n"
                f"Wiki：{remote.wiki_version}\n地圖：{remote.map_version}",
                parent=self,
            )
            return
        if not remote.bundle_url:
            self._data_update_busy = False
            self.data_update_status_var.set(f"發現新版本 {remote.version}，尚未提供下載包")
            messagebox.showinfo(
                "更新圖資",
                f"發現新圖資 {remote.version}，但發布者尚未提供下載包。\n"
                "目前仍使用內建資料。",
                parent=self,
            )
            return
        if not messagebox.askyesno(
            "更新圖資",
            f"發現新圖資：{remote.version}\n"
            f"Wiki：{remote.wiki_version}\n地圖：{remote.map_version}\n\n"
            "只會更新 assets 與 maps；data/ 的捕捉紀錄不會被刪除。\n要下載並套用嗎？",
            parent=self,
        ):
            self._data_update_busy = False
            self.data_update_status_var.set("已取消圖資更新")
            return
        self.data_update_status_var.set("下載圖資中…")
        self._data_update_thread = threading.Thread(
            target=self._data_download_worker, args=(remote,),
            daemon=True, name="starcodex-data-download",
        )
        self._data_update_thread.start()

    def _data_download_worker(self, remote) -> None:
        try:
            def progress(done: int, total: int) -> None:
                percent = int(done * 100 / total) if total else 0
                self.after(0, lambda: self.data_update_status_var.set(
                    f"下載圖資 {percent}% · {done / 1048576:.1f} MB"
                ))

            bundle = data_update.download_bundle(remote, progress=progress)
            data_update.apply_bundle(bundle, remote)
            self.after(0, lambda: self._on_data_updated(remote, None))
        except Exception as exc:  # noqa: BLE001
            self.after(0, lambda: self._on_data_updated(None, str(exc)))

    def _on_data_updated(self, remote, error: str | None) -> None:
        self._data_update_busy = False
        if error or remote is None:
            self.data_update_status_var.set("圖資更新失敗")
            messagebox.showerror("更新圖資", f"圖資更新失敗。\n\n{error or '未知錯誤'}", parent=self)
            return
        self.wiki.reload()
        self._overview_dirty = True
        self.data_update_status_var.set(f"圖資已更新：{remote.version}")
        messagebox.showinfo(
            "更新圖資",
            "圖資已更新。\n\nWiki 已重新載入；新地圖／新區域請重新開啟程式。\n"
            "捕捉紀錄與 data/ 均未變動。",
            parent=self,
        )

    # ------------------------------------------------------------------
    # update download
    # ------------------------------------------------------------------
    def check_updates(self) -> None:
        if self.scanning:
            self.toast("掃描進行中，請先停止掃描再更新")
            return
        if self._update_busy:
            self.toast("更新檢查／下載進行中")
            return
        self._update_busy = True
        self.update_status_var.set("檢查更新中…")
        self._update_thread = threading.Thread(
            target=self._update_check_worker, daemon=True, name="starcodex-update-check",
        )
        self._update_thread.start()

    def _update_check_worker(self) -> None:
        try:
            release = updater.fetch_latest()
            self.after(0, lambda: self._on_update_checked(release, None))
        except Exception as exc:  # noqa: BLE001 - network/API errors are user-visible
            self.after(0, lambda: self._on_update_checked(None, str(exc)))

    def _on_update_checked(self, release: updater.Release | None, error: str | None) -> None:
        if error or release is None:
            self._update_busy = False
            self.update_status_var.set("檢查更新失敗")
            if messagebox.askyesno(
                "無法檢查更新",
                f"{error or '未知錯誤'}\n\n要開啟 GitHub Releases 手動下載嗎？",
                parent=self,
            ):
                self.open_url(updater.RELEASES_PAGE)
            return
        if not updater.is_newer(release.version, __version__):
            self._update_busy = False
            self.update_status_var.set(f"已是最新 v{__version__}")
            messagebox.showinfo("檢查更新", f"目前 v{__version__} 已是最新版本。", parent=self)
            return
        size = release.asset_size / 1024 / 1024 if release.asset_size else 0
        size_text = f"{size:.1f} MB" if size else "未知大小"
        details = _safe_trim(release.body, 260)
        if not messagebox.askyesno(
            "發現新版本",
            f"目前版本：v{__version__}\n最新版本：v{release.version}\n\n"
            f"下載：{release.asset_name}（{size_text}）\n\n"
            f"{details}\n\n要直接下載到更新資料夾嗎？",
            parent=self,
        ):
            self._update_busy = False
            self.update_status_var.set("已取消更新")
            return
        self._start_update_download(release)

    def _start_update_download(self, release: updater.Release) -> None:
        self._update_cancel = threading.Event()
        self.update_status_var.set(f"下載 v{release.version}…")

        def worker() -> None:
            try:
                path = updater.download_release(
                    release,
                    progress=lambda done, total: self.after(
                        0, self._update_progress, done, total
                    ),
                    cancel=self._update_cancel,
                )
                self.after(0, lambda: self._on_update_downloaded(path))
            except Exception as exc:  # noqa: BLE001
                self.after(0, lambda: self._on_update_failed(str(exc)))

        self._update_thread = threading.Thread(
            target=worker, daemon=True, name="starcodex-update-download",
        )
        self._update_thread.start()

    def _update_progress(self, done: int, total: int) -> None:
        if total:
            percent = min(100, int(done * 100 / total))
            self.update_status_var.set(f"下載更新 {percent}%")
        else:
            self.update_status_var.set(f"下載更新 {done // (1024 * 1024)} MB")

    def _on_update_downloaded(self, path: Path) -> None:
        self._update_busy = False
        self.update_status_var.set("更新已下載")
        if getattr(sys, "frozen", False) and not self.scanning:
            if messagebox.askyesno(
                "更新下載完成",
                f"已下載：{path.name}\n\n"
                "要立即關閉助手、安裝更新並自動重啟嗎？\n"
                "data/ 會保留，不會覆蓋你的掃描紀錄。",
                parent=self,
            ):
                try:
                    updater.launch_installer(
                        path,
                        Path(sys.executable).resolve().parent,
                        Path(sys.executable).resolve(),
                        os.getpid(),
                    )
                    self._on_close()
                    return
                except Exception as exc:  # noqa: BLE001
                    messagebox.showerror("無法啟動更新", str(exc), parent=self)
        try:
            os.startfile(updater.UPDATE_DIR)
        except OSError:
            pass
        messagebox.showinfo(
            "更新下載完成",
            f"已下載：{path.name}\n\n"
            "請關閉助手，解壓縮覆蓋目前程式資料夾即可。\n"
            "更新前請保留 data/ 資料夾；地圖快取可重新建立。",
            parent=self,
        )

    def _on_update_failed(self, error: str) -> None:
        self._update_busy = False
        self.update_status_var.set("更新下載失敗")
        if messagebox.askyesno(
            "更新下載失敗",
            f"{error}\n\n要開啟 GitHub Releases 手動下載嗎？",
            parent=self,
        ):
            self.open_url(updater.RELEASES_PAGE)

    def portrait_for(self, pet: PetRecord, size: int, *, bg: str = theme.CARD, radius: int | None = None) -> ImageTk.PhotoImage:
        key = (pet.number, size, bg, radius)
        if key in self._portrait_cache:
            return self._portrait_cache[key]
        image = None
        wiki_image = self.wiki.portrait_path(pet.number)
        if wiki_image is not None:
            try:
                image = Image.open(wiki_image).convert("RGBA")
            except (OSError, ValueError):
                image = None
        if image is None and pet.portrait:
            path = DATA_DIR / pet.portrait
            try:
                image = Image.open(path).convert("RGB")
            except (OSError, ValueError):
                image = None
        if image is None:
            photo = placeholder_portrait(pet.number, size, bg=bg)
        else:
            photo = rounded_photo(image, size, bg=bg, radius=radius if radius is not None else max(8, size // 5))
        self._portrait_cache[key] = photo
        return photo

    def _update_elevation_state(self) -> None:
        if self.window_info is None or not self._window_exists(self.window_info.hwnd):
            self.requires_admin = False
            self.game_elevated = None
            self.self_elevated = process_elevated()
            self.aspect_ok = True
            self.aspect_nonstandard = False
            if hasattr(self, "admin_button"):
                self.admin_button.grid_remove()
            return
        self.self_elevated = process_elevated()
        self.game_elevated = window_elevated(self.window_info.hwnd)
        self.requires_admin = self.game_elevated is True and self.self_elevated is not True
        width, height = self.window_info.width, self.window_info.height
        self.game_aspect = width / height if height else 0
        self.aspect_ok = 1.70 <= self.game_aspect <= 1.86
        self.aspect_nonstandard = not self.aspect_ok
        fit_mode = str(self.settings.get("fit_mode", "auto"))
        if not hasattr(self, "scan_conn_var"):
            return
        warnings = []
        if self.requires_admin:
            warnings.append("遊戲以管理員身分執行，助手目前不是。請按下方按鈕重新以管理員啟動，否則滑鼠點擊會被 Windows 攔下。")
        if "jp" in (self.window_info.exe or "").lower() and str(self.settings.get("ocr_language")) != "ja-JP":
            warnings.append("偵測到日文版遊戲，請把「遊戲語言」切換為日本語後再掃描。")
        if self.aspect_nonstandard:
            mode_text = "自動黑邊裁切" if fit_mode in {"auto", "letterbox"} else "拉伸對應"
            warnings.append(
                f"遊戲視窗比例是 {self.game_aspect:.2f}，非 16:9。已啟用{mode_text}；請先按「更新預覽」確認 8×3 框線有貼齊，再掃描。"
            )
        if self.requires_admin:
            label = "需要管理員"
            self.scan_conn_var.set("已找到遊戲，但需要管理員權限")
            dot = theme.RED
        elif self.aspect_nonstandard:
            label = "非 16:9·適配"
            self.scan_conn_var.set("非 16:9（使用畫面適配）")
            dot = theme.GOLD
        else:
            label = ""
            self.scan_conn_var.set("已找到遊戲視窗（16:9）")
            dot = theme.TEAL
        if warnings:
            self.window_hint_var.set("⚠ " + "\n".join(warnings))
        elif self.aspect_nonstandard:
            self.window_hint_var.set("非 16:9：已啟用畫面適配，請用預覽確認框線。")
        else:
            self.window_hint_var.set("已找到遊戲視窗（16:9）。掃描時請勿移動滑鼠；F8 可停止。")
        self.scan_dot.delete("all")
        self.scan_dot.create_oval(0, 0, s(8), s(8), fill=dot, outline="")
        if self.requires_admin:
            self.admin_button.grid()
        else:
            self.admin_button.grid_remove()
        if hasattr(self, "settings_window_var"):
            label_part = f"  ·  {label}" if label else ""
            self.settings_window_var.set(
                f"{self.window_info.title}  ·  {width}×{height}  ·  {self.window_info.exe}{label_part}"
            )

    def restart_as_admin(self) -> None:
        if self.scanning:
            return
        try:
            params = f'"{APP_DIR / "app.py"}"'
            result = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", sys.executable, params, str(APP_DIR), 1
            )
            if result > 32:
                self.destroy()
            else:
                self.toast("已取消管理員啟動")
        except Exception as exc:  # noqa: BLE001
            self.toast(f"無法以管理員啟動：{exc}")

    def _refresh_sidebar_status(self) -> None:
        if self.scanning:
            self.side_conn_var.set("掃描中")
            self.side_detail_var.set("請勿移動滑鼠，F8 可停止")
            self.side_dot.delete("all")
            self.side_dot.create_oval(0, 0, s(8), s(8), fill=theme.GOLD, outline="")
            return
        if getattr(self, "requires_admin", False):
            self.side_conn_var.set("需要管理員")
            self.side_detail_var.set("請以管理員重新啟動助手")
            self.side_dot.delete("all")
            self.side_dot.create_oval(0, 0, s(8), s(8), fill=theme.RED, outline="")
            return
        if getattr(self, "aspect_nonstandard", False):
            self.side_conn_var.set("非 16:9·適配")
            self.side_detail_var.set("請用預覽確認框線")
            self.side_dot.delete("all")
            self.side_dot.create_oval(0, 0, s(8), s(8), fill=theme.GOLD, outline="")
            return
        info = self.window_info
        if info and self._window_exists(info.hwnd):
            self.side_conn_var.set("已連線")
            self.side_detail_var.set(_safe_trim(info.title or info.exe, 28))
            color = theme.TEAL_MID
        else:
            self.side_conn_var.set("未偵測")
            self.side_detail_var.set("開啟遊戲後按重新偵測")
            color = theme.MUTED_LIGHT
        self.side_dot.delete("all")
        self.side_dot.create_oval(0, 0, s(8), s(8), fill=color, outline="")

    def _window_exists(self, hwnd: int) -> bool:
        try:
            return bool(ctypes.windll.user32.IsWindow(int(hwnd)))
        except Exception:
            return False

    # ------------------------------------------------------------------
    # scan page
    # ------------------------------------------------------------------
    def _build_scan_page(self) -> None:
        page = self.pages["scan"]
        outer = tk.Frame(page, bg=theme.BG)
        outer.pack(fill="both", expand=True, padx=s(26), pady=(s(18), s(8)))
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(1, weight=1)

        header = tk.Frame(outer, bg=theme.BG)
        header.grid(row=0, column=0, sticky="ew", pady=(0, s(14)))
        header.grid_columnconfigure(0, weight=1)
        title_wrap = tk.Frame(header, bg=theme.BG)
        title_wrap.grid(row=0, column=0, sticky="w")
        tk.Label(title_wrap, text="掃描中心", bg=theme.BG, fg=theme.INK, font=f(23, "bold")).pack(anchor="w")
        tk.Label(
            title_wrap, text="助手只讀編號與右下星結次數；名稱、圖片與捕捉地圖由 wiki 圖庫對應。",
            bg=theme.BG, fg=theme.MUTED, font=f(9.5),
        ).pack(anchor="w", pady=(s(2), 0))
        header_actions = tk.Frame(header, bg=theme.BG)
        header_actions.grid(row=0, column=1, sticky="e")
        PillButton(header_actions, "回總覽", lambda: self.show_page("overview"), variant="secondary", height=36, font_size=9.5, parent_bg=theme.BG).pack(side="left")

        content = tk.Frame(outer, bg=theme.BG)
        content.grid(row=1, column=0, sticky="nsew")
        content.grid_columnconfigure(0, weight=3)
        content.grid_columnconfigure(1, weight=2, minsize=s(330))
        content.grid_rowconfigure(0, weight=1)

        left = tk.Frame(content, bg=theme.BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, s(14)))
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(1, weight=1)

        preview_card = RoundedCard(left, fill=theme.CARD, border=theme.LINE, radius=18, shadow=True, height=s(402))
        preview_card.grid(row=0, column=0, sticky="ew", pady=(0, s(12)))
        pb = preview_card.body
        pb.grid_columnconfigure(0, weight=1)
        pb.grid_rowconfigure(1, weight=1)
        preview_head = tk.Frame(pb, bg=theme.CARD)
        preview_head.grid(row=0, column=0, sticky="ew", padx=s(16), pady=(s(12), s(6)))
        preview_head.grid_columnconfigure(1, weight=1)
        tk.Label(preview_head, text="畫面預覽", bg=theme.CARD, fg=theme.INK, font=f(12, "bold")).grid(row=0, column=0, sticky="w")
        self.preview_state_var = tk.StringVar(value="等待畫面")
        self.preview_state_label = tk.Label(
            preview_head, textvariable=self.preview_state_var, bg=theme.BG_SOFT,
            fg=theme.MUTED, font=f(8, "bold"), padx=s(8), pady=s(2),
        )
        self.preview_state_label.grid(row=0, column=1, sticky="w", padx=(s(8), 0))
        PillButton(
            preview_head, "更新預覽", lambda: self.refresh_preview(activate=True),
            variant="ghost", height=30, font_size=8.5, parent_bg=theme.CARD, padx=10,
        ).grid(row=0, column=2, sticky="e")

        self.preview_label = tk.Label(
            pb, text="尚未擷取畫面\n\n按「更新預覽」讀取目前遊戲視窗。",
            bg=theme.CARD_SOFT, fg=theme.MUTED_LIGHT, font=f(9.5),
            justify="center", bd=0, highlightthickness=0,
        )
        self.preview_label.grid(row=1, column=0, sticky="nsew", padx=s(16))
        self.preview_label.bind("<Configure>", self._on_preview_resize)
        legend = tk.Frame(pb, bg=theme.CARD)
        legend.grid(row=2, column=0, sticky="ew", padx=s(16), pady=(s(6), s(10)))
        for color, text in ((theme.TEAL, "可掃描"), (theme.MUTED_LIGHT, "未解鎖／跳過"), (theme.GOLD, "點擊位置")):
            dot = tk.Canvas(legend, width=s(9), height=s(9), bg=theme.CARD, highlightthickness=0)
            dot.pack(side="left", padx=(0, s(4)))
            dot.create_oval(0, 0, s(8), s(8), fill=color, outline="")
            tk.Label(legend, text=text, bg=theme.CARD, fg=theme.MUTED, font=f(8)).pack(side="left", padx=(0, s(14)))
        self.debug_link = tk.Label(legend, text="儲存除錯截圖", bg=theme.CARD, fg=theme.MUTED_LIGHT, font=f(8), cursor="hand2")
        self.debug_link.pack(side="right")
        self.debug_link.bind("<ButtonRelease-1>", lambda e: self.save_debug_screenshot())

        log_card = RoundedCard(left, fill=theme.CARD, border=theme.LINE, radius=18, shadow=True)
        log_card.grid(row=1, column=0, sticky="nsew")
        lb = log_card.body
        lb.grid_rowconfigure(1, weight=1)
        lb.grid_columnconfigure(0, weight=1)
        log_head = tk.Frame(lb, bg=theme.CARD)
        log_head.grid(row=0, column=0, sticky="ew", padx=s(16), pady=(s(10), s(2)))
        log_head.grid_columnconfigure(0, weight=1)
        tk.Label(log_head, text="掃描紀錄", bg=theme.CARD, fg=theme.INK, font=f(11, "bold")).grid(row=0, column=0, sticky="w")
        clear = tk.Label(log_head, text="清除", bg=theme.CARD, fg=theme.MUTED_LIGHT, font=f(8), cursor="hand2")
        clear.grid(row=0, column=1, sticky="e")
        clear.bind("<ButtonRelease-1>", lambda e: self.clear_log())
        log_wrap = tk.Frame(lb, bg=theme.CARD)
        log_wrap.grid(row=1, column=0, sticky="nsew", padx=s(12), pady=(0, s(10)))
        log_wrap.grid_rowconfigure(0, weight=1)
        log_wrap.grid_columnconfigure(0, weight=1)
        self.log_text = tk.Text(
            log_wrap, bg=theme.CARD, fg=theme.INK_SOFT, relief="flat", bd=0,
            highlightthickness=0, font=f(8.5), wrap="word", height=8, spacing1=s(1),
        )
        self.log_text.grid(row=0, column=0, sticky="nsew")
        log_scroll = ttk.Scrollbar(log_wrap, orient="vertical", command=self.log_text.yview, style="Codex.Vertical.TScrollbar")
        log_scroll.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=log_scroll.set, state="disabled")
        self.log_text.tag_configure("info", foreground=theme.INK_SOFT)
        self.log_text.tag_configure("warn", foreground=theme.GOLD_DARK)
        self.log_text.tag_configure("error", foreground=theme.RED)
        self.log_text.tag_configure("ok", foreground=theme.GREEN)
        self.log_text.tag_configure("muted", foreground=theme.MUTED_LIGHT)

        right = tk.Frame(content, bg=theme.BG)
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(2, weight=1)

        connect_card = RoundedCard(right, fill=theme.CARD, border=theme.LINE, radius=18, shadow=True, height=s(205))
        connect_card.grid(row=0, column=0, sticky="ew", pady=(0, s(12)))
        cb = connect_card.body
        cb.grid_columnconfigure(0, weight=1)
        top = tk.Frame(cb, bg=theme.CARD)
        top.grid(row=0, column=0, sticky="ew", padx=s(16), pady=(s(12), s(2)))
        top.grid_columnconfigure(0, weight=1)
        tk.Label(top, text="遊戲視窗", bg=theme.CARD, fg=theme.INK, font=f(12, "bold")).grid(row=0, column=0, sticky="w")
        recheck = tk.Label(top, text="重新偵測", bg=theme.CARD, fg=theme.TEAL, font=f(8, "bold"), cursor="hand2")
        recheck.grid(row=0, column=1, sticky="e")
        recheck.bind("<ButtonRelease-1>", lambda e: self.refresh_windows(select_default=True, announce=True))
        self.scan_conn_var = tk.StringVar(value="未偵測到遊戲視窗")
        status_row = tk.Frame(cb, bg=theme.CARD)
        status_row.grid(row=1, column=0, sticky="w", padx=s(16), pady=(0, s(4)))
        self.scan_dot = tk.Canvas(status_row, width=s(9), height=s(9), bg=theme.CARD, highlightthickness=0)
        self.scan_dot.pack(side="left", padx=(0, s(5)))
        self.scan_dot.create_oval(0, 0, s(8), s(8), fill=theme.MUTED_LIGHT, outline="")
        tk.Label(status_row, textvariable=self.scan_conn_var, bg=theme.CARD, fg=theme.MUTED, font=f(8.5)).pack(side="left")
        self.window_combo = ttk.Combobox(cb, textvariable=self.window_var, state="readonly", width=28, font=f(8.5))
        self.window_combo.grid(row=2, column=0, sticky="ew", padx=s(16), pady=(s(2), s(2)))
        self.window_combo.bind("<<ComboboxSelected>>", self._on_window_selected)
        self.window_hint_var = tk.StringVar(value="支援無邊框視窗；獨佔全螢幕可能無法截圖。")
        tk.Label(cb, textvariable=self.window_hint_var, bg=theme.CARD, fg=theme.MUTED_LIGHT, font=f(7.8), wraplength=s(300), justify="left").grid(
            row=3, column=0, sticky="w", padx=s(16), pady=(s(2), s(8))
        )
        self.admin_button = PillButton(
            cb, "以管理員重新啟動", self.restart_as_admin, variant="gold",
            height=30, font_size=8.5, parent_bg=theme.CARD,
        )
        self.admin_button.grid(row=4, column=0, sticky="ew", padx=s(16), pady=(0, s(10)))
        self.admin_button.grid_remove()

        action_card = RoundedCard(right, fill=theme.CARD, border=theme.LINE, radius=18, shadow=True, height=s(370))
        action_card.grid(row=1, column=0, sticky="ew", pady=(0, s(12)))
        ab = action_card.body
        ab.grid_columnconfigure(1, weight=1)
        tk.Label(ab, text="開始掃描", bg=theme.CARD, fg=theme.INK, font=f(12, "bold")).grid(row=0, column=0, columnspan=2, sticky="w", padx=s(16), pady=(s(12), s(2)))
        tk.Label(
            ab, text="① 打開星臨圖誌 → 圖鑑選擇第一頁\n② 確認預覽框住 8×3 卡片\n③ 先選遊戲語言（日文需 Windows 日文 OCR）",
            bg=theme.CARD, fg=theme.MUTED, font=f(8.2), justify="left",
        ).grid(row=1, column=0, columnspan=2, sticky="w", padx=s(16), pady=(0, s(4)))
        lang_row = tk.Frame(ab, bg=theme.CARD)
        lang_row.grid(row=2, column=0, columnspan=2, sticky="ew", padx=s(16), pady=(s(2), s(4)))
        lang_row.grid_columnconfigure(1, weight=1)
        tk.Label(lang_row, text="遊戲語言", bg=theme.CARD, fg=theme.INK_SOFT, font=f(8.5)).grid(row=0, column=0, sticky="w")
        self._language_choices = {
            "繁體中文": "zh-Hant-HK",
            "簡體中文": "zh-Hans-CN",
            "日本語": "ja-JP",
            "English": "en-US",
        }
        current_language = str(self.settings.get("ocr_language", "zh-Hant-HK"))
        current_label = next(
            (label for label, code in self._language_choices.items() if code == current_language),
            "繁體中文",
        )
        self.language_var = tk.StringVar(value=current_label)
        self.language_combo = ttk.Combobox(
            lang_row, textvariable=self.language_var, values=list(self._language_choices),
            state="readonly", width=12, font=f(8.5),
        )
        self.language_combo.grid(row=0, column=1, sticky="w", padx=(s(8), 0))
        self.language_combo.bind("<<ComboboxSelected>>", self._on_language_changed)
        tk.Label(ab, text="目前頁碼", bg=theme.CARD, fg=theme.INK_SOFT, font=f(8.5)).grid(row=3, column=0, sticky="w", padx=(s(16), s(6)), pady=(0, s(4)))
        self.page_spin = ttk.Spinbox(
            ab, from_=1, to=99, textvariable=self.page_var, width=4,
            style="Codex.TSpinbox", font=f(9),
        )
        self.page_spin.grid(row=3, column=1, sticky="w")
        toggle_wrap = tk.Frame(ab, bg=theme.CARD)
        toggle_wrap.grid(row=4, column=0, columnspan=2, sticky="ew", padx=s(16))
        self.skip_locked_var = tk.BooleanVar(value=bool(self.settings.get("skip_locked", True)))
        self.skip_completed_var = tk.BooleanVar(value=bool(self.settings.get("skip_completed", True)))
        self.auto_next_var = tk.BooleanVar(value=bool(self.settings.get("auto_next_page", True)))
        self._toggle_row(toggle_wrap, "跳過未解鎖", self.skip_locked_var, self._save_scan_settings)
        self._toggle_row(toggle_wrap, "跳過已領完", self.skip_completed_var, self._save_scan_settings)
        self._toggle_row(toggle_wrap, "自動翻頁", self.auto_next_var, self._save_scan_settings)
        self.scan_single_button = PillButton(
            ab, "掃描目前星寵（單隻）", lambda: self.start_scan("single"), variant="secondary",
            height=32, font_size=8.5, parent_bg=theme.CARD,
        )
        self.scan_single_button.grid(row=5, column=0, columnspan=2, sticky="ew", padx=s(16), pady=(s(2), s(2)))
        buttons = tk.Frame(ab, bg=theme.CARD)
        buttons.grid(row=6, column=0, columnspan=2, sticky="ew", padx=s(16), pady=(s(2), s(12)))
        buttons.grid_columnconfigure(0, weight=1)
        buttons.grid_columnconfigure(1, weight=1)
        self.scan_page_button = PillButton(buttons, "掃描本頁", lambda: self.start_scan("page"), variant="secondary", height=36, font_size=9, parent_bg=theme.CARD)
        self.scan_page_button.grid(row=0, column=0, sticky="ew", padx=(0, s(4)))
        self.scan_all_button = PillButton(buttons, "自動掃描全部", lambda: self.start_scan("all"), variant="primary", height=36, font_size=9, parent_bg=theme.CARD)
        self.scan_all_button.grid(row=0, column=1, sticky="ew", padx=(s(4), 0))

        progress_card = RoundedCard(right, fill=theme.CARD, border=theme.LINE, radius=18, shadow=True)
        progress_card.grid(row=2, column=0, sticky="nsew")
        prb = progress_card.body
        prb.grid_columnconfigure(0, weight=1)
        tk.Label(prb, text="掃描進度", bg=theme.CARD, fg=theme.INK, font=f(12, "bold")).grid(row=0, column=0, sticky="w", padx=s(16), pady=(s(12), s(2)))
        self.progress_status_var = tk.StringVar(value="待命")
        self.progress_status_label = tk.Label(
            prb, textvariable=self.progress_status_var, bg=theme.CARD, fg=theme.MUTED,
            font=f(8.5), anchor="w", wraplength=s(290), justify="left",
        )
        self.progress_status_label.grid(row=1, column=0, sticky="ew", padx=s(16))
        self.progress_bar = ProgressBar(prb, parent_bg=theme.CARD, height=8)
        self.progress_bar.grid(row=2, column=0, sticky="ew", padx=s(16), pady=(s(10), s(4)))
        self.progress_detail_var = tk.StringVar(value="尚未開始")
        tk.Label(prb, textvariable=self.progress_detail_var, bg=theme.CARD, fg=theme.MUTED_LIGHT, font=f(8)).grid(row=3, column=0, sticky="w", padx=s(16))
        self.stop_button = PillButton(prb, "停止掃描（F8）", self.request_stop, variant="danger", height=34, font_size=8.8, parent_bg=theme.CARD)
        self.stop_button.grid(row=4, column=0, sticky="ew", padx=s(16), pady=(s(8), s(14)))
        self.stop_button.set_enabled(False)

    def _toggle_row(self, parent: tk.Frame, text: str, var: tk.BooleanVar, command) -> None:
        row = tk.Frame(parent, bg=theme.CARD)
        row.pack(fill="x", pady=(s(2), 0))
        tk.Label(row, text=text, bg=theme.CARD, fg=theme.INK_SOFT, font=f(8.5)).pack(side="left")
        Switch(row, var, command, parent_bg=theme.CARD).pack(side="right")

    def _on_preview_resize(self, _event: tk.Event) -> None:
        if self._preview_render_job:
            self.after_cancel(self._preview_render_job)
        self._preview_render_job = self.after(120, self._render_preview)

    def _render_preview(self) -> None:
        if not self.preview_pil:
            return
        width = max(s(200), self.preview_label.winfo_width() - s(4))
        height = max(s(110), self.preview_label.winfo_height() - s(4))
        image = ImageOps.contain(self.preview_pil, (width, height), method=Image.LANCZOS)
        self.preview_photo = ImageTk.PhotoImage(image)
        self.preview_label.configure(image=self.preview_photo, text="")

    def _maybe_refresh_preview(self) -> None:
        if self.preview_pil is None and not self.scanning:
            # Bring the game forward briefly so the preview never contains the assistant itself.
            self.refresh_preview(activate=True, quiet=True)

    def refresh_preview(self, *, activate: bool = False, quiet: bool = False) -> None:
        source = self.resolve_source(silent=True)
        if source is None:
            self._set_preview_state("未連線", theme.RED_SOFT, theme.RED)
            self.preview_label.configure(
                image="", text="尚未連線\n\n請先開啟遊戲，或按「重新偵測」選擇遊戲視窗。",
                fg=theme.MUTED,
            )
            if not quiet:
                self.toast("尚未偵測到遊戲視窗")
            return
        try:
            if activate:
                source.activate()
                time.sleep(0.22)
            image = source.capture()
        except AutomationError as exc:
            self._set_preview_state("讀取失敗", theme.RED_SOFT, theme.RED)
            self.preview_label.configure(image="", text=str(exc), fg=theme.RED)
            if not quiet:
                self.toast(str(exc))
            return
        info = classify_screen(image)
        overlay = make_overlay(image, info)
        self.preview_pil = overlay
        if info.state == "grid":
            self._set_preview_state("圖鑑選擇", theme.TEAL_SOFT, theme.TEAL_DARK)
        elif info.state == "detail":
            self._set_preview_state("星寵詳情", theme.GOLD_SOFT, theme.GOLD_DARK)
        else:
            self._set_preview_state("未知畫面", theme.BG_SOFT, theme.MUTED)
        self._render_preview()
        if activate:
            self.after(180, self._bring_app_forward)
        if not quiet:
            self.toast("已更新畫面預覽")

    def _set_preview_state(self, text: str, bg: str, fg: str) -> None:
        self.preview_state_var.set(text)
        self.preview_state_label.configure(bg=bg, fg=fg)

    def append_log(self, message: str, level: str = "info") -> None:
        if not hasattr(self, "log_text"):
            return
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"{_now_clock()}  {message}\n", level)
        self.log_text.see("end")
        # keep the log bounded
        line_count = int(self.log_text.index("end-1c").split(".")[0])
        if line_count > 220:
            self.log_text.delete("1.0", f"{line_count - 200}.0")
        self.log_text.configure(state="disabled")

    def clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def save_debug_screenshot(self) -> None:
        source = self.resolve_source(silent=True)
        if source is None:
            self.toast("尚未偵測到遊戲視窗")
            return
        try:
            source.activate()
            time.sleep(0.2)
            image = source.capture()
        except AutomationError as exc:
            self.toast(str(exc))
            return
        self.after(150, self._bring_app_forward)
        DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        path = DEBUG_DIR / f"capture_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        image.save(path)
        self.append_log(f"已儲存除錯截圖：{path.name}", "ok")
        self.toast("除錯截圖已儲存")
        try:
            os.startfile(DEBUG_DIR)
        except OSError:
            pass

    # ------------------------------------------------------------------
    # guide page
    # ------------------------------------------------------------------
    def _build_guide_page(self) -> None:
        page = self.pages["guide"]
        outer = tk.Frame(page, bg=theme.BG)
        outer.pack(fill="both", expand=True, padx=s(26), pady=(s(18), s(8)))
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(1, weight=1)

        header = tk.Frame(outer, bg=theme.BG)
        header.grid(row=0, column=0, sticky="ew", pady=(0, s(10)))
        header.grid_columnconfigure(0, weight=1)
        tk.Label(header, text="使用說明", bg=theme.BG, fg=theme.INK, font=f(23, "bold")).grid(row=0, column=0, sticky="w")
        tk.Label(
            header, text="第一次使用只要記住：遊戲開在圖鑑選擇第一頁，其餘交給助手。",
            bg=theme.BG, fg=theme.MUTED, font=f(9.5),
        ).grid(row=1, column=0, sticky="w", pady=(s(2), 0))
        PillButton(header, "前往掃描", self.show_scan_page, variant="primary", height=36, font_size=9.5, parent_bg=theme.BG).grid(row=0, column=1, rowspan=2, sticky="e")

        scroll = ScrollFrame(outer, bg=theme.BG)
        scroll.grid(row=1, column=0, sticky="nsew")
        inner = scroll.inner
        inner.grid_columnconfigure(0, weight=1)

        intro = RoundedCard(inner, fill=theme.SIDEBAR, border=theme.SIDEBAR, radius=18, shadow=True)
        intro.grid(row=0, column=0, sticky="ew", pady=(0, s(12)))
        ib = intro.body
        tk.Label(ib, text="藍原科技怎麼運作？", bg=theme.SIDEBAR, fg="#FFFFFF", font=f(16, "bold")).pack(anchor="w", padx=s(20), pady=(s(16), s(4)))
        tk.Label(
            ib, text="助手只做兩件事：把遊戲畫面截圖下來辨識、像你一樣點滑鼠翻圖鑑。\n不讀取遊戲記憶體、不修改存檔，也不會送出任何資料。",
            bg=theme.SIDEBAR, fg=theme.SIDEBAR_TEXT, font=f(9.2), justify="left",
        ).pack(anchor="w", padx=s(20), pady=(0, s(16)))

        visual = RoundedCard(inner, fill=theme.CARD, border=theme.LINE, radius=18, shadow=True)
        visual.grid(row=1, column=0, sticky="ew", pady=(0, s(12)))
        vb = visual.body
        vb.grid_columnconfigure(0, weight=1)
        vb.grid_columnconfigure(1, weight=1)
        tk.Label(vb, text="兩張圖看懂", bg=theme.CARD, fg=theme.INK, font=f(12, "bold")).grid(row=0, column=0, columnspan=2, sticky="w", padx=s(16), pady=(s(12), s(6)))
        for i, (asset, title, sub) in enumerate(
            (
                ("guide_grid.png", "① 圖鑑選擇第一頁", "8×3 格；右側箭頭是下一頁。"),
                ("guide_detail.png", "② 星寵詳情", "左上讀編號，右下讀剩餘星結次數。"),
            )
        ):
            image = self._load_asset(asset, s(340), s(191))
            wrap = tk.Frame(vb, bg=theme.CARD)
            wrap.grid(row=1, column=i, sticky="nsew", padx=(s(16) if i == 0 else s(6), s(16) if i == 1 else s(6)), pady=(0, s(10)))
            if image:
                label = tk.Label(wrap, image=image, bg=theme.CARD, bd=0)
                label.image = image
                label.pack(fill="x")
            tk.Label(wrap, text=title, bg=theme.CARD, fg=theme.INK, font=f(9.5, "bold")).pack(anchor="w", pady=(s(4), 0))
            tk.Label(wrap, text=sub, bg=theme.CARD, fg=theme.MUTED, font=f(8.2), wraplength=s(320), justify="left").pack(anchor="w")

        steps = RoundedCard(inner, fill=theme.CARD, border=theme.LINE, radius=18, shadow=True)
        steps.grid(row=2, column=0, sticky="ew", pady=(0, s(12)))
        sb = steps.body
        tk.Label(sb, text="操作步驟", bg=theme.CARD, fg=theme.INK, font=f(12, "bold")).pack(anchor="w", padx=s(16), pady=(s(12), s(6)))
        step_texts = [
            ("1", "開啟遊戲", "進入「星臨圖誌」，切到「圖鑑選擇」第一頁。"),
            ("2", "連線遊戲視窗", "到掃描中心按「重新偵測」；預覽能看到 8×3 卡片就代表正確。"),
            ("3", "開始掃描", "按「自動掃描全部」。助手逐格讀取編號與右下星結次數，名稱／圖片／地圖用編號對應 wiki。"),
            ("4", "查看結果", "完成後回到總覽。橘色「還需 N 次」就是尚未完成的星寵；綠色代表已全部領取。"),
            ("5", "中途要停", "按 F8，或按掃描中心的「停止掃描」。助手會停在目前位置。"),
        ]
        for num, title, body in step_texts:
            row = tk.Frame(sb, bg=theme.CARD)
            row.pack(fill="x", padx=s(16), pady=(0, s(8)))
            circle = tk.Canvas(row, width=s(30), height=s(30), bg=theme.CARD, highlightthickness=0)
            circle.pack(side="left", padx=(0, s(10)), anchor="n")
            circle.create_oval(s(1), s(1), s(29), s(29), fill=theme.TEAL_SOFT, outline="")
            circle.create_text(s(15), s(14), text=num, fill=theme.TEAL_DARK, font=f(10, "bold"))
            text_wrap = tk.Frame(row, bg=theme.CARD)
            text_wrap.pack(side="left", fill="x", expand=True)
            tk.Label(text_wrap, text=title, bg=theme.CARD, fg=theme.INK, font=f(9.5, "bold")).pack(anchor="w")
            tk.Label(text_wrap, text=body, bg=theme.CARD, fg=theme.MUTED, font=f(8.5), wraplength=s(760), justify="left").pack(anchor="w")
        tk.Frame(sb, bg=theme.CARD, height=s(8)).pack()

        tune = RoundedCard(inner, fill=theme.GOLD_SOFT, border=theme.GOLD_SOFT, radius=18, shadow=True)
        tune.grid(row=3, column=0, sticky="ew", pady=(0, s(12)))
        tb = tune.body
        tk.Label(tb, text="讓掃描更順的小提醒", bg=theme.GOLD_SOFT, fg=theme.GOLD_DARK, font=f(11, "bold")).pack(anchor="w", padx=s(16), pady=(s(12), s(4)))
        tk.Label(
            tb,
            text="• 使用「無邊框視窗」或「視窗化」，獨佔全螢幕可能截到黑畫面。\n"
                 "• 掃描時不要移動滑鼠、不要切換視窗；助手會把遊戲切到前景。\n"
                 "• 圖鑑頁面請從第一頁開始，程式會依「目前頁碼」記錄。\n"
                 "• 若遊戲以管理員身分執行，助手也需要以管理員身分執行才能點擊。",
            bg=theme.GOLD_SOFT, fg=theme.INK_SOFT, font=f(8.8), justify="left",
        ).pack(anchor="w", padx=s(16), pady=(0, s(14)))

        trouble = RoundedCard(inner, fill=theme.CARD, border=theme.LINE, radius=18, shadow=True)
        trouble.grid(row=4, column=0, sticky="ew", pady=(0, s(16)))
        trb = trouble.body
        tk.Label(trb, text="遇到問題？", bg=theme.CARD, fg=theme.INK, font=f(12, "bold")).pack(anchor="w", padx=s(16), pady=(s(12), s(4)))
        tk.Label(
            trb,
            text="黑畫面 → 改成無邊框視窗；點錯位置 → 按「更新預覽」確認框線有沒有對準卡片；\n"
                 "找不到視窗 → 先開遊戲，再回掃描中心按「重新偵測」。",
            bg=theme.CARD, fg=theme.MUTED, font=f(8.8), justify="left",
        ).pack(anchor="w", padx=s(16), pady=(0, s(14)))

    def _load_asset(self, name: str, max_w: int, max_h: int) -> ImageTk.PhotoImage | None:
        path = APP_DIR / "assets" / name
        try:
            image = Image.open(path).convert("RGB")
        except (OSError, ValueError):
            return None
        image = ImageOps.contain(image, (max_w, max_h), method=Image.LANCZOS)
        photo = ImageTk.PhotoImage(image)
        self._asset_cache = getattr(self, "_asset_cache", {})
        self._asset_cache[name] = photo
        return photo

    # ------------------------------------------------------------------
    # settings page
    # ------------------------------------------------------------------
    def _build_settings_page(self) -> None:
        page = self.pages["settings"]
        outer = tk.Frame(page, bg=theme.BG)
        outer.pack(fill="both", expand=True, padx=s(26), pady=(s(18), s(8)))
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(1, weight=1)
        header = tk.Frame(outer, bg=theme.BG)
        header.grid(row=0, column=0, sticky="ew", pady=(0, s(10)))
        header.grid_columnconfigure(0, weight=1)
        tk.Label(header, text="設定", bg=theme.BG, fg=theme.INK, font=f(23, "bold")).grid(row=0, column=0, sticky="w")
        tk.Label(header, text="掃描行為、視窗與資料位置。", bg=theme.BG, fg=theme.MUTED, font=f(9.5)).grid(row=1, column=0, sticky="w", pady=(s(2), 0))

        scroll = ScrollFrame(outer, bg=theme.BG)
        scroll.grid(row=1, column=0, sticky="nsew")
        inner = scroll.inner
        inner.grid_columnconfigure(0, weight=1)

        behavior = RoundedCard(inner, fill=theme.CARD, border=theme.LINE, radius=18, shadow=True)
        behavior.grid(row=0, column=0, sticky="ew", pady=(0, s(12)))
        bb = behavior.body
        tk.Label(bb, text="掃描行為", bg=theme.CARD, fg=theme.INK, font=f(12, "bold")).pack(anchor="w", padx=s(16), pady=(s(12), s(6)))
        self.settings_skip_var = tk.BooleanVar(value=bool(self.settings.get("skip_locked", True)))
        self.settings_auto_var = tk.BooleanVar(value=bool(self.settings.get("auto_next_page", True)))
        self.settings_fast_var = tk.BooleanVar(value=bool(self.settings.get("fast_mode", True)))
        self.settings_turbo_var = tk.BooleanVar(value=bool(self.settings.get("turbo_mode", False)))
        self._settings_row(bb, "跳過未解鎖星寵", "剪影卡片不會點開，節省時間。", self.settings_skip_var)
        self._settings_row(bb, "自動翻下一頁", "掃完一頁後自動按右側箭頭；最後一頁會自動停止。", self.settings_auto_var)
        self._settings_row(bb, "快速掃描", "縮短每隻星寵的等待時間；若常卡住或點錯，關掉它。", self.settings_fast_var)
        self._settings_row(bb, "極速模式（實驗）", "固定短等待，不再每步等待狀態；若漏點請關閉。", self.settings_turbo_var)
        page_row = tk.Frame(bb, bg=theme.CARD)
        page_row.pack(fill="x", padx=s(16), pady=(s(6), s(4)))
        left = tk.Frame(page_row, bg=theme.CARD)
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text="最多掃描頁數", bg=theme.CARD, fg=theme.INK_SOFT, font=f(9.2, "bold")).pack(anchor="w")
        tk.Label(left, text="避免圖鑑改版時無限翻頁。", bg=theme.CARD, fg=theme.MUTED, font=f(7.8)).pack(anchor="w")
        self.max_pages_var = tk.IntVar(value=int(self.settings.get("max_pages", 20)))
        spin = ttk.Spinbox(page_row, from_=1, to=50, textvariable=self.max_pages_var, width=4, style="Codex.TSpinbox", font=f(9), command=self._save_settings_values)
        spin.pack(side="right")
        timeout_row = tk.Frame(bb, bg=theme.CARD)
        timeout_row.pack(fill="x", padx=s(16), pady=(s(4), s(14)))
        left2 = tk.Frame(timeout_row, bg=theme.CARD)
        left2.pack(side="left", fill="x", expand=True)
        tk.Label(left2, text="動畫等待速度", bg=theme.CARD, fg=theme.INK_SOFT, font=f(9.2, "bold")).pack(anchor="w")
        tk.Label(left2, text="電腦較慢時選「寬鬆」，避免點擊過早。", bg=theme.CARD, fg=theme.MUTED, font=f(7.8)).pack(anchor="w")
        current_timeout = float(self.settings.get("state_timeout", 3.2))
        self.timeout_var = tk.StringVar(value="標準 (3.2 秒)" if current_timeout >= 3.0 else ("寬鬆 (4.5 秒)" if current_timeout > 3.6 else "快速 (2.2 秒)"))
        timeout_combo = ttk.Combobox(timeout_row, textvariable=self.timeout_var, values=["寬鬆 (4.5 秒)", "標準 (3.2 秒)", "快速 (2.2 秒)"], state="readonly", width=12, font=f(8.5))
        timeout_combo.pack(side="right")
        timeout_combo.bind("<<ComboboxSelected>>", lambda e: self._save_settings_values())

        fit_row = tk.Frame(bb, bg=theme.CARD)
        fit_row.pack(fill="x", padx=s(16), pady=(s(4), s(14)))
        fit_left = tk.Frame(fit_row, bg=theme.CARD)
        fit_left.pack(side="left", fill="x", expand=True)
        tk.Label(fit_left, text="非 16:9 畫面適配", bg=theme.CARD, fg=theme.INK_SOFT, font=f(9.2, "bold")).pack(anchor="w")
        tk.Label(fit_left, text="自動會裁掉黑邊；拉伸模式適合原生填滿視窗的 UI。", bg=theme.CARD, fg=theme.MUTED, font=f(7.8), wraplength=s(660), justify="left").pack(anchor="w")
        mode_labels = {"auto": "自動（偵測黑邊）", "letterbox": "16:9 黑邊裁切", "stretch": "拉伸（全視窗）"}
        current_fit = str(self.settings.get("fit_mode", "auto"))
        self.fit_mode_var = tk.StringVar(value=mode_labels.get(current_fit, mode_labels["auto"]))
        self.fit_mode_combo = ttk.Combobox(
            fit_row, textvariable=self.fit_mode_var,
            values=list(mode_labels.values()), state="readonly", width=17, font=f(8.5),
        )
        self.fit_mode_combo.pack(side="right")
        self.fit_mode_combo.bind("<<ComboboxSelected>>", lambda e: self._save_settings_values())

        window_card = RoundedCard(inner, fill=theme.CARD, border=theme.LINE, radius=18, shadow=True)
        window_card.grid(row=1, column=0, sticky="ew", pady=(0, s(12)))
        wb = window_card.body
        tk.Label(wb, text="遊戲視窗", bg=theme.CARD, fg=theme.INK, font=f(12, "bold")).pack(anchor="w", padx=s(16), pady=(s(12), s(4)))
        self.settings_window_var = tk.StringVar(value="尚未偵測")
        tk.Label(wb, textvariable=self.settings_window_var, bg=theme.CARD, fg=theme.MUTED, font=f(8.8), wraplength=s(780), justify="left").pack(anchor="w", padx=s(16))
        row = tk.Frame(wb, bg=theme.CARD)
        row.pack(fill="x", padx=s(16), pady=(s(8), s(14)))
        PillButton(row, "重新偵測", lambda: self.refresh_windows(select_default=True, announce=True), variant="secondary", height=32, font_size=8.8, parent_bg=theme.CARD).pack(side="left")
        tk.Label(row, text=f"程序：{self.settings.get('game_process', 'AzurPromilia.exe')}", bg=theme.CARD, fg=theme.MUTED_LIGHT, font=f(7.8)).pack(side="left", padx=s(10))

        wiki_card = RoundedCard(inner, fill=theme.CARD, border=theme.LINE, radius=18, shadow=True)
        wiki_card.grid(row=2, column=0, sticky="ew", pady=(0, s(12)))
        wb2 = wiki_card.body
        tk.Label(wb2, text="Wiki 圖庫", bg=theme.CARD, fg=theme.INK, font=f(12, "bold")).pack(anchor="w", padx=s(16), pady=(s(12), s(2)))
        version = self.wiki.data_version.replace("国服公测", "國服公測") if self.wiki.data_version else "未載入"
        map_count = sum(1 for pet in self.wiki.pets.values() if pet.locations)
        tk.Label(
            wb2,
            text=f"{len(self.wiki)} 隻星寵 · 資料版本 {version} · {map_count} 隻有捕捉地圖\n"
                 "名稱以 OpenCC 簡轉繁；配對一律使用圖鑑編號，名稱只作顯示。",
            bg=theme.CARD, fg=theme.MUTED, font=f(8.2), justify="left", wraplength=s(780),
        ).pack(anchor="w", padx=s(16), pady=(0, s(4)))
        row = tk.Frame(wb2, bg=theme.CARD)
        row.pack(fill="x", padx=s(16), pady=(s(4), s(14)))
        PillButton(
            row, "開啟 wiki 圖鑑", lambda: self.open_url("https://promilia.wiki/pet"),
            variant="secondary", height=32, font_size=8.8, parent_bg=theme.CARD,
        ).pack(side="left")
        PillButton(
            row, "更新圖資", self.check_data_updates,
            variant="primary", height=32, font_size=8.8, parent_bg=theme.CARD,
        ).pack(side="left", padx=(s(6), 0))
        tk.Label(row, text="圖片、名稱與地圖來源：promilia.wiki", bg=theme.CARD, fg=theme.MUTED_LIGHT, font=f(7.8)).pack(side="left", padx=s(10))
        tk.Label(
            wb2, textvariable=self.data_update_status_var, bg=theme.CARD,
            fg=theme.TEAL_DARK, font=f(8), anchor="w",
        ).pack(fill="x", padx=s(16), pady=(0, s(8)))

        data_card = RoundedCard(inner, fill=theme.CARD, border=theme.LINE, radius=18, shadow=True)
        data_card.grid(row=3, column=0, sticky="ew", pady=(0, s(12)))
        db = data_card.body
        tk.Label(db, text="資料", bg=theme.CARD, fg=theme.INK, font=f(12, "bold")).pack(anchor="w", padx=s(16), pady=(s(12), s(2)))
        tk.Label(db, text=f"紀錄位置：{DATA_DIR}", bg=theme.CARD, fg=theme.MUTED, font=f(8), wraplength=s(780), justify="left").pack(anchor="w", padx=s(16))
        row = tk.Frame(db, bg=theme.CARD)
        row.pack(fill="x", padx=s(16), pady=(s(8), s(14)))
        PillButton(row, "開啟資料夾", self.open_data_folder, variant="secondary", height=32, font_size=8.8, parent_bg=theme.CARD).pack(side="left", padx=(0, s(6)))
        PillButton(row, "匯出 CSV", self.export_csv, variant="secondary", height=32, font_size=8.8, parent_bg=theme.CARD).pack(side="left", padx=(0, s(6)))
        PillButton(row, "抓捕紀錄", self.show_catch_history, variant="secondary", height=32, font_size=8.8, parent_bg=theme.CARD).pack(side="left", padx=(0, s(6)))
        PillButton(row, "清除所有紀錄", self.clear_data, variant="danger", height=32, font_size=8.8, parent_bg=theme.CARD).pack(side="left")

        about = RoundedCard(inner, fill=theme.CARD_SOFT, border=theme.LINE, radius=18, shadow=False)
        about.grid(row=4, column=0, sticky="ew", pady=(0, s(16)))
        ab = about.body
        tk.Label(ab, text="關於", bg=theme.CARD_SOFT, fg=theme.INK, font=f(12, "bold")).pack(anchor="w", padx=s(16), pady=(s(12), s(2)))
        tk.Label(
            ab,
            text=f"藍原科技震撼人心 v{__version__} · Windows 內建 OCR（{self.settings.get('ocr_language', 'zh-Hant-HK')}）\n"
                 "只讀取螢幕並模擬滑鼠點擊，不修改遊戲資料。使用自動操作前請自行評估風險。",
            bg=theme.CARD_SOFT, fg=theme.MUTED, font=f(8.2), justify="left",
        ).pack(anchor="w", padx=s(16), pady=(0, s(8)))
        update_actions = tk.Frame(ab, bg=theme.CARD_SOFT)
        update_actions.pack(anchor="w", padx=s(16), pady=(0, s(14)))
        PillButton(
            update_actions, "檢查更新", self.check_updates, variant="primary",
            height=30, font_size=8.5, parent_bg=theme.CARD_SOFT, padx=12,
        ).pack(side="left", padx=(0, s(6)))
        PillButton(
            update_actions, "開啟 Releases", lambda: self.open_url(updater.RELEASES_PAGE),
            variant="secondary", height=30, font_size=8.5,
            parent_bg=theme.CARD_SOFT, padx=12,
        ).pack(side="left", padx=(0, s(8)))
        tk.Label(
            update_actions, textvariable=self.update_status_var,
            bg=theme.CARD_SOFT, fg=theme.MUTED_LIGHT, font=f(7.8),
        ).pack(side="left")

    def _build_map_page(self) -> None:
        page = self.pages["map"]
        self.map_panel = MapPanel(page, self, lambda: self.scanning)
        self.map_panel.pack(fill="both", expand=True)

    def _settings_row(self, parent: tk.Frame, title: str, subtitle: str, variable: tk.BooleanVar) -> None:
        row = tk.Frame(parent, bg=theme.CARD)
        row.pack(fill="x", padx=s(16), pady=s(4))
        left = tk.Frame(row, bg=theme.CARD)
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text=title, bg=theme.CARD, fg=theme.INK_SOFT, font=f(9.2, "bold")).pack(anchor="w")
        tk.Label(left, text=subtitle, bg=theme.CARD, fg=theme.MUTED, font=f(7.8), wraplength=s(680), justify="left").pack(anchor="w")
        Switch(row, variable, self._save_settings_values, parent_bg=theme.CARD).pack(side="right")

    def _save_settings_values(self) -> None:
        try:
            max_pages = int(self.max_pages_var.get())
        except (tk.TclError, ValueError):
            max_pages = 20
        self.settings["max_pages"] = max(1, min(50, max_pages))
        label = self.timeout_var.get()
        self.settings["state_timeout"] = 4.5 if "寬鬆" in label else (2.2 if "快速" in label else 3.2)
        if hasattr(self, "fit_mode_var"):
            fit_label = self.fit_mode_var.get()
            if "黑邊" in fit_label:
                self.settings["fit_mode"] = "letterbox"
            elif "拉伸" in fit_label:
                self.settings["fit_mode"] = "stretch"
            else:
                self.settings["fit_mode"] = "auto"
        if hasattr(self, "settings_skip_var"):
            self.settings["skip_locked"] = bool(self.settings_skip_var.get())
            self.settings["auto_next_page"] = bool(self.settings_auto_var.get())
            if hasattr(self, "settings_fast_var"):
                self.settings["fast_mode"] = bool(self.settings_fast_var.get())
                if hasattr(self, "settings_turbo_var"):
                    self.settings["turbo_mode"] = bool(self.settings_turbo_var.get())
        if hasattr(self, "skip_locked_var"):
            self.settings["skip_locked"] = bool(self.skip_locked_var.get())
            if hasattr(self, "skip_completed_var"):
                self.settings["skip_completed"] = bool(self.skip_completed_var.get())
            self.settings["auto_next_page"] = bool(self.auto_next_var.get())
        save_settings(self.settings)

    def _on_language_changed(self, _event: tk.Event | None = None) -> None:
        label = self.language_var.get()
        code = self._language_choices.get(label, "zh-Hant-HK")
        self.settings["ocr_language"] = code
        save_settings(self.settings)
        self.append_log(f"OCR 語言切換為：{label}（{code}）", "ok")
        if hasattr(self, "scan_conn_var"):
            self.scan_conn_var.set(f"已選擇遊戲語言：{label}")
        if hasattr(self, "window_hint_var"):
            self._update_elevation_state()

    def _save_scan_settings(self) -> None:
        self.settings["skip_locked"] = bool(self.skip_locked_var.get())
        self.settings["skip_completed"] = bool(self.skip_completed_var.get())
        self.settings["auto_next_page"] = bool(self.auto_next_var.get())
        if hasattr(self, "language_var"):
            self.settings["ocr_language"] = self._language_choices.get(
                self.language_var.get(), "zh-Hant-HK"
            )
        if hasattr(self, "settings_skip_var"):
            self.settings_skip_var.set(self.skip_locked_var.get())
            self.settings_auto_var.set(self.auto_next_var.get())
        save_settings(self.settings)

    def show_catch_history(self) -> None:
        events = history.recent(200)
        win = tk.Toplevel(self)
        win.title("抓捕紀錄")
        win.configure(bg=theme.BG)
        win.geometry(f"{s(620)}x{s(520)}")
        win.transient(self)
        tk.Label(
            win, text="抓捕進度紀錄", bg=theme.BG, fg=theme.INK,
            font=f(16, "bold"),
        ).pack(anchor="w", padx=s(20), pady=(s(16), s(4)))
        tk.Label(
            win, text="由圖鑑剩餘次數變化自動記錄，不是遊戲結算畫面 OCR。",
            bg=theme.BG, fg=theme.MUTED, font=f(8.5),
        ).pack(anchor="w", padx=s(20), pady=(0, s(8)))
        body = tk.Text(
            win, bg=theme.CARD, fg=theme.INK, relief="flat",
            font=f(9), padx=s(12), pady=s(10), wrap="word",
        )
        body.pack(fill="both", expand=True, padx=s(20), pady=(0, s(16)))
        if not events:
            body.insert("1.0", "尚無紀錄。\n\n下一次掃描使剩餘次數下降，或把星寵標記為已領完後，會出現在這裡。")
        else:
            for event in reversed(events):
                number = event.get("number", "")
                name = event.get("name", "")
                before = event.get("before")
                after = event.get("after")
                moment = str(event.get("time", "")).replace("T", " ")[:19]
                if event.get("completed"):
                    line = f"{moment}  NO.{number} {name} · 已領完（{before} → {after}）"
                else:
                    line = f"{moment}  NO.{number} {name} · 剩餘 {before} → {after}"
                body.insert("end", line + "\n")
        body.configure(state="disabled")

    def open_data_folder(self) -> None:
        try:
            os.startfile(DATA_DIR)
        except OSError as exc:
            self.toast(f"無法開啟資料夾：{exc}")

    def export_csv(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self, title="匯出星結進度", defaultextension=".csv",
            filetypes=[("CSV 檔案", "*.csv")], initialfile="星結進度.csv",
        )
        if not path:
            return
        try:
            self.store.export_csv(Path(path))
        except OSError as exc:
            messagebox.showerror("匯出失敗", str(exc), parent=self)
            return
        self.toast("已匯出 CSV")

    def clear_data(self) -> None:
        if not messagebox.askyesno("清除所有紀錄", "確定要清除所有星寵掃描紀錄嗎？此動作會保留遊戲資料，只會刪除助手自己的紀錄。", parent=self):
            return
        self.store.clear()
        self.selected_number = None
        bridge.export_progress(self.store)
        try:
            self.map_panel.refresh_progress()
        except Exception:
            pass
        self.refresh_overview()
        self.toast("已清除所有紀錄，地圖已同步")

    # ------------------------------------------------------------------
    # game window
    # ------------------------------------------------------------------
    def refresh_windows(self, *, select_default: bool = False, announce: bool = False) -> None:
        try:
            windows = list_windows()
        except Exception as exc:
            windows = []
            self.append_log(f"列舉視窗失敗：{exc}", "error")
        windows.sort(key=_natural_window_sort)
        labels: list[str] = []
        mapping: dict[str, object] = {}
        for index, window in enumerate(windows):
            base = window.label
            label = base
            if label in mapping:
                label = f"{base}  ({index + 1})"
            labels.append(label)
            mapping[label] = window

        self.windows_by_label = mapping
        if hasattr(self, "window_combo"):
            self.window_combo.configure(values=labels, state="readonly" if labels else "disabled")
        preferred = None
        for window in windows:
            exe = (window.exe or "").lower()
            terms = [str(t).lower() for t in self.settings.get("game_title_terms", [])]
            if exe == str(self.settings.get("game_process", "")).lower() or any(t and t in window.title.lower() for t in terms):
                preferred = window
                break
        chosen_label = ""
        if preferred is not None:
            for label, window in mapping.items():
                if window.hwnd == preferred.hwnd:
                    chosen_label = label
                    break
        elif self.window_info is not None and self._window_exists(self.window_info.hwnd):
            for label, window in mapping.items():
                if window.hwnd == self.window_info.hwnd:
                    chosen_label = label
                    break

        if chosen_label:
            self.window_var.set(chosen_label)
            self.window_info = mapping[chosen_label]
            self.settings["window_title"] = self.window_info.title
            save_settings(self.settings)
            self.scan_conn_var.set(_safe_trim(f"{self.window_info.title} · {self.window_info.width}×{self.window_info.height}", 52))
            self.window_hint_var.set("已找到遊戲視窗。掃描時請勿移動滑鼠；F8 可停止。")
            self.scan_dot.delete("all")
            self.scan_dot.create_oval(0, 0, s(8), s(8), fill=theme.TEAL, outline="")
            if hasattr(self, "settings_window_var"):
                self.settings_window_var.set(f"{self.window_info.title}  ·  {self.window_info.width}×{self.window_info.height}  ·  {self.window_info.exe}")
        else:
            self.window_info = None
            self.window_var.set("")
            self.scan_conn_var.set("未偵測到遊戲視窗" if not labels else "請選擇遊戲視窗")
            self.window_hint_var.set("找不到 AzurPromilia.exe。請先啟動遊戲，再按「重新偵測」。")
            self.scan_dot.delete("all")
            self.scan_dot.create_oval(0, 0, s(8), s(8), fill=theme.MUTED_LIGHT, outline="")
            if hasattr(self, "settings_window_var"):
                self.settings_window_var.set("尚未偵測到遊戲視窗")
        self._update_elevation_state()
        self._refresh_sidebar_status()
        if announce:
            if self.window_info:
                self.toast(f"已連線：{_safe_trim(self.window_info.title, 28)}")
                self.append_log(f"已連結遊戲視窗：{self.window_info.title}", "ok")
            else:
                self.toast("未偵測到遊戲視窗，請先開啟遊戲")
                self.append_log("未偵測到遊戲視窗，請先開啟遊戲。", "warn")

    def _on_window_selected(self, _event: tk.Event) -> None:
        label = self.window_var.get()
        info = self.windows_by_label.get(label)
        if info is None:
            return
        self.window_info = info
        self.settings["window_title"] = info.title
        save_settings(self.settings)
        self.scan_conn_var.set(_safe_trim(f"{info.title} · {info.width}×{info.height}", 52))
        self.scan_dot.delete("all")
        self.scan_dot.create_oval(0, 0, s(8), s(8), fill=theme.TEAL, outline="")
        self.append_log(f"已選擇視窗：{info.title}", "info")
        self._update_elevation_state()
        self._refresh_sidebar_status()
        if hasattr(self, "settings_window_var"):
            self.settings_window_var.set(f"{info.title}  ·  {info.width}×{info.height}  ·  {info.exe}")

    def resolve_source(self, *, silent: bool = False) -> GameSource | None:
        fit_mode = str(self.settings.get("fit_mode", "auto"))
        if self.window_info is not None and self._window_exists(self.window_info.hwnd):
            try:
                return GameSource(self.window_info.hwnd, fit_mode=fit_mode)
            except Exception:
                pass
        preferred = find_game_window(self.settings)
        if preferred is not None:
            self.window_info = preferred
            try:
                self.window_var.set(next((label for label, w in self.windows_by_label.items() if w.hwnd == preferred.hwnd), ""))
            except tk.TclError:
                pass
            try:
                return GameSource(preferred.hwnd, fit_mode=fit_mode)
            except Exception:
                pass
        if not silent:
            self.toast("尚未偵測到遊戲視窗，請先開啟遊戲並按重新偵測")
        return None

    def focus_game(self) -> None:
        source = self.resolve_source()
        if source is None:
            return
        try:
            source.activate()
            self.toast("已切到遊戲視窗")
            self.append_log("已切到遊戲視窗。", "muted")
        except AutomationError as exc:
            self.toast(str(exc))

    # ------------------------------------------------------------------
    # scanning
    # ------------------------------------------------------------------
    def _set_scan_buttons(self, enabled: bool) -> None:
        for button in (getattr(self, "scan_single_button", None), getattr(self, "scan_page_button", None),
                       getattr(self, "scan_all_button", None)):
            if button is not None:
                button.set_enabled(enabled)
        if hasattr(self, "stop_button"):
            self.stop_button.set_enabled(not enabled)
        if hasattr(self, "page_spin"):
            try:
                self.page_spin.configure(state="normal" if enabled else "disabled")
            except tk.TclError:
                pass
        if hasattr(self, "language_combo"):
            try:
                self.language_combo.configure(state="readonly" if enabled else "disabled")
            except tk.TclError:
                pass

    def _page_number(self) -> int:
        try:
            return max(1, min(99, int(self.page_var.get())))
        except (tk.TclError, ValueError):
            self.page_var.set(1)
            return 1

    def start_scan(self, mode: str) -> None:
        if self.scanning:
            return
        if self.window_info and "jp" in (self.window_info.exe or "").lower():
            if str(self.settings.get("ocr_language")) != "ja-JP":
                if not messagebox.askyesno(
                    "語言可能不符",
                    "偵測到日文版遊戲，但目前 OCR 語言不是日本語。\n\n"
                    "掃描日文畫面時這會讓星結次數與編號全部辨識錯誤。\n"
                    "仍要使用目前語言掃描嗎？",
                    parent=self,
                ):
                    return
        if getattr(self, "requires_admin", False):
            messagebox.showwarning(
                "需要管理員權限",
                "遊戲目前以管理員身分執行，助手不是。\n\n"
                "Windows 會攔截非管理員程式對遊戲的滑鼠點擊。\n"
                "請先關閉助手，右鍵 藍原科技震撼人心.exe（或 啟動藍原科技.bat）→「以管理員身分執行」，"
                "或按掃描頁的「以管理員重新啟動」。",
                parent=self,
            )
            return
        if not getattr(self, "aspect_ok", True):
            fit_mode = str(self.settings.get("fit_mode", "auto"))
            mode_text = "自動黑邊裁切" if fit_mode in {"auto", "letterbox"} else "拉伸對應"
            if not messagebox.askyesno(
                "非 16:9 畫面",
                f"目前遊戲視窗比例約 {self.game_aspect:.2f}:1，非 16:9。\n\n"
                f"助手會使用「{mode_text}」對應。\n"
                "請先按「更新預覽」確認 8×3 框線貼齊卡片；框線沒對準就按取消。\n\n"
                "仍要開始掃描嗎？",
                parent=self,
            ):
                return
        source = self.resolve_source()
        if source is None:
            self.refresh_windows(select_default=True)
            source = self.resolve_source()
            if source is None:
                self.append_log("無法開始：沒有可用的遊戲視窗。", "error")
                self.toast("請先開啟遊戲，並在掃描中心按重新偵測")
                return
        self._save_scan_settings()
        self._save_settings_values()
        page_no = self._page_number()
        self._current_scan_page = page_no
        self.settings["skip_locked"] = bool(self.skip_locked_var.get())
        self.settings["skip_completed"] = bool(self.skip_completed_var.get())
        self.settings["auto_next_page"] = bool(self.auto_next_var.get())
        self.scanning = True
        self.map_panel.pause()
        self._scan_finalized = False
        self._scan_mode = mode
        self.stop_event = threading.Event()
        install_stop_hotkey(self.stop_event)
        self._set_scan_buttons(False)
        self.progress_bar.set(0)
        self.progress_detail_var.set("")
        self.progress_status_var.set("正在啟動掃描…")
        mode_text = {"all": "自動掃描全部", "page": "掃描本頁", "single": "掃描目前星寵"}.get(mode, "掃描")
        self.append_log(f"開始{mode_text}（頁碼 {page_no}）", "ok")
        self._update_status_bar()
        self._refresh_sidebar_status()
        self.scan_thread = threading.Thread(
            target=self._scan_worker,
            args=(source, mode, page_no),
            name="starcodex-scan",
            daemon=True,
        )
        self.scan_thread.start()

    def _scan_worker(self, source: GameSource, mode: str, page_no: int) -> None:
        def emit(kind: str, **payload) -> None:
            self.scan_events.put((kind, payload))

        engine = ScanEngine(source, self.store, self.settings, emit, self.stop_event)
        try:
            if mode == "single":
                engine.scan_single()
                emit("scan_done", pages=0, pets=1, errors=[], stopped=False, mode=mode)
            elif mode == "page":
                engine.ensure_grid()
                result = engine.scan_page(page_no)
                emit("scan_done", pages=1, pets=len(result.pets), errors=list(result.errors), stopped=False, mode=mode)
            else:
                result = engine.scan_all(page_no)
                emit("scan_done", **result, mode=mode)
        except ScanStopped:
            emit("scan_stopped", mode=mode)
        except Exception as exc:
            traceback.print_exc()
            emit("scan_error", message=str(exc), mode=mode)
        finally:
            emit("scan_finished", mode=mode)

    def _poll_events(self) -> None:
        try:
            while True:
                kind, payload = self.scan_events.get_nowait()
                try:
                    self._handle_scan_event(kind, payload)
                except Exception:
                    traceback.print_exc()
        except queue.Empty:
            pass
        self.after(80, self._poll_events)

    def _handle_scan_event(self, kind: str, payload: dict) -> None:
        if kind == "log":
            self.append_log(str(payload.get("message", "")), str(payload.get("level", "info")))
        elif kind == "progress":
            total = max(1, int(payload.get("total", 24)))
            slot = int(payload.get("slot", 0))
            self.progress_bar.set(slot / total)
            self.progress_status_var.set(str(payload.get("text", "掃描中…")))
            self.progress_detail_var.set(f"第 {payload.get('page', 1)} 頁 · 已處理 {slot}/{total} 格")
        elif kind == "page_start":
            page = int(payload.get("page", 1))
            self.append_log(f"開始掃描第 {page} 頁。", "info")
            self.progress_bar.set(0)
            self.progress_status_var.set(f"第 {page} 頁：拍攝星寵詳情")
        elif kind == "page_done":
            page = int(payload.get("page", 1))
            records = payload.get("records", [])
            skipped = int(payload.get("skipped", 0))
            errors = payload.get("errors", []) or []
            self.append_log(f"第 {page} 頁完成：更新 {len(records)} 隻，跳過 {skipped} 隻未解鎖。", "ok")
            for err in errors:
                self.append_log(str(err), "warn")
            self.progress_status_var.set(f"第 {page} 頁完成，已更新 {len(records)} 隻")
            # Do not rebuild dozens of cards while the worker is still scanning.
            self.refresh_overview(rebuild_list=False)
            self._overview_dirty = True
        elif kind == "activity":
            self.progress_status_var.set(str(payload.get("text", "")))
        elif kind == "record":
            record = payload.get("record")
            if record is not None:
                self.append_log(f"已更新 NO.{record.number} {self.pet_name(record)}", "ok")
                self.refresh_overview()
        elif kind == "preview":
            image = payload.get("image")
            if image is not None:
                self.preview_pil = image
                state = payload.get("state", "")
                if state == "grid":
                    self._set_preview_state("圖鑑選擇", theme.TEAL_SOFT, theme.TEAL_DARK)
                elif state == "detail":
                    self._set_preview_state("星寵詳情", theme.GOLD_SOFT, theme.GOLD_DARK)
                self._render_preview()
        elif kind == "scan_done":
            self._finalize_scan(payload, stopped=bool(payload.get("stopped", False)))
        elif kind == "scan_stopped":
            self._finalize_scan(payload, stopped=True)
        elif kind == "scan_error":
            self._finalize_scan(payload, error=str(payload.get("message", "掃描失敗")))
        elif kind == "scan_finished":
            if not self._scan_finalized:
                self._finalize_scan(payload)

    def _finalize_scan(self, payload: dict, *, stopped: bool = False, error: str | None = None) -> None:
        if self._scan_finalized:
            return
        self._scan_finalized = True
        self.scanning = False
        self.map_panel.resume()
        bridge.export_progress(self.store)
        if self.stop_event is not None:
            # Also stops the polling F8 listener for this run.
            self.stop_event.set()
        self._set_scan_buttons(True)
        self._update_status_bar()
        pages = int(payload.get("pages", 0) or 0)
        pets = int(payload.get("pets", 0) or 0)
        errors = payload.get("errors", []) or []
        if error:
            self.progress_status_var.set("掃描中止")
            self.progress_detail_var.set("請查看掃描紀錄")
            self.append_log(f"掃描中止：{error}", "error")
            self.toast("掃描中止，請查看紀錄")
            self.after(250, self._bring_app_forward)
            self.after(400, lambda: messagebox.showerror("掃描中止", error, parent=self))
        elif stopped:
            self.progress_status_var.set("已停止")
            self.progress_detail_var.set(f"已更新 {pets} 隻星寵")
            self.append_log(f"已停止掃描，共更新 {pets} 隻。", "warn")
            self.toast("已停止掃描")
            self.after(250, self._bring_app_forward)
        else:
            self.progress_status_var.set("掃描完成")
            self.progress_detail_var.set(f"共 {pages} 頁 · 更新 {pets} 隻")
            self.progress_bar.set(1.0)
            self.append_log(f"掃描完成：{pages} 頁，更新 {pets} 隻。", "ok")
            if errors:
                self.append_log(f"有 {len(errors)} 個項目需要留意。", "warn")
            self.toast(f"掃描完成 · 更新 {pets} 隻星寵")
            self.after(250, self._bring_app_forward)
        self.refresh_overview()
        self._refresh_sidebar_status()

    def request_stop(self) -> None:
        if not self.scanning:
            return
        if self.stop_event is not None:
            self.stop_event.set()
            self.append_log("收到停止指令，正在收尾…", "warn")
            self.progress_status_var.set("正在停止…")
            if hasattr(self, "stop_button"):
                self.stop_button.set_enabled(False)

    def _bring_app_forward(self) -> None:
        try:
            self.deiconify()
            self.lift()
            self.focus_force()
            try:
                hwnd = int(self.wm_frame(), 16)
                if hwnd:
                    activate_window(hwnd, timeout=0.35)
            except Exception:
                pass
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    # misc UI
    # ------------------------------------------------------------------
    def toast(self, message: str) -> None:
        if self._toast_job:
            try:
                self.after_cancel(self._toast_job)
            except tk.TclError:
                pass
        if getattr(self, "_toast_label", None) is not None:
            try:
                self._toast_label.destroy()
            except tk.TclError:
                pass
        label = tk.Label(
            self, text=message, bg=theme.INK, fg="#FFFFFF", font=f(9.5, "bold"),
            padx=s(18), pady=s(9), bd=0,
        )
        label.place(relx=0.5, rely=0.965, anchor="s")
        label.lift()
        self._toast_label = label
        self._toast_job = self.after(2800, self._clear_toast)

    def _clear_toast(self) -> None:
        if getattr(self, "_toast_label", None) is not None:
            try:
                self._toast_label.destroy()
            except tk.TclError:
                pass
            self._toast_label = None
        self._toast_job = None

    def _on_close(self) -> None:
        if self.scanning and self.stop_event is not None:
            if not messagebox.askyesno("掃描進行中", "掃描仍在進行，確定要關閉助手嗎？", parent=self):
                return
            self.stop_event.set()
        try:
            bridge.export_progress(self.store)
        except Exception:
            pass
        try:
            if hasattr(self, "map_panel"):
                self.map_panel.close()
        except Exception:
            pass
        try:
            save_settings(self.settings)
        except Exception:
            pass
        try:
            self.destroy()
        except tk.TclError:
            # Embedded APbetterMap registers after-callbacks on our root.
            # Tk can try to delete one of those Tcl commands twice during
            # teardown; the window is already closing, so do not block exit.
            try:
                self.quit()
            except tk.TclError:
                pass


def main() -> None:
    parser = argparse.ArgumentParser(description=APP_TITLE)
    parser.add_argument("--smoke-map", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    app = StarCodexApp()
    if args.smoke_map:
        app.show_page("map")
        deadline = time.time() + 45
        while time.time() < deadline and not app.map_panel._started:
            app.update()
            time.sleep(0.05)
        while time.time() < deadline:
            app.update()
            time.sleep(0.05)
            if app.map_panel.window is not None:
                break
        window = app.map_panel.window
        # Wait for the actual map data, not just the MapWindow object. This is
        # the clean-release path that used to leave the map at minimum zoom.
        if window is not None:
            while time.time() < deadline:
                app.update()
                time.sleep(0.05)
                if (getattr(window, "maps", None) or {}).get(window.region):
                    break
        map_ready = bool(window is not None and (getattr(window, "maps", None) or {}).get(window.region))
        if map_ready:
            # Let the post-load fit/overlay callbacks run before measuring.
            for _ in range(20):
                app.update()
                time.sleep(0.05)
        zoom = window.view_zoom() if window is not None else None
        tools_width = tools_height = 0
        tools_mapped = False
        route_button_count = 0
        open_tools = getattr(app.map_panel, "_open_tools_menu", None)
        if window is not None and callable(open_tools):
            open_tools()
            app.update()
            time.sleep(0.2)
            app.update()
            panel = getattr(app.map_panel, "_tools_dialog", None)
            if panel is not None:
                tools_mapped = bool(panel.winfo_ismapped())
                tools_width, tools_height = panel.winfo_width(), panel.winfo_height()
                for child in panel.winfo_children():
                    for nested in child.winfo_children():
                        route_button_count += sum(
                            1 for button in nested.winfo_children()
                            if button.winfo_class() == "Button"
                        )
        pause_ok = filter_ok = progress_ok = None
        focus_ok = portrait_ok = False
        if window is not None:
            app.map_panel.pause()
            pause_ok = bool(app.map_panel.worker and app.map_panel.worker.pause.is_set())
            app.map_panel.resume()
            window.toggle_kibo_filter()
            filter_ok = bool(window.only_unfinished_kibo.get())
            progress_ok = app.map_panel.worker is not None and window.star_progress.available
            pet = app.store.get("10")
            wiki_pet = app.wiki.get("10")
            if pet is not None and wiki_pet and wiki_pet.locations:
                app.open_map_for_pet(pet, dict(wiki_pet.locations[0]))
                focus_deadline = time.time() + 5
                while time.time() < focus_deadline and window.selected is None:
                    app.update()
                    time.sleep(0.05)
                focus_ok = window.selected is not None
                if window.selected is not None:
                    portrait_ok = bool(app.map_panel._portrait_for_point(window.selected))
        result = {
            "frozen": bool(getattr(sys, "frozen", False)),
            "map_loaded": window is not None,
            "map_ready": map_ready,
            "zoom": zoom,
            "zoom_ok": bool(zoom is not None and zoom >= 0.1),
            "tools_mapped": tools_mapped,
            "tools_size": [tools_width, tools_height],
            "tools_ok": bool(not callable(open_tools) or (tools_mapped and tools_width >= 400 and tools_height >= 300)),
            "route_button_count": route_button_count,
            "route_image_ok": bool(
                callable(getattr(window, "current_route_path", None))
                and window.current_route_path() is not None
            ) if window is not None else False,
            "status": app.map_panel.status_var.get(),
            "error": app.map_panel._error,
            "pause_ok": pause_ok,
            "kibo_filter_ok": filter_ok,
            "progress_loaded": progress_ok,
            "focus_ok": focus_ok,
            "portrait_ok": portrait_ok,
            "progress_file": str(bridge.PROGRESS_FILE),
        }
        try:
            (DATA_DIR / "smoke_map.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass
        app._on_close()
        return
    try:
        icon_path = APP_DIR / "assets" / "icon.ico"
        if icon_path.exists():
            app.iconbitmap(str(icon_path))
    except Exception:
        pass
    app.mainloop()


def _run_with_error_log() -> None:
    try:
        main()
    except Exception:
        ensure_dirs()
        log_path = DATA_DIR / "last_error.log"
        try:
            log_path.write_text(traceback.format_exc(), encoding="utf-8")
        except OSError:
            pass
        try:
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(
                APP_TITLE,
                "助手啟動失敗。\n\n"
                f"錯誤紀錄：{log_path}\n\n"
                f"{traceback.format_exc()[-700:]}",
                parent=root,
            )
            root.destroy()
        except Exception:
            pass


if __name__ == "__main__":
    _run_with_error_log()





