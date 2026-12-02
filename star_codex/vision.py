from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

# Coordinates are normalized against a 16:9 game viewport (2731 x 1535 reference).
GRID_X = [0.2142, 0.2959, 0.3775, 0.4592, 0.5408, 0.6225, 0.7041, 0.7858]
GRID_Y = [0.3355, 0.4990, 0.6625]

HEADER_BOX = (0.036, 0.202, 0.165, 0.266)
PANEL_BOX = (0.660, 0.335, 0.950, 0.900)
BANNER_BOX = (0.660, 0.660, 0.960, 0.900)
DETAIL_TOGGLE = (0.8665, 0.8855)
DETAIL_PORTRAIT_BOX = (0.39, 0.27, 0.61, 0.76)
GRID_NEXT = (0.9715, 0.4985)
GRID_LEFT = (0.0765, 0.5001)

BOTTOM_BOX = (0.15, 0.78, 0.80, 0.95)
RIGHT_PANEL_BOX = (0.705, 0.17, 0.94, 0.73)
TOP_TITLE_BOX = (0.40, 0.14, 0.60, 0.20)

TEAL = (44, 156, 140, 255)
GOLD = (217, 154, 78, 255)
RED = (194, 91, 78, 255)
GRAY = (120, 135, 128, 255)


@dataclass
class ScreenInfo:
    state: str
    bottom_edge: float
    right_lum: float
    top_edge: float
    banner_edge: float


@dataclass
class GridLayout:
    cols: int
    rows: int
    xs: list[float]
    ys: list[float]

    @property
    def total(self) -> int:
        return self.cols * self.rows


def detect_grid_layout(img: Image.Image) -> GridLayout | None:
    """Find the codex card grid from the dark locked-card silhouettes.

    The Traditional and Japanese clients use different UI scales: the total
    codex can be 6 or 7 columns, while the expanded small codex is 8 columns.
    The old fixed 8x3 table clicked the wrong slots, so derive rows/columns
    from the actual capture instead.
    """
    try:
        import cv2

        rgb = np.asarray(img.convert("RGB"))
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        height, width = gray.shape

        def clusters(values: list[float], tolerance: float) -> list[float]:
            groups: list[list[float]] = []
            for value in sorted(values):
                if not groups or value - groups[-1][-1] > tolerance:
                    groups.append([value])
                else:
                    groups[-1].append(value)
            return [sum(group) / len(group) for group in groups if len(group) >= 1]

        # Card outlines are more reliable than silhouettes: they exist for
        # both locked and unlocked cards and give the exact 8/7/6-column
        # layout of the current UI scale.
        edges = cv2.Canny(gray, 40, 110)
        edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=1)
        contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        card_centers: list[tuple[float, float, int]] = []
        for contour in contours:
            x, y, bw, bh = cv2.boundingRect(contour)
            area = bw * bh
            if area < width * height * 0.003 or area > width * height * 0.035:
                continue
            if not (0.55 < bw / max(1, bh) < 1.0):
                continue
            if bw < width * 0.04 or bh < height * 0.05:
                continue
            card_centers.append(((x + bw / 2) / width, (y + bh / 2) / height, area))
        if len(card_centers) >= 10:
            # Deduplicate nested contour hits at nearly the same center.
            card_centers.sort(key=lambda item: item[2], reverse=True)
            kept: list[tuple[float, float, int]] = []
            for center in card_centers:
                if any(abs(center[0] - other[0]) < 0.025 and abs(center[1] - other[1]) < 0.04
                       for other in kept):
                    continue
                kept.append(center)
            xs = clusters([x for x, _y, _a in kept], 0.055)
            ys = clusters([y for _x, y, _a in kept], 0.08)
            if len(xs) >= 6 and len(ys) == 3:
                gaps = [b - a for a, b in zip(ys, ys[1:])]
                if min(gaps) > 0 and max(gaps) / min(gaps) < 1.35:
                    return GridLayout(len(xs), len(ys), xs, ys)

        mask = (gray < 95).astype(np.uint8) * 255
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes: list[tuple[float, float]] = []
        for contour in contours:
            x, y, bw, bh = cv2.boundingRect(contour)
            area = bw * bh
            if area < width * height * 0.0018 or area > width * height * 0.05:
                continue
            if bw < width * 0.045 or bh < height * 0.045:
                continue
            if not 0.5 < bw / max(1, bh) < 1.4:
                continue
            boxes.append(((x + bw / 2) / width, (y + bh / 2) / height))
        if len(boxes) < 6:
            return None

        xs = clusters([x for x, _ in boxes], 0.055)
        ys = clusters([y for _, y in boxes], 0.08)
        if len(xs) < 4 or len(ys) < 2:
            return None

        def regularize(values: list[float], limit: int) -> list[float]:
            values = sorted(values)
            if len(values) < 2:
                return values
            diffs = [b - a for a, b in zip(values, values[1:]) if 0.05 < b - a < 0.25]
            if not diffs:
                return values
            diffs.sort()
            step = diffs[len(diffs) // 2]
            filled = [values[0]]
            for value in values[1:]:
                gap = max(1, round((value - filled[-1]) / step))
                for index in range(1, gap):
                    filled.append(filled[-1] + step)
                filled.append(value)
            # Unlocked cards do not produce a dark silhouette. Extend a
            # regular row/column sequence to the visible page edges.
            while len(filled) < limit and filled[-1] + step < 0.96:
                filled.append(filled[-1] + step)
            return filled[:limit]

        xs = regularize(xs, 8)
        ys = regularize(ys, 3)
        if len(xs) < 6 or len(ys) != 3:
            return None
        gaps = [b - a for a, b in zip(ys, ys[1:])]
        if min(gaps) <= 0 or max(gaps) / min(gaps) >= 1.35:
            return None
        return GridLayout(len(xs), len(ys), xs, ys)
    except Exception:
        return None


def crop_ratio(img: Image.Image, box: tuple[float, float, float, float]) -> Image.Image:
    w, h = img.size
    x1, y1, x2, y2 = box
    return img.crop((int(x1 * w), int(y1 * h), int(x2 * w), int(y2 * h)))


def _gray_array(img: Image.Image) -> np.ndarray:
    arr = np.asarray(img.convert("RGB"), dtype=np.float32) / 255.0
    return 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]


