"""Read BlueStarCodex's caught/completed pet bridge file.

BlueStarCodex writes ``star_progress.json`` beside its data whenever the
codex changes. APbetterMap uses the caught roster for the "uncaught only"
filter and for the portrait pin state; ``completed`` remains the subset whose
star-bond rewards are finished. Other POI categories are never touched.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

BRIDGE = (
    Path(os.environ.get("BLUESTAR_BRIDGE_DIR"))
    / "star_progress.json"
    if os.environ.get("BLUESTAR_BRIDGE_DIR")
    else Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "BlueStarCodex" / "star_progress.json"
)


def normalize_name(name: str) -> str:
    text = (name or "").strip().casefold()
    return re.sub(r"[\s\u3000·・:：,，.。()（）\[\]【】\-—_/]+", "", text)


def _parts(name: str) -> list[str]:
    return [part for part in re.split(r"[、，,/／]+", name or "") if part.strip()]


def _normalized_names(payload: dict, key: str, fallback: str) -> set[str]:
    values = payload.get(key)
    if not isinstance(values, list):
        values = [normalize_name(str(name)) for name in payload.get(fallback, [])]
    return {str(value) for value in values if value}


class StarProgress:
    def __init__(self) -> None:
        self._mtime = None
        self._caught: set[str] = set()
        self._completed: set[str] = set()
        self.available = False
        self.refresh()

    def refresh(self) -> None:
        try:
            mtime = BRIDGE.stat().st_mtime_ns
        except OSError:
            self.available = False
            self._caught = set()
            self._completed = set()
            return
        if mtime == self._mtime:
            return
        self._mtime = mtime
        try:
            payload = json.loads(BRIDGE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        self._completed = _normalized_names(payload, "completed_normalized", "completed_names")
        self._caught = _normalized_names(payload, "caught_normalized", "caught_names")
        if not self._caught:
            # Backward compatibility with the old bridge: at least the
            # star-completed subset was caught.
            self._caught = set(self._completed)
        self.available = True

    def reload(self) -> None:
        self._mtime = None
        self.refresh()

    def _matches(self, names: set[str], name: str) -> bool:
        self.refresh()
        return any(normalize_name(part) in names for part in _parts(name))

    def is_caught(self, name: str) -> bool:
        return self._matches(self._caught, name)

    def is_completed(self, name: str) -> bool:
        return self._matches(self._completed, name)

    @property
    def caught_count(self) -> int:
        self.refresh()
        return len(self._caught)
