"""Read BlueStarCodex's completed-pet bridge file.

BlueStarCodex writes ``%LOCALAPPDATA%\\BlueStarCodex\\star_progress.json``
whenever its codex data changes. APbetterMap only needs the normalized names
to hide completed ``kibo`` pins; other POI categories are never touched.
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


class StarProgress:
    def __init__(self) -> None:
        self._mtime = None
        self._names: set[str] = set()
        self.available = False
        self.refresh()

    def refresh(self) -> None:
        try:
            mtime = BRIDGE.stat().st_mtime_ns
        except OSError:
            self.available = False
            self._names = set()
            return
        if mtime == self._mtime:
            return
        self._mtime = mtime
        try:
            payload = json.loads(BRIDGE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        names = payload.get("completed_normalized")
        if not isinstance(names, list):
            names = [normalize_name(str(name)) for name in payload.get("completed_names", [])]
        self._names = {str(name) for name in names if name}
        self.available = True

    def is_completed(self, name: str) -> bool:
        self.refresh()
        return normalize_name(name) in self._names