def edge_density(img: Image.Image) -> float:
    gray = _gray_array(img)
    if gray.size == 0:
        return 0.0
    dx = np.abs(np.diff(gray, axis=1)).mean() if gray.shape[1] > 1 else 0.0
    dy = np.abs(np.diff(gray, axis=0)).mean() if gray.shape[0] > 1 else 0.0
    return float((dx + dy) / 2.0)


def detect_content_box(img: Image.Image) -> tuple[int, int, int, int]:
    """Trim near-black letterbox/pillarbox bars from a game capture.

    Returns (left, top, width, height) in the original image. If there are no
    convincing bars, the full image is returned.
    """
    width, height = img.size
    if width < 32 or height < 32:
        return 0, 0, width, height
    arr = np.asarray(img.convert("RGB"), dtype=np.float32) / 255.0
    lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]

    def is_bar_row(y: int) -> bool:
        row = lum[y]
        return float(row.mean()) < 0.045 and float(row.std()) < 0.025

    def is_bar_col(x: int) -> bool:
        col = lum[:, x]
        return float(col.mean()) < 0.045 and float(col.std()) < 0.025

    top = 0
    max_trim_y = int(height * 0.42)
    while top < max_trim_y and is_bar_row(top):
        top += 1
    bottom = height
    while bottom > height - max_trim_y and is_bar_row(bottom - 1):
        bottom -= 1
    left = 0
    max_trim_x = int(width * 0.42)
    while left < max_trim_x and is_bar_col(left):
        left += 1
    right = width
    while right > width - max_trim_x and is_bar_col(right - 1):
        right -= 1
    if right - left < width * 0.35 or bottom - top < height * 0.35:
        return 0, 0, width, height
    if top == 0 and left == 0 and bottom == height and right == width:
        return 0, 0, width, height
    # A few pixels of JPEG noise around the bars should not leak into crops.
    inset = 2
    left = min(left + inset, width - 1)
    top = min(top + inset, height - 1)
    right = max(right - inset, left + 1)
    bottom = max(bottom - inset, top + 1)
    return left, top, right - left, bottom - top


