from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk
from typing import Callable

from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageTk

from . import theme
from .theme import s, f


def rounded_points(x1: float, y1: float, x2: float, y2: float, radius: float, steps: int = 6) -> list[float]:
    radius = max(0.0, min(radius, (x2 - x1) / 2, (y2 - y1) / 2))
    points: list[float] = []
    corners = [
        (x2 - radius, y1 + radius, -90, 0),
        (x2 - radius, y2 - radius, 0, 90),
        (x1 + radius, y2 - radius, 90, 180),
        (x1 + radius, y1 + radius, 180, 270),
    ]
    for cx, cy, start, end in corners:
        for i in range(steps + 1):
            angle = math.radians(start + (end - start) * i / steps)
            points.extend((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    return points


def draw_round_rect(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float, radius: float, **kwargs) -> int:
    return canvas.create_polygon(rounded_points(x1, y1, x2, y2, radius), smooth=False, **kwargs)


class RoundedCard(tk.Frame):
    def __init__(
        self,
        parent: tk.Misc,
        *,
        fill: str = theme.CARD,
        border: str = theme.LINE,
        radius: float = 16,
        padding: float = 2,
        shadow: bool = True,
        height: int | None = None,
        parent_bg: str | None = None,
        **kwargs,
    ) -> None:
        bg = parent_bg or _parent_bg(parent)
        super().__init__(parent, bg=bg, bd=0, highlightthickness=0, **kwargs)
        self._fill = fill
        self._border = border
        self._radius = radius
        self._padding = padding
        self._shadow = shadow
        self._bg = bg
        if height is not None:
            self.configure(height=height)
            self.pack_propagate(False)
            self.grid_propagate(False)
        self.canvas = tk.Canvas(self, bg=bg, bd=0, highlightthickness=0)
        self.canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self.body = tk.Frame(self, bg=fill, bd=0, highlightthickness=0)
        self.body.pack(fill="both", expand=True, padx=max(1, s(padding)), pady=max(1, s(padding)))
        self._last_size = (0, 0)
        self.bind("<Configure>", self._on_configure)
        self.bind("<Destroy>", lambda e: None)

    def set_border(self, color: str, width: int = 1) -> None:
        if color == self._border and width == getattr(self, "_border_width", 1):
            return
        self._border = color
        self._border_width = width
        self._draw(self._last_size[0], self._last_size[1])

    def set_fill(self, color: str) -> None:
        if color == self._fill:
            return
        self._fill = color
        self.body.configure(bg=color)
        self._draw(self._last_size[0], self._last_size[1])

    def _on_configure(self, event: tk.Event) -> None:
        self._draw(event.width, event.height)

    def _draw(self, width: int, height: int) -> None:
        if width <= 2 or height <= 2:
            return
        signature = (
            width,
            height,
            self._fill,
            self._border,
            self._radius,
            self._padding,
            self._shadow,
            getattr(self, "_border_width", 1),
        )
        if signature == getattr(self, "_drawn_signature", None):
            return
        self._drawn_signature = signature
        self._last_size = (width, height)
        self.canvas.delete("card")
        pad = max(1, s(self._padding))
        shadow_offset = max(1, s(2)) if self._shadow else 0
        right = width - 1
        bottom = height - 1
        if self._shadow:
            draw_round_rect(
                self.canvas, 1, shadow_offset + 1, right, bottom, s(self._radius),
                fill=theme.SHADOW, outline="", tags="card",
            )
        border_width = max(1, getattr(self, "_border_width", 1))
        draw_round_rect(
            self.canvas, 0, 0, right - shadow_offset, bottom - shadow_offset, s(self._radius),
            fill=self._fill, outline=self._border, width=border_width, tags="card",
        )
        self.canvas.tag_lower("card")


def _parent_bg(widget: tk.Misc) -> str:
    try:
        return str(widget.cget("bg"))
    except tk.TclError:
        return theme.BG


class PillButton(tk.Canvas):
    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command: Callable[[], None] | None = None,
        *,
        variant: str = "primary",
        width: int | None = None,
        height: float = 38,
        font_size: float = 10,
        parent_bg: str | None = None,
        padx: float = 18,
    ) -> None:
        self._text = text
        self._command = command
        self._variant = variant
        self._enabled = True
        self._hover = False
        self._pressed = False
        self._font_size = font_size
        self._padx = padx
        bg = parent_bg or _parent_bg(parent)
        self._bg = bg
        auto_w = theme.measure(text, font_size, "bold") + s(padx) * 2
        w = width if width is not None else auto_w
        h = s(height)
        super().__init__(parent, width=w, height=h, bg=bg, bd=0, highlightthickness=0, cursor="hand2")
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Configure>", lambda e: self._draw())
        self._draw()

    def _colors(self) -> tuple[str, str, str]:
        if not self._enabled:
            return theme.BG_SOFT, theme.MUTED_LIGHT, theme.BG_SOFT
        if self._variant == "primary":
            fill = theme.TEAL_DARK if (self._hover or self._pressed) else theme.TEAL
            return fill, "#FFFFFF", fill
        if self._variant == "gold":
            fill = theme.GOLD_DARK if (self._hover or self._pressed) else theme.GOLD
            return fill, "#FFFFFF", fill
        if self._variant == "danger":
            fill = "#F2D4CE" if (self._hover or self._pressed) else theme.RED_SOFT
            return fill, theme.RED, "#EAC3BB"
        if self._variant == "secondary":
            fill = theme.TEAL_SOFT if (self._hover or self._pressed) else theme.CARD
            return fill, theme.INK, theme.TEAL_MID if self._hover else theme.LINE_STRONG
        # ghost
        fill = theme.BG_SOFT if (self._hover or self._pressed) else self._bg
        return fill, theme.MUTED, fill

    def _draw(self) -> None:
        w = self.winfo_width() if self.winfo_width() > 2 else int(self.cget("width"))
        h = self.winfo_height() if self.winfo_height() > 2 else int(self.cget("height"))
        signature = (w, h, self._text, self._variant, self._enabled, self._hover, self._pressed)
        if signature == getattr(self, "_drawn_signature", None):
            return
        self._drawn_signature = signature
        self.delete("all")
        fill, fg, outline = self._colors()
        draw_round_rect(self, 1, 1, w - 1, h - 1, h / 2 - 1, fill=fill, outline=outline, width=1)
        self.create_text(
            w / 2, h / 2 - s(0.5), text=self._text, fill=fg,
            font=f(self._font_size, "bold"), anchor="center",
        )

    def _on_enter(self, _event: tk.Event) -> None:
        if self._enabled:
            self._hover = True
            self._draw()

    def _on_leave(self, _event: tk.Event) -> None:
        self._hover = False
        self._pressed = False
        self._draw()

    def _on_press(self, _event: tk.Event) -> None:
        if self._enabled:
            self._pressed = True
            self._draw()

    def _on_release(self, _event: tk.Event) -> None:
        was_pressed = self._pressed
        self._pressed = False
        self._draw()
        if self._enabled and was_pressed and self._command:
            self._command()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self.configure(cursor="hand2" if enabled else "arrow")
        self._draw()

    def set_text(self, text: str) -> None:
        self._text = text
        self._draw()


class Chip(tk.Canvas):
    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command: Callable[[], None],
        *,
        active: bool = False,
        parent_bg: str | None = None,
        width: int | None = None,
    ) -> None:
        self._text = text
        self._command = command
        self._active = active
        self._hover = False
        bg = parent_bg or _parent_bg(parent)
        self._bg = bg
        w = width if width is not None else theme.measure(text, 9.5, "bold") + s(26)
        super().__init__(parent, width=w, height=s(30), bg=bg, bd=0, highlightthickness=0, cursor="hand2")
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", lambda e: self._command())
        self._draw()

    def _set_hover(self, value: bool) -> None:
        self._hover = value
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        w, h = int(self.cget("width")), int(self.cget("height"))
        if self._active:
            fill, fg, outline = theme.INK, "#FFFFFF", theme.INK
        elif self._hover:
            fill, fg, outline = theme.TEAL_SOFT, theme.TEAL_DARK, theme.TEAL_MID
        else:
            fill, fg, outline = theme.CARD, theme.MUTED, theme.LINE
        draw_round_rect(self, 1, 1, w - 1, h - 1, h / 2 - 1, fill=fill, outline=outline, width=1)
        self.create_text(w / 2, h / 2 - s(0.5), text=self._text, fill=fg, font=f(9.5, "bold"))

    def set_active(self, active: bool) -> None:
        self._active = active
        self._draw()


