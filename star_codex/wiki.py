from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import APP_DIR

WIKI_PATH = APP_DIR / "assets" / "pets.json"


def normalize_number(number: str) -> str:
    value = str(number or "").strip().upper()
    match = re.match(r"^0*(\d+)([A-Z]*)$", value)
    if match:
        return f"{int(match.group(1))}{match.group(2)}"
    return value


@dataclass
class WikiPet:
    number: str
    name: str = ""
    name_simplified: str = ""
    pet_id: str = ""
    image: str = ""
    icon: str = ""
    wiki_url: str = ""
    map_url: str = ""
    regions: list[str] = field(default_factory=list)
    locations: list[dict[str, Any]] = field(default_factory=list)
    capture_count: int = 0
    element: str = ""
    role: str = ""
    stage: str = ""
    work: str = ""

    @property
    def image_path(self) -> Path | None:
        if not self.image:
            return None
        path = APP_DIR / "assets" / self.image
        return path if path.exists() else None

    @property
    def icon_path(self) -> Path | None:
        if not self.icon:
            return None
        path = APP_DIR / "assets" / self.icon
        return path if path.exists() else None

    @property
    def portrait_path(self) -> Path | None:
        return self.icon_path or self.image_path

    @property
    def has_map(self) -> bool:
        return bool(self.locations and any(loc.get("map_url") for loc in self.locations))

    @property
    def region_text(self) -> str:
        return "、".join(self.regions) if self.regions else ""

    @property
    def meta_text(self) -> str:
        bits = [self.element, self.role, self.stage]
        return " · ".join(bit for bit in bits if bit)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "WikiPet":
        return cls(
            number=normalize_number(str(data.get("number", ""))),
            name=str(data.get("name", "")),
            name_simplified=str(data.get("name_simplified", "")),
            pet_id=str(data.get("id", "")),
            image=str(data.get("image", "")),
            icon=str(data.get("icon", "")),
            wiki_url=str(data.get("wiki_url", "")),
            map_url=str(data.get("map_url", "")),
            regions=[str(x) for x in data.get("regions", []) if x],
            locations=[x for x in data.get("locations", []) if isinstance(x, dict)],
            capture_count=int(data.get("capture_count", 0) or 0),
            element=str(data.get("element", "")),
            role=str(data.get("role", "")),
            stage=str(data.get("stage", "")),
            work=str(data.get("work", "")),
        )


class WikiLibrary:
    def __init__(self, path: Path = WIKI_PATH) -> None:
        self.path = path
        self.source = ""
        self.data_version = ""
        self.fetched_at = ""
        self.pets: dict[str, WikiPet] = {}
        self._load()

    def reload(self) -> None:
        self.pets.clear()
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        self.source = str(raw.get("source", ""))
        self.data_version = str(raw.get("data_version", ""))
        self.fetched_at = str(raw.get("fetched_at", ""))
        for key, item in (raw.get("pets") or {}).items():
            if not isinstance(item, dict):
                continue
            pet = WikiPet.from_dict(item)
            normalized = normalize_number(pet.number or str(key))
            if normalized:
                self.pets[normalized] = pet

    def get(self, number: str) -> WikiPet | None:
        return self.pets.get(normalize_number(number))

    def name(self, number: str) -> str:
        pet = self.get(number)
        return pet.name if pet else ""

    def image_path(self, number: str) -> Path | None:
        pet = self.get(number)
        return pet.image_path if pet else None

    def portrait_path(self, number: str) -> Path | None:
        pet = self.get(number)
        return pet.portrait_path if pet else None

    def map_url(self, number: str) -> str:
        pet = self.get(number)
        return pet.map_url if pet else ""

    def ordered_numbers(self) -> tuple[str, ...]:
        if not hasattr(self, "_ordered"):
            from .store import number_sort_key

            self._ordered = tuple(
                pet.number for pet in sorted(self.pets.values(), key=lambda p: number_sort_key(p.number))
            )
        return self._ordered

    def __len__(self) -> int:
        return len(self.pets)