def content_aspect(img: Image.Image) -> float:
    box = detect_content_box(img)
    return box[2] / box[3] if box[3] else 0.0


def mean_luma(img: Image.Image) -> float:
    gray = _gray_array(img)
    return float(gray.mean()) if gray.size else 0.0


def classify_screen(img: Image.Image) -> ScreenInfo:
    bottom = crop_ratio(img, BOTTOM_BOX)
    right = crop_ratio(img, RIGHT_PANEL_BOX)
    top = crop_ratio(img, TOP_TITLE_BOX)
    banner = crop_ratio(img, BANNER_BOX)
    bottom_edge = edge_density(bottom)
    right_lum = mean_luma(right)
    top_edge = edge_density(top)
    banner_edge = edge_density(banner)

    # The codex card grid is the strongest signal. The JP total-codex screen
    # has 6/7 columns and can otherwise be mistaken for the detail screen.
    layout = detect_grid_layout(img)
    if layout is not None and layout.rows == 3 and layout.cols >= 5:
        return ScreenInfo("grid", bottom_edge, right_lum, top_edge, banner_edge)

    state = "unknown"
    if right_lum > 0.74 and bottom_edge > 0.0048 and top_edge < 0.012:
        state = "detail"
    elif right_lum > 0.80 and bottom_edge > 0.006:
        state = "detail"
    elif bottom_edge < 0.0045 and right_lum < 0.79 and (top_edge > 0.004 or banner_edge < 0.012):
        state = "grid"
    elif top_edge > 0.007 and bottom_edge < 0.005:
        state = "grid"
    return ScreenInfo(state, bottom_edge, right_lum, top_edge, banner_edge)


def image_quality(img: Image.Image) -> tuple[float, float]:
    gray = _gray_array(img)
    return float(gray.mean()), float(gray.std())


def is_black_or_blank(img: Image.Image) -> bool:
    mean, std = image_quality(img)
    return mean < 0.035 and std < 0.02


def card_box(img: Image.Image, row: int, col: int) -> tuple[int, int, int, int]:
    w, h = img.size
    cx, cy = GRID_X[col] * w, GRID_Y[row] * h
    hw, hh = 0.0345 * w, 0.040 * h
    return (int(cx - hw), int(cy - 0.062 * h), int(cx + hw), int(cy + 0.062 * h))


def card_stats(img: Image.Image, row: int, col: int) -> tuple[float, float]:
    w, h = img.size
    cx, cy = GRID_X[col] * w, GRID_Y[row] * h
    box = (
        int(cx - 0.026 * w),
        int(cy - 0.030 * h),
        int(cx + 0.026 * w),
        int(cy + 0.036 * h),
    )
    crop = img.crop(box).convert("RGB")
    arr = np.asarray(crop, dtype=np.float32) / 255.0
    if arr.size == 0:
        return 0.0, 0.0
    mx = arr.max(axis=2)
    mn = arr.min(axis=2)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0)
    gray = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    dx = np.abs(np.diff(gray, axis=1)).mean() if gray.shape[1] > 1 else 0.0
    dy = np.abs(np.diff(gray, axis=0)).mean() if gray.shape[0] > 1 else 0.0
    return float(sat.mean()), float((dx + dy) / 2)


def is_locked_card(img: Image.Image, row: int, col: int) -> bool:
    sat, edge = card_stats(img, row, col)
    return sat < 0.135 and edge < 0.022


