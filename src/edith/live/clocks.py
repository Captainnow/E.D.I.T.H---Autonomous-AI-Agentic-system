"""Six-clock per-action telemetry adapted from Freefall (MIT).

Measures every stage of an action in milliseconds:

    observation   frame captured -> request sent
    transport     request sent -> response headers received
    inference     response headers -> first token of command
    dispatch      command complete -> OS event posted (includes safety gate)
    app_response  event posted -> first changed frame after it
    feedback      changed frame -> next planner request that includes it

Plus ``line`` (first token -> line complete) and ``total`` (frame -> dispatch).
"""

from __future__ import annotations

import collections
import json
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

CLOCKS = (
    "observation",
    "transport",
    "inference",
    "dispatch",
    "app_response",
    "feedback",
)


class SessionClock:
    """Seconds since session start on the monotonic clock."""

    def __init__(self) -> None:
        self.t0_mono = time.monotonic()
        self.t0_wall = time.time()

    def now(self) -> float:
        return time.monotonic() - self.t0_mono

    def from_mono(self, mono: float) -> float:
        return mono - self.t0_mono

    def wall(self, t: float) -> float:
        return self.t0_wall + t


def _ms(a: float | None, b: float | None) -> float | None:
    if a is None or b is None:
        return None
    return round((b - a) * 1000.0, 1)


@dataclass
class ActionTiming:
    """Session-clock marks (seconds) for one action."""

    turn: int
    index: int
    command: str
    frame_t: float | None = None
    request_t: float | None = None
    headers_t: float | None = None
    line_start_t: float | None = None
    line_done_t: float | None = None
    dispatched_t: float | None = None
    app_response_t: float | None = None
    feedback_t: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def clocks(self) -> dict[str, float | None]:
        headers = self.headers_t if self.headers_t is not None else self.request_t
        return {
            "observation": _ms(self.frame_t, self.request_t),
            "transport": _ms(self.request_t, self.headers_t),
            "inference": _ms(headers, self.line_start_t),
            "dispatch": _ms(self.line_done_t, self.dispatched_t),
            "app_response": _ms(self.dispatched_t, self.app_response_t),
            "feedback": _ms(self.app_response_t, self.feedback_t),
            "line": _ms(self.line_start_t, self.line_done_t),
            "total": _ms(self.frame_t, self.dispatched_t),
        }

    def format(self) -> str:
        c = self.clocks()

        def f(name: str, short: str) -> str:
            v = c[name]
            return f"{short}={'-' if v is None else f'{v:.0f}'}"

        return (
            " ".join(
                [
                    f("observation", "obs"),
                    f("transport", "net"),
                    f("inference", "inf"),
                    f("line", "line"),
                    f("dispatch", "disp"),
                    f("app_response", "app"),
                    f("feedback", "fb"),
                    f("total", "total"),
                ]
            )
            + " ms"
        )

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["clocks"] = self.clocks()
        return d


def _percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))
    return round(s[idx], 1)


class ClockLog:
    """Thread-safe bounded ring of ActionTiming entries with p50/p95 stats."""

    def __init__(self, maxlen: int = 200, jsonl_path: str | Path | None = None) -> None:
        self._lock = threading.Lock()
        self._items: collections.deque[ActionTiming] = collections.deque(maxlen=maxlen)
        self._jsonl_path = Path(jsonl_path) if jsonl_path else None

    def record(self, timing: ActionTiming) -> dict[str, Any]:
        row = timing.to_dict()
        with self._lock:
            self._items.append(timing)
        if self._jsonl_path is not None:
            try:
                self._jsonl_path.parent.mkdir(parents=True, exist_ok=True)
                with self._jsonl_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            except OSError:
                pass
        return row

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            return [t.to_dict() for t in list(self._items)[-max(1, limit) :]]

    def summary(self) -> dict[str, Any]:
        with self._lock:
            rows = [t.clocks() for t in self._items]
        out: dict[str, Any] = {"count": len(rows)}
        for name in (*CLOCKS, "line", "total"):
            vals = [float(r[name]) for r in rows if r[name] is not None]
            out[name] = {
                "p50": _percentile(vals, 0.5),
                "p95": _percentile(vals, 0.95),
                "count": len(vals),
            }
        return out


GLOBAL_CLOCK = SessionClock()
ACTION_CLOCKS = ClockLog()
