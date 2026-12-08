"""Persistent capture-progress history derived from codex updates."""
from __future__ import annotations

import json
from typing import Any

from .config import DATA_DIR
from .models import now_iso

HISTORY_PATH = DATA_DIR / "catch_history.json"
MAX_EVENTS = 500


def _load() -> dict[str, Any]:
    try:
        raw = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def _snapshot(store: Any) -> dict[str, dict[str, Any]]:
    result = {}
    for number, pet in getattr(store, "pets", {}).items():
        remaining = getattr(pet, "remaining", None)
        result[str(number)] = {
            "name": getattr(pet, "name", ""),
            "remaining": remaining,
            "claimed": bool(getattr(pet, "claimed", False)),
        }
    return result


def record(store: Any) -> None:
    """Append one event when a pet's remaining count decreases or completes."""
    raw = _load()
    previous = raw.get("snapshot") if isinstance(raw.get("snapshot"), dict) else {}
    current = _snapshot(store)
    events = raw.get("events") if isinstance(raw.get("events"), list) else []
    changed = []
    for number, item in current.items():
        old = previous.get(number)
        if not isinstance(old, dict):
            continue
        before = old.get("remaining")
        after = item.get("remaining")
        completed_before = bool(old.get("claimed")) or (isinstance(before, int) and before <= 0)
        completed_after = bool(item.get("claimed")) or (isinstance(after, int) and after <= 0)
        if isinstance(before, int) and isinstance(after, int) and after < before:
            changed.append({
                "time": now_iso(),
                "number": number,
                "name": item.get("name", ""),
                "before": before,
                "after": after,
                "completed": completed_after and not completed_before,
            })
        elif completed_after and not completed_before:
            changed.append({
                "time": now_iso(),
                "number": number,
                "name": item.get("name", ""),
                "before": before,
                "after": after,
                "completed": True,
            })
    if changed:
        events.extend(changed)
        events = events[-MAX_EVENTS:]
    payload = {
        "version": 1,
        "updated_at": now_iso(),
        "snapshot": current,
        "events": events,
    }
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def recent(limit: int = 100) -> list[dict[str, Any]]:
    raw = _load()
    events = raw.get("events")
    if not isinstance(events, list):
        return []
    return [event for event in events[-limit:] if isinstance(event, dict)]
