from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

BG = "#F2F6F1"
BG_SOFT = "#EAF1EA"
CARD = "#FFFFFF"
CARD_SOFT = "#F7FAF6"
INK = "#17332E"
INK_SOFT = "#2D4842"
MUTED = "#6F8179"
MUTED_LIGHT = "#93A39B"
LINE = "#E1E9E1"
LINE_STRONG = "#CBD9CE"
SIDEBAR = "#123A34"
SIDEBAR_SOFT = "#1B4A42"
SIDEBAR_TEXT = "#EAF5EF"
SIDEBAR_MUTED = "#93B4A9"
TEAL = "#2C9C8C"
TEAL_DARK = "#217E72"
TEAL_SOFT = "#DDF1EA"
TEAL_MID = "#8ACFC2"
GREEN = "#3E9668"
GREEN_SOFT = "#E2F2E7"
GOLD = "#D89A4E"
GOLD_DARK = "#BF8034"
GOLD_SOFT = "#FBF0DD"
RED = "#C25C4F"
RED_SOFT = "#F8E6E1"
BLUE = "#5D8FB5"
BLUE_SOFT = "#E6EFF6"
SHADOW = "#E4ECE4"

FONT_FAMILY = "Microsoft JhengHei UI"
FONT_EN = "Segoe UI"

SPACE = 1.0  # updated by the app for the current display scaling


def set_scale(scale: float) -> None:
    global SPACE
    SPACE = max(0.75, min(3.0, scale))


def s(value: float) -> int:
    return int(round(value * SPACE))


def f(size: float, weight: str = "normal", family: str | None = None) -> tuple:
    return (family or FONT_FAMILY, int(round(size)), weight)


def apply_style(root: tk.Misc) -> None:
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure(
        "TCombobox",
        fieldbackground=CARD,
        background=CARD,
        foreground=INK,
        arrowcolor=MUTED,
        bordercolor=LINE_STRONG,
        lightcolor=CARD,
        darkcolor=CARD,
        padding=(s(10), s(5)),
        font=f(9.5),
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", CARD), ("disabled", CARD_SOFT)],
        foreground=[("disabled", MUTED_LIGHT)],
        bordercolor=[("focus", TEAL), ("hover", TEAL_MID)],
    )
    style.configure(
        "Codex.Vertical.TScrollbar",
        background=LINE_STRONG,
        troughcolor=BG,
        bordercolor=BG,
        arrowcolor=BG,
        lightcolor=LINE_STRONG,
        darkcolor=LINE_STRONG,
        width=s(7),
        arrowsize=s(7),
    )
    style.map("Codex.Vertical.TScrollbar", background=[("active", TEAL_MID)])
    style.configure(
        "Codex.TSpinbox",
        fieldbackground=CARD,
        background=CARD,
        foreground=INK,
        bordercolor=LINE_STRONG,
        lightcolor=CARD,
        darkcolor=CARD,
        arrowsize=s(10),
        padding=(s(6), s(3)),
        font=f(9.5),
    )
    style.map("Codex.TSpinbox", bordercolor=[("focus", TEAL)])


def measure(text: str, size: float, weight: str = "normal") -> int:
    return tkfont.Font(family=FONT_FAMILY, size=int(round(size)), weight=weight).measure(text)
