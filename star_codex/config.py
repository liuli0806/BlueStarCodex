from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

APP_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent.parent
)
DATA_DIR = APP_DIR / "data"
PORTRAIT_DIR = DATA_DIR / "portraits"
DEBUG_DIR = DATA_DIR / "debug"
DEMO_DIR = APP_DIR / "demo"

SETTINGS_PATH = DATA_DIR / "settings.json"
CODEX_PATH = DATA_DIR / "codex.json"
BACKUP_PATH = DATA_DIR / "codex.backup.json"

DEFAULT_SETTINGS: dict[str, Any] = {
    "game_process": "AzurPromilia.exe",
    "game_title_terms": ["藍色星原", "Azur Promilia", "星臨圖誌"],
    "window_title": "",
    "skip_locked": True,
    "skip_completed": True,
    "auto_next_page": True,
    "max_pages": 20,
    "state_timeout": 3.2,
    "click_settle": 0.12,
    "page_settle": 0.55,
    "ocr_language": "zh-Hant-HK",
    "fit_mode": "auto",
    "fast_mode": True,
    "turbo_mode": False,
    "save_debug_images": False,
    "grid_cols": 8,
    "grid_rows": 3,
}


def ensure_dirs() -> None:
    for path in (DATA_DIR, PORTRAIT_DIR, DEBUG_DIR):
        path.mkdir(parents=True, exist_ok=True)


def _read_json(path: Path, fallback: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback


def load_settings() -> dict[str, Any]:
    ensure_dirs()
    data = _read_json(SETTINGS_PATH, {})
    if not isinstance(data, dict):
        data = {}
    settings = dict(DEFAULT_SETTINGS)
    settings.update({k: v for k, v in data.items() if k in DEFAULT_SETTINGS})
    return settings


def save_settings(settings: dict[str, Any]) -> None:
    ensure_dirs()
    tmp = SETTINGS_PATH.with_suffix(".tmp")
    payload = {k: settings.get(k, v) for k, v in DEFAULT_SETTINGS.items()}
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, SETTINGS_PATH)


def resource_path(name: str) -> Path:
    """Return a bundled resource path, also working from a PyInstaller bundle."""
    base = Path(getattr(sys, "_MEIPASS", APP_DIR))
    return base / "assets" / name
