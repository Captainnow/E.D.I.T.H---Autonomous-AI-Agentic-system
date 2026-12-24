"""SQLite-backed trace storage (Rust-backed with FTS5 search)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, List, Optional

from edith._rust_bridge import get_rust_module
from edith.core.events import Event, EventBus, EventType
from edith.core.types import StepType, Trace, TraceStep

# Retained for legacy schema migration tests and external compatibility.
_CREATE_TRACES = """\
CREATE TABLE IF NOT EXISTS traces (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id             TEXT    NOT NULL UNIQUE,
    query                TEXT    NOT NULL DEFAULT '',
    agent                TEXT    NOT NULL DEFAULT '',
    model                TEXT    NOT NULL DEFAULT '',
    engine               TEXT    NOT NULL DEFAULT '',
    result               TEXT    NOT NULL DEFAULT '',
    outcome              TEXT,
    feedback             REAL,
    started_at           REAL    NOT NULL DEFAULT 0.0,
    ended_at             REAL    NOT NULL DEFAULT 0.0,
    total_tokens         INTEGER NOT NULL DEFAULT 0,
    total_latency_seconds REAL   NOT NULL DEFAULT 0.0,
    metadata             TEXT    NOT NULL DEFAULT '{}',
    messages             TEXT    NOT NULL DEFAULT '[]'
);
"""

_CREATE_STEPS = """\
CREATE TABLE IF NOT EXISTS trace_steps (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id         TEXT    NOT NULL,
    step_index       INTEGER NOT NULL,
    step_type        TEXT    NOT NULL,
    timestamp        REAL    NOT NULL DEFAULT 0.0,
    duration_seconds REAL    NOT NULL DEFAULT 0.0,
    input            TEXT    NOT NULL DEFAULT '{}',
    output           TEXT    NOT NULL DEFAULT '{}',
    metadata         TEXT    NOT NULL DEFAULT '{}',
    FOREIGN KEY (trace_id) REFERENCES traces(trace_id)
);
"""

_CREATE_FTS = """\
CREATE VIRTUAL TABLE IF NOT EXISTS traces_fts USING fts5(
    trace_id, query, result, agent,
    content='traces',
    content_rowid='rowid',
    tokenize='unicode61'
);
"""

_FTS_SYNC_INSERT = """\
CREATE TRIGGER IF NOT EXISTS traces_fts_ai AFTER INSERT ON traces BEGIN
    INSERT INTO traces_fts(rowid, trace_id, query, result, agent)
    VALUES (new.rowid, new.trace_id, new.query, new.result, new.agent);
END;
"""


def _reraise_sqlite_error(exc: RuntimeError) -> None:
    msg = str(exc)
    if "UNIQUE constraint" in msg or "constraint failed" in msg:
        raise sqlite3.IntegrityError(msg) from exc
    raise sqlite3.OperationalError(msg) from exc


def _trace_to_dict(trace: Trace) -> dict[str, Any]:
    return {
        "trace_id": trace.trace_id,
        "query": trace.query,
        "agent": trace.agent,
        "model": trace.model,
        "engine": trace.engine,
        "result": trace.result,
        "outcome": trace.outcome,
        "feedback": trace.feedback,
        "started_at": trace.started_at,
        "ended_at": trace.ended_at,
        "total_tokens": trace.total_tokens,
        "total_latency_seconds": trace.total_latency_seconds,
        "metadata": trace.metadata,
        "messages": trace.messages,
        "steps": [
            {
                "step_type": (
                    s.step_type.value
                    if isinstance(s.step_type, StepType)
                    else s.step_type
                ),
                "timestamp": s.timestamp,
                "duration_seconds": s.duration_seconds,
                "input": s.input,
                "output": s.output,
                "metadata": s.metadata,
            }
            for s in trace.steps
        ],
    }


def _dict_to_trace(data: dict[str, Any]) -> Trace:
    steps = [
        TraceStep(
            step_type=StepType(s["step_type"]),
            timestamp=s["timestamp"],
            duration_seconds=s.get("duration_seconds", 0.0),
            input=s.get("input", {}),
            output=s.get("output", {}),
            metadata=s.get("metadata", {}),
        )
        for s in data.get("steps", [])
    ]
    return Trace(
        trace_id=data["trace_id"],
        query=data.get("query", ""),
        agent=data.get("agent", ""),
        model=data.get("model", ""),
        engine=data.get("engine", ""),
        result=data.get("result", ""),
        outcome=data.get("outcome"),
        feedback=data.get("feedback"),
        started_at=data.get("started_at", 0.0),
        ended_at=data.get("ended_at", 0.0),
        total_tokens=data.get("total_tokens", 0),
        total_latency_seconds=data.get("total_latency_seconds", 0.0),
        metadata=data.get("metadata", {}),
        messages=data.get("messages", []),
        steps=steps,
    )


class TraceStore:
    """Append-only SQLite store for interaction traces (Rust-backed)."""

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = (
            ":memory:"
            if str(db_path) == ":memory:"
            else str(Path(db_path).expanduser())
        )
        if self._db_path != ":memory:":
            from edith.security.file_utils import secure_create

            secure_create(Path(self._db_path))
        path_arg = None if self._db_path == ":memory:" else self._db_path
        self._rust = get_rust_module().TraceStore(path_arg)

    def save(self, trace: Trace) -> None:
        """Persist a complete trace with all its steps."""
        try:
            self._rust.save(json.dumps(_trace_to_dict(trace)))
        except RuntimeError as exc:
            _reraise_sqlite_error(exc)

    def get(self, trace_id: str) -> Optional[Trace]:
        """Retrieve a trace by id, or ``None`` if not found."""
        try:
            raw = self._rust.get(trace_id)
        except RuntimeError as exc:
            _reraise_sqlite_error(exc)
        if raw is None:
            return None
        return _dict_to_trace(json.loads(raw))

    def list_traces(
        self,
        *,
        agent: Optional[str] = None,
        model: Optional[str] = None,
        outcome: Optional[str] = None,
        since: Optional[float] = None,
        until: Optional[float] = None,
        limit: int = 100,
    ) -> List[Trace]:
        """Query traces with optional filters."""
        try:
            raw = self._rust.list_traces(agent, model, outcome, since, until, limit)
        except RuntimeError as exc:
            _reraise_sqlite_error(exc)
        return [_dict_to_trace(d) for d in json.loads(raw)]

    def count(self) -> int:
        """Return the total number of stored traces."""
        try:
            return self._rust.count()
        except RuntimeError as exc:
            _reraise_sqlite_error(exc)
            return 0  # pragma: no cover

    def search(
        self,
        query: str,
        *,
        agent: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Full-text search across traces. Optionally filter by agent."""
        try:
            return json.loads(self._rust.search(query, agent, limit))
        except RuntimeError as exc:
            _reraise_sqlite_error(exc)
            return []  # pragma: no cover

    def subscribe_to_bus(self, bus: EventBus) -> None:
        """Subscribe to ``TRACE_COMPLETE`` events on *bus*."""
        bus.subscribe(EventType.TRACE_COMPLETE, self._on_event)

    def _on_event(self, event: Event) -> None:
        trace = event.data.get("trace")
        if isinstance(trace, Trace):
            self.save(trace)

    def update_feedback(self, trace_id: str, score: float) -> bool:
        """Update the feedback score for a trace."""
        try:
            return self._rust.update_feedback(trace_id, score)
        except RuntimeError as exc:
            _reraise_sqlite_error(exc)
            return False  # pragma: no cover

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self._rust.close()


__all__ = ["TraceStore"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "traces/store.py")
