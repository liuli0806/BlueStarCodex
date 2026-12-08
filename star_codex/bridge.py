"""Small, dependency-free bridge between BlueStarCodex and APbetterMap.

The two programs do not import each other. They coordinate through two JSON
files in the per-user local app data folder:

- ``scan_active.json``: a lease written while a star-bond scan is running.
- ``star_progress.json``: completed pets, used by APbetterMap's kibo filter.
"""
from __future__ import annotations

import json
import os
import re
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .config import DATA_DIR
from .models import PetRecord, now_iso

# Integrated builds share the map progress through the application's data
# directory (writable beside the EXE). A caller can still point this elsewhere
# with BLUESTAR_BRIDGE_DIR for portable/external APbetterMap use.
BRIDGE_DIR = Path(os.environ.get("BLUESTAR_BRIDGE_DIR") or DATA_DIR)
SCAN_FILE = BRIDGE_DIR / "scan_active.json"
PROGRESS_FILE = BRIDGE_DIR / "star_progress.json"


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        # A missing bridge must never break scanning.
        pass


def begin_scan(pid: int | None = None) -> None:
    _atomic_json(
        SCAN_FILE,
        {
            "pid": int(pid or os.getpid()),
            "started_at": now_iso(),
            "started_at_epoch": time.time(),
        },
    )


def end_scan() -> None:
    try:
        SCAN_FILE.unlink(missing_ok=True)
    except OSError:
        pass


@contextmanager
def scan_lease() -> Iterator[None]:
    begin_scan()
    try:
        yield
    finally:
        end_scan()


def is_scan_active(max_age_seconds: int = 30 * 60) -> bool:
    """Read-side helper; APbetterMap checks the same contract."""
    try:
        payload = json.loads(SCAN_FILE.read_text(encoding="utf-8"))
        started = float(payload.get("started_at_epoch") or 0)
        if started and time.time() - started > max_age_seconds:
            return False
        pid = int(payload.get("pid") or 0)
        if pid and pid != os.getpid() and not _pid_alive(pid):
            return False
        return True
    except (OSError, ValueError, TypeError):
        return False


def _pid_alive(pid: int) -> bool:
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return True


def is_completed(pet: PetRecord) -> bool:
    return bool(pet.claimed) or (pet.remaining is not None and pet.remaining <= 0)


def normalize_name(name: str) -> str:
    text = (name or "").strip().casefold()
    text = re.sub(r"[\s\u3000·・:：,，.。()（）\[\]【】\-—_/]+", "", text)
    return text


def to_simplified(name: str) -> str:
    try:
        from opencc import OpenCC

        global _T2S
        try:
            _T2S
        except NameError:
            _T2S = OpenCC("t2s")
        return _T2S.convert(name)
    except Exception:
        return name


def completed_pets(pets: list[PetRecord] | dict[str, PetRecord]) -> list[PetRecord]:
    values = pets.values() if isinstance(pets, dict) else pets
    return [pet for pet in values if is_completed(pet)]


def export_progress(store: Any) -> dict[str, Any]:
    """Write both the caught roster and the star-bond-completed subset.

    The map needs to distinguish "not caught yet" from "caught but star bond
    still has rewards". The old bridge exported only the latter, so the map
    could not reflect the codex scan accurately.
    """
    all_pets = sorted(
        getattr(store, "pets", {}).values(), key=lambda p: (p.number or "")
    )
    pets = completed_pets(all_pets)
    caught = [
        {
            "number": pet.number,
            "name": pet.name,
            "remaining": pet.remaining,
            "claimed": bool(pet.claimed),
        }
        for pet in all_pets
    ]
    completed = [
        {"number": pet.number, "name": pet.name}
        for pet in pets
    ]
    caught_names = [pet.name for pet in all_pets if pet.name.strip()]
    completed_names = [pet.name for pet in pets if pet.name.strip()]
    caught_simplified = [to_simplified(name) for name in caught_names]
    completed_simplified = [to_simplified(name) for name in completed_names]
    payload = {
        "version": 2,
        "updated_at": now_iso(),
        "caught": caught,
        "caught_names": caught_names,
        "caught_simplified": caught_simplified,
        "caught_normalized": sorted(
            {normalize_name(name) for name in caught_names}
            | {normalize_name(name) for name in caught_simplified}
        ),
        "completed": completed,
        "completed_names": completed_names,
        "completed_simplified": completed_simplified,
        "completed_normalized": sorted(
            {normalize_name(name) for name in completed_names}
            | {normalize_name(name) for name in completed_simplified}
        ),
    }
    _atomic_json(PROGRESS_FILE, payload)
    try:
        from . import history
        history.record(store)
    except Exception:
        # History must never block the progress bridge or map filter.
        pass
    return payload
