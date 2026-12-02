from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def pretty_time(iso_text: str) -> str:
    if not iso_text:
        return "尚未掃描"
    try:
        dt = datetime.fromisoformat(iso_text)
    except ValueError:
        return iso_text
    today = datetime.now().astimezone().date()
    if dt.date() == today:
        return dt.strftime("今天 %H:%M")
    return dt.strftime("%m/%d %H:%M")


@dataclass
class TaskProgress:
    text: str = ""
    current: int | None = None
    target: int | None = None

    @property
    def label(self) -> str:
        if self.current is not None and self.target is not None:
            return f"{self.current}/{self.target}"
        return "—"

    @property
    def ratio(self) -> float:
        if self.current is None or not self.target:
            return 0.0
        return max(0.0, min(1.0, self.current / self.target))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TaskProgress":
        return cls(
            text=str(data.get("text", "")),
            current=int(data["current"]) if data.get("current") is not None else None,
            target=int(data["target"]) if data.get("target") is not None else None,
        )


@dataclass
class PetRecord:
    number: str
    name: str = ""
    remaining: int | None = None
    claimed: bool = False
    tasks: list[TaskProgress] = field(default_factory=list)
    raw_banner: str = ""
    page: int = 0
    slot: int = 0
    portrait: str = ""
    updated_at: str = ""
    note: str = ""
    source: str = "auto"

    @property
    def display_name(self) -> str:
        return self.name.strip() or "未命名星寵"

    @property
    def number_label(self) -> str:
        return f"NO.{self.number}"

    @property
    def is_uncaught(self) -> bool:
        return self.source == "wiki"

    @property
    def status_key(self) -> str:
        if self.is_uncaught:
            return "uncaught"
        if self.remaining is None:
            return "unknown"
        if self.remaining <= 0:
            return "done"
        return "todo"

    @property
    def status_text(self) -> str:
        return {
            "uncaught": "未捕捉",
            "unknown": "未讀取",
            "done": "已領完",
            "todo": "待完成",
        }[self.status_key]

    @property
    def remaining_text(self) -> str:
        if self.remaining is None:
            return "—"
        if self.remaining <= 0:
            return "0"
        return str(self.remaining)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["tasks"] = [t.to_dict() for t in self.tasks]
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PetRecord":
        tasks = [TaskProgress.from_dict(t) for t in data.get("tasks", []) if isinstance(t, dict)]
        return cls(
            number=str(data.get("number", "")),
            name=str(data.get("name", "")),
            remaining=int(data["remaining"]) if data.get("remaining") is not None else None,
            claimed=bool(data.get("claimed", False)),
            tasks=tasks,
            raw_banner=str(data.get("raw_banner", "")),
            page=int(data.get("page", 0) or 0),
            slot=int(data.get("slot", 0) or 0),
            portrait=str(data.get("portrait", "")),
            updated_at=str(data.get("updated_at", "")),
            note=str(data.get("note", "")),
            source=str(data.get("source", "auto")),
        )


@dataclass
class ScanPageResult:
    page: int
    pets: list[PetRecord] = field(default_factory=list)
    skipped_locked: int = 0
    errors: list[str] = field(default_factory=list)
    page_changed: bool = False
