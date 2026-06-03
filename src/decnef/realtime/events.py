from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class EventWindow:
    event_type: str
    start_volume: int
    end_volume: int
    trial: str | None = None

    def contains(self, volume_idx: int) -> bool:
        return self.start_volume <= volume_idx <= self.end_volume


@dataclass(frozen=True)
class EventSchedule:
    windows: tuple[EventWindow, ...]
    source: Path | None = None

    @classmethod
    def from_path(cls, path: Path) -> "EventSchedule":
        path = Path(path)
        suffix = path.suffix.lower()
        if suffix == ".csv":
            return cls.from_csv(path)
        if suffix == ".json":
            return cls.from_json(path)
        raise ValueError(f"Unsupported event schedule format: {path}")

    @classmethod
    def from_csv(cls, path: Path) -> "EventSchedule":
        windows: list[EventWindow] = []
        with Path(path).open(newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                windows.append(_window_from_mapping(row))
        return cls(tuple(sorted(windows, key=lambda item: item.start_volume)), Path(path))

    @classmethod
    def from_json(cls, path: Path) -> "EventSchedule":
        with Path(path).open("r", encoding="utf-8") as f:
            payload = json.load(f)
        rows = payload.get("events", payload) if isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            raise ValueError("JSON event schedule must be a list or contain an events list")
        windows = [_window_from_mapping(row) for row in rows]
        return cls(tuple(sorted(windows, key=lambda item: item.start_volume)), Path(path))

    def event_for_volume(self, volume_idx: int) -> EventWindow | None:
        for window in self.windows:
            if window.contains(volume_idx):
                return window
        return None

    def event_type_for_volume(self, volume_idx: int) -> str | None:
        window = self.event_for_volume(volume_idx)
        return window.event_type if window is not None else None


def _window_from_mapping(row: dict[str, Any]) -> EventWindow:
    event_type = _first_nonempty(row, "event_type", "stage", "label", "condition")
    if event_type is None:
        raise ValueError("Event schedule rows require event_type, stage, label, or condition")
    start = _first_nonempty(row, "start_volume", "start_tr", "start")
    end = _first_nonempty(row, "end_volume", "end_tr", "end")
    if start is None or end is None:
        raise ValueError("Event schedule rows require start/end volume columns")
    return EventWindow(
        event_type=str(event_type),
        start_volume=int(start),
        end_volume=int(end),
        trial=_optional_str(_first_nonempty(row, "trial", "trial_id")),
    )


def _first_nonempty(row: dict[str, Any], *names: str) -> Any | None:
    for name in names:
        value = row.get(name)
        if value not in (None, ""):
            return value
    return None


def _optional_str(value: Any | None) -> str | None:
    return None if value in (None, "") else str(value)
