"""Append-only audit log. Every stage, tool call and agent decision is recorded
so engineers can review exactly what the AI did (and replay it)."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Callable


class EventLog:
    def __init__(self, path: Path | None = None):
        self.path = path
        self._lock = threading.Lock()
        self._subscribers: list[Callable[[dict], None]] = []
        self.events: list[dict] = []
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)

    def subscribe(self, fn: Callable[[dict], None]) -> None:
        self._subscribers.append(fn)

    def emit(self, kind: str, **data: Any) -> dict:
        ev = {"ts": round(time.time(), 3), "kind": kind, **data}
        with self._lock:
            self.events.append(ev)
            if self.path:
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(ev, ensure_ascii=False, default=str) + "\n")
        for s in list(self._subscribers):
            try:
                s(ev)
            except Exception:  # subscribers must never break the pipeline
                pass
        return ev