class Switch(tk.Canvas):
    def __init__(
        self,
        parent: tk.Misc,
        variable: tk.BooleanVar,
        command: Callable[[], None] | None = None,
        *,
        parent_bg: str | None = None,
    ) -> None:
        self.var = variable
        self.command = command
        self._hover = False
        bg = parent_bg or _parent_bg(parent)
        self._bg = bg
        super().__init__(parent, width=s(42), height=s(24), bg=bg, bd=0, highlightthickness=0, cursor="hand2")
        self.bind("<ButtonRelease-1>", self._toggle)
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self._draw()

    def _set_hover(self, value: bool) -> None:
        self._hover = value
        self._draw()

    def _toggle(self, _event: tk.Event) -> None:
        self.var.set(not self.var.get())
        self._draw()
        if self.command:
            self.command()

    def refresh(self) -> None:
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        w, h = s(42), s(24)
        on = bool(self.var.get())
        track = theme.TEAL if on else theme.LINE_STRONG
        if self._hover:
            track = theme.TEAL_DARK if on else theme.MUTED_LIGHT
        draw_round_rect(self, 1, 1, w - 1, h - 1, (h - 2) / 2, fill=track, outline=track)
        r = h / 2 - s(3)
        cx = w - h / 2 if on else h / 2
        self.create_oval(cx - r, h / 2 - r, cx + r, h / 2 + r, fill="#FFFFFF", outline="")