def card_stats_at(img: Image.Image, cx: float, cy: float) -> tuple[float, float]:
    w, h = img.size
    box = (
        int(cx * w - 0.026 * w), int(cy * h - 0.030 * h),
        int(cx * w + 0.026 * w), int(cy * h + 0.036 * h),
    )
    crop = img.crop(box).convert("RGB")
    arr = np.asarray(crop, dtype=np.float32) / 255.0
    if arr.size == 0:
        return 0.0, 0.0
    mx = arr.max(axis=2)
    mn = arr.min(axis=2)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0)
    gray = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    dx = np.abs(np.diff(gray, axis=1)).mean() if gray.shape[1] > 1 else 0.0
    dy = np.abs(np.diff(gray, axis=0)).mean() if gray.shape[0] > 1 else 0.0
    return float(sat.mean()), float((dx + dy) / 2)


def has_owned_badge(img: Image.Image, cx: float, cy: float) -> bool:
    """The caught/owned marker sits at the card's top-right corner.

    It is a cyan clock-like stamp. Looking for that mark is much more reliable
    than guessing from the silhouette, especially when a locked card is
    selected (gold border) as NO.61A was.
    """
    try:
        import cv2

        w, h = img.size
        box = (
            int(cx * w + 0.005 * w), int(cy * h - 0.065 * h),
            int(cx * w + 0.050 * w), int(cy * h - 0.010 * h),
        )
        crop = np.asarray(img.crop(box).convert("RGB"))
        if crop.size == 0:
            return False
        hsv = cv2.cvtColor(crop, cv2.COLOR_RGB2HSV)
        mask = (
            (hsv[:, :, 0] > 75) & (hsv[:, :, 0] < 115)
            & (hsv[:, :, 1] > 110) & (hsv[:, :, 2] > 120)
        )
        return int(mask.sum()) >= 40
    except Exception:
        return False


def is_locked_at(img: Image.Image, cx: float, cy: float) -> bool:
    if has_owned_badge(img, cx, cy):
        return False
    sat, edge = card_stats_at(img, cx, cy)
    # JP UI-scale cards (especially a selected silhouette) can have edge
    # density around 0.026. Unlocked art is still clearly above 0.05. The old
    # 0.022 threshold classified NO.61 / NO.61A as clickable.
    return sat < 0.18 and edge < 0.035


def label_crop_at(img: Image.Image, cx: float, cy: float) -> Image.Image:
    w, h = img.size
    box = (
        int(cx * w - 0.025 * w), int(cy * h - 0.066 * h),
        int(cx * w + 0.017 * w), int(cy * h - 0.030 * h),
    )
    return img.crop(box)


def cell_center(img: Image.Image, row: int, col: int) -> tuple[int, int]:
    w, h = img.size
    return int(GRID_X[col] * w), int(GRID_Y[row] * h)


def portrait_crop(img: Image.Image, row: int, col: int) -> Image.Image:
    w, h = img.size
    cx, cy = GRID_X[col] * w, GRID_Y[row] * h
    box = (
        int(cx - 0.034 * w),
        int(cy - 0.038 * h),
        int(cx + 0.034 * w),
        int(cy + 0.050 * h),
    )
    return img.crop(box)


def label_crop(img: Image.Image, row: int, col: int) -> Image.Image:
    w, h = img.size
    cx, cy = GRID_X[col] * w, GRID_Y[row] * h
    box = (
        int(cx - 0.025 * w),
        int(cy - 0.066 * h),
        int(cx + 0.017 * w),
        int(cy - 0.030 * h),
    )
    return img.crop(box)


def header_crop(img: Image.Image) -> Image.Image:
    return crop_ratio(img, HEADER_BOX)


def panel_crop(img: Image.Image) -> Image.Image:
    return crop_ratio(img, PANEL_BOX)


def banner_crop(img: Image.Image) -> Image.Image:
    """Use a tall lower-right band so the movable banner is always inside.

    The ecology-record block above the star-bond bar changes height, but the
    orange/green banner stays in the lower-right. A tighter band avoids the
    task card above it, which previously caused the OCR to pick level values.
    """
    return crop_ratio(img, (0.66, 0.66, 0.985, 0.900))


def detail_portrait_crop(img: Image.Image) -> Image.Image:
    return crop_ratio(img, DETAIL_PORTRAIT_BOX)


