from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from PIL import Image

from .config import APP_DIR
from .models import TaskProgress

OCR_SCRIPT = APP_DIR / "ocr_json.ps1"
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class OcrError(RuntimeError):
    pass


@dataclass
class OcrLine:
    text: str
    y: float = 0.0
    x: float = 0.0


def _powershell() -> str:
    exe = shutil.which("powershell.exe") or shutil.which("powershell")
    if not exe:
        system_root = os.environ.get("SystemRoot", r"C:\Windows")
        candidate = Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        if candidate.exists():
            return str(candidate)
        raise OcrError("找不到 Windows PowerShell，無法使用內建 OCR。")
    return exe


def ocr_images(images: Iterable[Image.Image], names: Iterable[str], language: str = "zh-Hant-HK") -> dict[str, list[OcrLine]]:
    """Run Windows.Media.Ocr on a batch of images.

    The WinRT file API can only access known locations, so images are written to
    the system temp directory and passed to a small PowerShell helper.
    """
    images = list(images)
    names = list(names)
    if len(images) != len(names):
        raise ValueError("images and names must have the same length")
    if not images:
        return {}
    if not OCR_SCRIPT.exists():
        raise OcrError(f"缺少 OCR 腳本：{OCR_SCRIPT}")

    # Use a plain mkdir (not mkdtemp): some Windows sandboxes deny writes to
    # directories created with mkdtemp's restrictive mode.
    temp_dir = Path(tempfile.gettempdir()) / f"starcodex_ocr_{os.getpid()}_{uuid.uuid4().hex[:8]}"
    temp_dir.mkdir(parents=True, exist_ok=False)
    try:
        paths: list[str] = []
        safe_names: list[str] = []
        for index, (img, name) in enumerate(zip(images, names)):
            clean = re.sub(r"[^0-9A-Za-z_.-]+", "_", name)[:60] or f"image_{index}"
            filename = f"{index:02d}_{clean}.png"
            path = temp_dir / filename
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            img.save(path, "PNG", optimize=False)
            paths.append(str(path))
            safe_names.append(filename)

        path_file = temp_dir / "paths.json"
        path_file.write_text(json.dumps(paths, ensure_ascii=False), encoding="utf-8")
        cmd = [
            _powershell(),
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(OCR_SCRIPT),
            "-PathFile",
            str(path_file),
            "-Language",
            language or "zh-Hant-HK",
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            creationflags=CREATE_NO_WINDOW,
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            raise OcrError(f"Windows OCR 失敗：{detail[-800:]}")
        raw = proc.stdout.strip()
        if not raw:
            raise OcrError("Windows OCR 沒有回傳結果。")
        try:
            payload = json.loads(raw)
        except ValueError as exc:
            raise OcrError(f"OCR 結果格式錯誤：{raw[:400]}") from exc
        if isinstance(payload, dict):
            payload = [payload]

        result: dict[str, list[OcrLine]] = {}
        for item in payload:
            file_name = str(item.get("file", ""))
            lines = []
            for line in item.get("lines", []):
                text = str(line.get("text", ""))
                words = line.get("words") or []
                y = min((float(w.get("y", 0)) for w in words), default=0.0)
                x = min((float(w.get("x", 0)) for w in words), default=0.0)
                lines.append(OcrLine(text=text, y=y, x=x))
            result[file_name] = lines

        # Translate filenames back to caller-provided names in order.
        ordered: dict[str, list[OcrLine]] = {}
        for safe_name, original in zip(safe_names, names):
            ordered[original] = result.get(safe_name, [])
        return ordered
    except subprocess.TimeoutExpired as exc:
        raise OcrError("Windows OCR 逾時，請稍後再試。") from exc
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("／", "/").replace("·", "·").replace("：", ":")
    text = re.sub(r"\s+", "", text)
    text = text.replace("，", ",").replace("。", ".")
    return text


def all_text(lines: Iterable[OcrLine]) -> str:
    return "\n".join(line.text for line in lines)


_DIGIT_FIX = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "L": "1", "|": "1", "丨": "1"})


def _to_int(raw: str) -> int | None:
    fixed = raw.translate(_DIGIT_FIX)
    if not fixed.isdigit():
        return None
    value = int(fixed)
    if value <= 0 or value > 999:
        return None
    return value


def parse_number(text: str) -> str:
    """Extract a codex number such as 1, 10, 11A or 12A from OCR text."""
    t = normalize(text)
    if not t:
        return ""
    patterns = [
        r"N[O0][.,:;·]*([0-9OIL|丨]{1,3})(?![0-9])([A-C])?",
        r"N[O0][^0-9]{0,3}([0-9]{1,3})(?![0-9])([A-C])?",
        r"(?:^|[^0-9])([0-9]{1,3})(?![0-9])([A-C])?(?=[\u4e00-\u9fff]|$)",
    ]
    for index, pattern in enumerate(patterns):
        for match in re.finditer(pattern, t, flags=re.IGNORECASE):
            raw = match.group(1)
            # Reject obvious name fragments and 3-digit garbage in fallback mode.
            value = _to_int(raw)
            if value is None:
                continue
            if index == 2 and value <= 0:
                continue
            suffix = (match.group(2) or "").upper()
            if suffix and suffix not in {"A", "B", "C"}:
                suffix = ""
            if raw and raw[-1] in "IL|" and suffix:
                # e.g. "No. 10 IB": OCR confused the name initial with a digit.
                trimmed = raw[:-1]
                if trimmed:
                    raw = trimmed
                    value = _to_int(raw)
                    if value is None:
                        continue
                suffix = ""
            if suffix and match.start(2) >= 0:
                after = t[match.end(2): match.end(2) + 1]
                if after.isdigit():
                    suffix = ""
            return f"{value}{suffix}"
    return ""


