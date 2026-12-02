from __future__ import annotations

import csv
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Iterable

from .config import BACKUP_PATH, CODEX_PATH, DATA_DIR, ensure_dirs
from .models import PetRecord, now_iso


def number_sort_key(number: str) -> tuple[int, str, str]:
    m = re.match(r"^(\d+)(.*)$", number.strip())
    if not m:
        return (9999, number, number)
    return (int(m.group(1)), m.group(2).upper(), number)


class CodexStore:
    def __init__(self, path: Path = CODEX_PATH, data_dir: Path | None = None) -> None:
        self.path = path
        self._data_dir = data_dir or DATA_DIR
        self.updated_at = ""
        self.source = "real"
        self.pets: dict[str, PetRecord] = {}
        self.load()

    def load(self) -> None:
        ensure_dirs()
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            backup = self.path.with_suffix(".backup.json")
            if backup.exists():
                try:
                    data = json.loads(backup.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    return
            else:
                return
        if not isinstance(data, dict):
            return
        self.updated_at = str(data.get("updated_at", ""))
        self.source = str(data.get("source", "real"))
        raw_pets = data.get("pets", {})
        if isinstance(raw_pets, dict):
            for key, item in raw_pets.items():
                if not isinstance(item, dict):
                    continue
                record = PetRecord.from_dict(item)
                if record.number:
                    self.pets[record.number] = record
                elif key:
                    record.number = str(key)
                    self.pets[record.number] = record

    def save(self, *, touch: bool = True) -> None:
        ensure_dirs()
        if self.path.exists():
            try:
                BACKUP_PATH.write_bytes(self.path.read_bytes())
            except OSError:
                pass
        if touch:
            self.updated_at = now_iso()
        payload = {
            "version": 1,
            "updated_at": self.updated_at,
            "source": self.source,
            "pets": {p.number: p.to_dict() for p in self.sorted_pets()},
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def sorted_pets(self) -> list[PetRecord]:
        return sorted(self.pets.values(), key=lambda p: number_sort_key(p.number))

    def get(self, number: str) -> PetRecord | None:
        return self.pets.get(number)

    def merge(self, record: PetRecord) -> PetRecord:
        if not record.number:
            raise ValueError("record number is required")
        old = self.pets.get(record.number)
        if old is None:
            if not record.updated_at:
                record.updated_at = now_iso()
            self.pets[record.number] = record
            return record

        # Never erase a known/manual result with a failed OCR attempt.
        if record.remaining is None and old.remaining is not None:
            record.remaining = old.remaining
            record.claimed = old.claimed
            if not record.raw_banner:
                record.raw_banner = old.raw_banner
        if old.source == "manual":
            # The user's correction remains the source of truth; a later OCR
            # miss may not turn it back into an unknown value.
            record.source = "manual"
            record.note = old.note or "手動更新"
            record.page = record.page or old.page
            record.slot = record.slot or old.slot
        if not record.name or (old.name and len(old.name) > len(record.name)):
            record.name = old.name or record.name
        if not record.tasks and old.tasks:
            record.tasks = old.tasks
        if not record.portrait:
            record.portrait = old.portrait
        if not record.note:
            record.note = old.note
        if record.page <= 0 and old.page > 0:
            record.page = old.page
        if record.slot <= 0 and old.slot > 0:
            record.slot = old.slot
        record.updated_at = record.updated_at or now_iso()
        self.pets[record.number] = record
        return record

    def remove_numbers(self, numbers: Iterable[str]) -> list[PetRecord]:
        removed: list[PetRecord] = []
        for number in numbers:
            pet = self.pets.pop(str(number), None)
            if pet is not None:
                removed.append(pet)
        if removed:
            self.save()
        return removed

    def remove_slots(self, page: int, slots: Iterable[int]) -> list[PetRecord]:
        """Remove stale records for slots that the latest scan proved locked."""
        wanted = set(int(s) for s in slots)
        removed: list[PetRecord] = []
        for number, pet in list(self.pets.items()):
            if pet.page == page and pet.slot in wanted:
                removed.append(pet)
                del self.pets[number]
        if removed:
            self.save()
        return removed

    def merge_many(self, records: Iterable[PetRecord]) -> list[PetRecord]:
        merged = [self.merge(r) for r in records]
        self.save()
        return merged

    def clear(self) -> None:
        self.pets.clear()
        self.updated_at = ""
        self.source = "real"
        self.save(touch=False)

    def stats(self) -> dict[str, int]:
        total = len(self.pets)
        todo = sum(1 for p in self.pets.values() if p.remaining is not None and p.remaining > 0)
        done = sum(1 for p in self.pets.values() if p.remaining is not None and p.remaining <= 0)
        unknown = total - todo - done
        remaining_total = sum(p.remaining or 0 for p in self.pets.values())
        return {
            "total": total,
            "todo": todo,
            "done": done,
            "unknown": unknown,
            "remaining_total": remaining_total,
        }

    def export_csv(self, target: Path) -> None:
        with target.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["編號", "名稱", "剩餘星結次數", "狀態", "生態紀錄", "頁", "格", "最後掃描", "原始橫幅"])
            for pet in self.sorted_pets():
                tasks = " / ".join(f"{t.text} {t.label}".strip() for t in pet.tasks)
                writer.writerow([
                    pet.number,
                    pet.name,
                    "" if pet.remaining is None else pet.remaining,
                    pet.status_text,
                    tasks,
                    pet.page,
                    pet.slot,
                    pet.updated_at,
                    pet.raw_banner,
                ])

    def last_page(self) -> int:
        pages = [p.page for p in self.pets.values() if p.page > 0]
        return max(pages) if pages else 1

    @property
    def data_dir(self) -> Path:
        return self._data_dir