class ProgressBar(tk.Canvas):
    def __init__(self, parent: tk.Misc, *, parent_bg: str | None = None, height: float = 8) -> None:
        bg = parent_bg or _parent_bg(parent)
        self._bg = bg
        super().__init__(parent, height=s(height), bg=bg, bd=0, highlightthickness=0)
        self._fraction = 0.0
        self.bind("<Configure>", lambda e: self._draw())

    def set(self, fraction: float) -> None:
        self._fraction = max(0.0, min(1.0, fraction))
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 2:
            return
        draw_round_rect(self, 0, 0, w, h, h / 2, fill=theme.BG_SOFT, outline="")
        if self._fraction > 0:
            fill_w = max(h, w * self._fraction)
            draw_round_rect(self, 0, 0, fill_w, h, h / 2, fill=theme.TEAL, outline="")


class ScrollFrame(tk.Frame):
    def __init__(self, parent: tk.Misc, *, bg: str = theme.BG, **kwargs) -> None:
        super().__init__(parent, bg=bg, bd=0, highlightthickness=0, **kwargs)
        self._bg = bg
        self.canvas = tk.Canvas(self, bg=bg, bd=0, highlightthickness=0)
        self.scrollbar = ttk.Scrollbar(
            self, orient="vertical", command=self.canvas.yview,
            style="Codex.Vertical.TScrollbar",
        )
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        # The scrollbar must be packed before the expanding canvas; otherwise
        # re-showing it after the canvas already consumed the cavity leaves it
        # at a 1px width (the detail panel appeared clipped and unscrollable).
        self.scrollbar.pack(side="right", fill="y", padx=(s(4), 0))
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=bg, bd=0, highlightthickness=0)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)
        self._scrollbar_visible = True
        self._scroll_job = None

    def _on_inner(self, _event: tk.Event) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self._schedule_scrollbar()

    def _on_canvas(self, event: tk.Event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)
        self._schedule_scrollbar()

    def _schedule_scrollbar(self) -> None:
        if self._scroll_job:
            self.after_cancel(self._scroll_job)
        self._scroll_job = self.after(30, self._update_scrollbar)

    def _update_scrollbar(self) -> None:
        self._scroll_job = None
        try:
            needs = self.inner.winfo_reqheight() > self.canvas.winfo_height() + 2
            mapped = bool(self.scrollbar.winfo_ismapped())
            if needs and not mapped:
                self.scrollbar.pack(side="right", fill="y", padx=(s(4), 0), before=self.canvas)
                self._scrollbar_visible = True
            elif not needs and mapped:
                self.scrollbar.pack_forget()
                self._scrollbar_visible = False
        except tk.TclError:
            pass

    def _bind_wheel(self, _event: tk.Event) -> None:
        self.canvas.bind_all("<MouseWheel>", self._wheel)

    def _unbind_wheel(self, _event: tk.Event) -> None:
        self.canvas.unbind_all("<MouseWheel>")

    def _wheel(self, event: tk.Event) -> None:
        delta = int(-event.delta / 120) if event.delta else 0
        self.canvas.yview_scroll(delta * 3, "units")

    def scroll_to_top(self) -> None:
        self.canvas.yview_moveto(0)