def parse_name(text: str, number: str = "") -> str:
    t = normalize(text)
    if not t:
        return ""
    if number:
        digits = re.match(r"(\d+)([A-C]?)", number)
        if digits:
            raw = digits.group(1)
            # Remove the leading codex marker, then the numeric id.
            t = re.sub(r"N[O0][.,:;·]*", "", t, count=1, flags=re.IGNORECASE)
            if t.startswith(raw):
                t = t[len(raw):]
            suffix = digits.group(2)
            if suffix and t.startswith(suffix):
                t = t[1:]
    t = t.lstrip(".,:;·-_|/\\()[] ")
    # The name is the first run of CJK/kana characters. Allow a middle dot.
    match = re.search(r"[\u3400-\u9fff\u3040-\u30ff][\u3400-\u9fff\u3040-\u30ff·・]{0,12}", t)
    if not match:
        return ""
    name = match.group(0).strip("·・")
    if name in {"星臨圖誌", "圖鑑選擇", "訊息", "樓息地", "星結", "輸出", "輔助"}:
        return ""
    return name


def parse_remaining(text: str) -> tuple[int | None, bool]:
    """Return (remaining_count, claimed_all) from the bottom starbond banner."""
    t = normalize(text)
    if not t:
        return None, False
    if re.search(
        r"(?:星結)?獎勵已全部領取完畢|已全部領取完畢|全部領取完畢"
        r"|(?:星絆|星結|スターリンク)?(?:報酬|ボーナス)?(?:は|を)?\s*すべて"
        r"[^。]{0,16}(?:受け取り|受取|受廿取|受)[^。]{0,10}(?:ました|済み|完了)"
        r"|報酬[^。]{0,14}(?:受|取)[^。]{0,10}(?:ました|済み|完了)"
        r"|受取済み|受け取り済み",
        t,
    ):
        return 0, True
    # Japanese OCR often garbles the green completion sentence into
    # "報酬 受 ... 取 ..." without the final ました. It is still clearly a
    # completion banner, and must not fall through to task numbers such as
    # "3回発動".
    if "報酬" in t and ("受" in t or "取" in t) and "残" not in t:
        return 0, True
    for pattern in (
        r"(?:還|尚|仍)?可獲得([0-9O]{1,2})(?:次數|次)(?:獎勵)?",
        r"([0-9O]{1,2})次數獎勵",
        r"残[^0-9]{0,6}([0-9O]{1,2})回",
        r"(?:残り|のこり)(?:あと)?([0-9O]{1,2})回",
        r"(?:あと|残り)([0-9O]{1,2})回",
        r"([0-9O]{1,2})回(?:残り|あと)",
        r"残り(?:回数)?[：:]?([0-9O]{1,2})",
    ):
        m = re.search(pattern, t)
        if m:
            value = _to_int(m.group(1))
            if value is not None:
                return value, False
    return None, False


_PROGRESS_RE = re.compile(r"(\d{1,3})[／/|lI](\d{1,3})")
_TASK_HINT_RE = re.compile(r"累計|將|提升|完成|達到|蒐集|收集|擊敗|使用|等級|潛能|技能|六維")


def extract_banner(lines: Iterable[OcrLine]) -> str:
    """Pick only the bottom starbond banner out of the whole right panel."""
    picked: list[str] = []
    for line in lines:
        text = normalize(line.text)
        if ("星結" in text or "次數" in text or "領取完畢" in text
                or "星絆" in text or "残" in text or "受取" in text
                or "報酬" in text or "すべて" in text or "スターリンク" in text):
            picked.append(text)
    return " · ".join(picked)[:180]


def parse_tasks(lines: Iterable[OcrLine]) -> list[TaskProgress]:
    items = [(line.text.strip(), float(line.y or 0)) for line in lines if line.text.strip()]
    if not items:
        return []
    items.sort(key=lambda pair: pair[1])

    task_candidates: list[tuple[str, float]] = []
    progress_candidates: list[tuple[int, int, float, str]] = []
    for text, y in items:
        clean = normalize(text)
        if not clean:
            continue
        m = _PROGRESS_RE.search(clean)
        if m:
            try:
                current, target = int(m.group(1)), int(m.group(2))
            except ValueError:
                continue
            if target > 0:
                progress_candidates.append((current, target, y, text))
            continue
        if _TASK_HINT_RE.search(clean) and not re.search(r"可獲得|XP|獎勵|下一等級", clean):
            task_candidates.append((text, y))

    result: list[TaskProgress] = []
    used_tasks: set[int] = set()
    for current, target, py, _raw in progress_candidates:
        best_index = -1
        best_distance = 1e9
        for i, (_text, ty) in enumerate(task_candidates):
            if i in used_tasks:
                continue
            distance = py - ty
            if 0 <= distance < 130 and distance < best_distance:
                best_index = i
                best_distance = distance
        if best_index >= 0:
            used_tasks.add(best_index)
            text = task_candidates[best_index][0]
            result.append(TaskProgress(text=text, current=current, target=target))
        else:
            result.append(TaskProgress(text="", current=current, target=target))
    return result[:4]