def prepare_label(img: Image.Image) -> Image.Image:
    img = img.convert("RGB")
    img = img.resize((img.width * 2, img.height * 2), Image.LANCZOS)
    return ImageOps.autocontrast(img, cutoff=1)


def prepare_header(img: Image.Image) -> Image.Image:
    return img.convert("RGB")


def compose_pet_ocr(header: Image.Image, banner: Image.Image) -> Image.Image:
    """One OCR image per pet: number/name above the star-bond banner.

    The white gutter is important; without it Windows OCR sometimes merges the
    header glyphs with the orange banner and misreads the number.
    """
    header = header.convert("RGB")
    banner = banner.convert("RGB")
    margin = max(16, int(max(header.width, banner.width) * 0.03))
    width = max(header.width, banner.width) + margin * 2
    height = header.height + banner.height + margin * 3
    canvas = Image.new("RGB", (width, height), "white")
    canvas.paste(header, (margin, margin))
    canvas.paste(banner, (margin, header.height + margin * 2))
    return canvas


def prepare_panel(img: Image.Image) -> Image.Image:
    return img.convert("RGB")


def grid_fingerprint(img: Image.Image) -> np.ndarray:
    crop = crop_ratio(img, (0.18, 0.24, 0.82, 0.77)).convert("L")
    return np.asarray(crop.resize((72, 44), Image.BILINEAR), dtype=np.float32)


def fingerprint_diff(a: np.ndarray, b: np.ndarray) -> float:
    if a.shape != b.shape:
        return 999.0
    return float(np.abs(a - b).mean())


def _font(size: int) -> ImageFont.ImageFont:
    for name in ("msjh.ttc", "msyh.ttc", "segoeui.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def make_overlay(img: Image.Image, info: ScreenInfo, predict_locked: bool = True) -> Image.Image:
    base = img.convert("RGBA")
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    w, h = base.size
    font = _font(max(12, int(w / 110)))

    if info.state == "grid":
        for row in range(3):
            for col in range(8):
                box = card_box(img, row, col)
                locked = predict_locked and is_locked_card(img, row, col)
                color = GRAY if locked else TEAL
                fill = (120, 135, 128, 18) if locked else (44, 156, 140, 20)
                draw.rounded_rectangle(box, radius=max(8, int(w / 240)), outline=color, width=max(2, int(w / 900)), fill=fill)
                cx, cy = cell_center(img, row, col)
                label = f"{row + 1}-{col + 1}"
                draw.text((cx - 16, cy - 10), label, fill=color, font=font)
        # next page arrow target
        nx, ny = GRID_NEXT
        r = max(16, int(w / 75))
        draw.ellipse((nx * w - r, ny * h - r, nx * w + r, ny * h + r), outline=GOLD, width=max(2, int(w / 900)))
        draw.text((nx * w - 8, ny * h - 12), ">", fill=GOLD, font=font)
    elif info.state == "detail":
        for box, color, label in (
            (HEADER_BOX, TEAL, "編號"),
            (BANNER_BOX, GOLD, "星結次數"),
        ):
            x1, y1, x2, y2 = box
            draw.rounded_rectangle((x1 * w, y1 * h, x2 * w, y2 * h), radius=max(8, int(w / 260)), outline=color, width=max(2, int(w / 900)))
            draw.text((x1 * w + 6, y1 * h - font.size - 4), label, fill=color, font=font)
        tx, ty = DETAIL_TOGGLE
        r = max(16, int(w / 85))
        draw.ellipse((tx * w - r, ty * h - r, tx * w + r, ty * h + r), outline=GOLD, width=max(2, int(w / 900)))
    return Image.alpha_composite(base, overlay).convert("RGB")


def save_portrait(img: Image.Image, row: int, col: int, target: Path, size: int = 220) -> Path:
    crop = portrait_crop(img, row, col)
    # Fit into a square while keeping the pixel-art pet centered.
    crop = ImageOps.fit(crop.convert("RGB"), (size, size), method=Image.LANCZOS, centering=(0.5, 0.55))
    target.parent.mkdir(parents=True, exist_ok=True)
    crop.save(target, "PNG")
    return target