class SidebarNav(tk.Canvas):
    def __init__(self, parent: tk.Misc, text: str, command: Callable[[], None], *, parent_bg: str = theme.SIDEBAR) -> None:
        super().__init__(parent, width=s(180), height=s(44), bg=parent_bg, bd=0, highlightthickness=0, cursor="hand2")
        self._text = text
        self._command = command
        self._active = False
        self._hover = False
        self._bg = parent_bg
        self.bind("<Enter>", lambda e: self._hover_event(True))
        self.bind("<Leave>", lambda e: self._hover_event(False))
        self.bind("<ButtonRelease-1>", lambda e: self._command())
        self._draw()

    def _hover_event(self, value: bool) -> None:
        self._hover = value
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        w, h = int(self.cget("width")), int(self.cget("height"))
        if self._active:
            draw_round_rect(self, 0, 1, w, h - 1, s(12), fill=theme.SIDEBAR_SOFT, outline="")
            self.create_rectangle(s(1), s(12), s(4), h - s(12), fill=theme.TEAL_MID, outline="")
            fg = "#FFFFFF"
        elif self._hover:
            draw_round_rect(self, 0, 1, w, h - 1, s(12), fill="#18443D", outline="")
            fg = "#FFFFFF"
        else:
            fg = theme.SIDEBAR_MUTED
        self.create_text(s(24), h / 2, text=self._text, anchor="w", fill=fg, font=f(11, "bold" if self._active else "normal"))

    def set_active(self, active: bool) -> None:
        self._active = active
        self._draw()


def rounded_photo(image: Image.Image, size: int, *, bg: str = theme.CARD, radius: int = 14, border: str | None = theme.LINE) -> ImageTk.PhotoImage:
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        bbox = rgba.getchannel("A").getbbox()
        if bbox:
            rgba = rgba.crop(bbox)
        base = Image.new("RGBA", rgba.size, bg)
        base.alpha_composite(rgba)
        image = base.convert("RGB")
    else:
        image = image.convert("RGB")
    image = ImageOps.fit(image, (size, size), method=Image.LANCZOS, centering=(0.5, 0.5))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)
    out = Image.new("RGB", (size, size), bg)
    out.paste(image, (0, 0), mask)
    if border:
        draw = ImageDraw.Draw(out)
        draw.rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, outline=border, width=max(1, size // 70))
    return ImageTk.PhotoImage(out)


def placeholder_portrait(number: str, size: int, *, bg: str = theme.CARD) -> ImageTk.PhotoImage:
    image = Image.new("RGB", (size, size), bg)
    draw = ImageDraw.Draw(image)
    margin = max(2, size // 16)
    draw.rounded_rectangle((margin, margin, size - margin, size - margin), radius=size // 5, fill=theme.TEAL_SOFT, outline=theme.LINE)
    # simple star
    cx, cy = size / 2, size / 2 - size * 0.03
    outer = size * 0.22
    inner = outer * 0.44
    points = []
    for i in range(10):
        radius = outer if i % 2 == 0 else inner
        angle = math.radians(-90 + i * 36)
        points.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    draw.polygon(points, fill=theme.TEAL)
    try:
        font = ImageFont.truetype("msjh.ttc", max(10, size // 8))
        label = f"NO.{number}" if number else "?"
        bbox = draw.textbbox((0, 0), label, font=font)
        tw = bbox[2] - bbox[0]
        draw.text((cx - tw / 2, size - size * 0.17), label, font=font, fill=theme.TEAL_DARK)
    except OSError:
        pass
    return ImageTk.PhotoImage(image)
