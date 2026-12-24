"""Audit logger — persist security events to SQLite with Merkle hash chain."""

from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional, Tuple, Union

from edith._rust_bridge import get_rust_module
from edith.core.config import DEFAULT_CONFIG_DIR
from edith.core.events import Event, EventBus, EventType
from edith.security.types import (
    ScanFinding,
    SecurityEvent,
    SecurityEventType,
    ThreatLevel,
)


class AuditLogger:
    """Append-only SQLite audit log for security events (Rust-backed)."""

    def __init__(
        self,
        db_path: Union[str, Path] = DEFAULT_CONFIG_DIR / "audit.db",
        bus: Optional[EventBus] = None,
    ) -> None:
        self._db_path = Path(db_path)
        from edith.security.file_utils import secure_create

        secure_create(self._db_path)
        self._rust = get_rust_module().AuditLogger(str(self._db_path))

        if bus is not None:
            bus.subscribe(EventType.SECURITY_SCAN, self._on_event)
            bus.subscribe(EventType.SECURITY_ALERT, self._on_event)
            bus.subscribe(EventType.SECURITY_BLOCK, self._on_event)
            bus.subscribe(EventType.TOOL_CALL_END, self._on_tool_event)
            bus.subscribe(EventType.CAPABILITY_DENIED, self._on_tool_event)
            bus.subscribe(EventType.RATE_LIMITED, self._on_tool_event)

    def log(self, event: SecurityEvent) -> None:
        """Insert a security event into the audit log with Merkle hash chain."""
        payload = {
            "event_type": event.event_type.value,
            "timestamp": event.timestamp,
            "findings": [
                {
                    "pattern_name": f.pattern_name,
                    "matched_text": f.matched_text,
                    "threat_level": f.threat_level.value,
                    "start": f.start,
                    "end": f.end,
                    "description": f.description,
                }
                for f in event.findings
            ],
            "content_preview": event.content_preview,
            "action_taken": event.action_taken,
        }
        self._rust.log(json.dumps(payload))

    def query(
        self,
        *,
        event_type: Optional[str] = None,
        since: Optional[float] = None,
        limit: int = 100,
    ) -> List[SecurityEvent]:
        """Query logged security events with optional filters."""
        raw = json.loads(self._rust.query(event_type, since, limit))
        return [
            SecurityEvent(
                event_type=SecurityEventType(ev["event_type"]),
                timestamp=ev["timestamp"],
                findings=[
                    ScanFinding(
                        pattern_name=f["pattern_name"],
                        matched_text=f["matched_text"],
                        threat_level=ThreatLevel(f["threat_level"]),
                        start=f["start"],
                        end=f["end"],
                        description=f.get("description", ""),
                    )
                    for f in ev.get("findings", [])
                ],
                content_preview=ev.get("content_preview", ""),
                action_taken=ev.get("action_taken", ""),
            )
            for ev in raw
        ]

    def tail_hash(self) -> str:
        """Return the hash of the last row in the chain, or empty string."""
        return self._rust.tail_hash()

    def verify_chain(self) -> Tuple[bool, Optional[int]]:
        """Verify the Merkle hash chain integrity."""
        return self._rust.verify_chain()

    def count(self) -> int:
        """Return the total number of logged security events."""
        return self._rust.count()

    def close(self) -> None:
        """Close the SQLite connection."""
        self._rust.close()

    def _on_event(self, event: Event) -> None:
        """Handle an event from the EventBus and log it."""
        data = event.data
        mapping = {
            EventType.SECURITY_SCAN: SecurityEventType.SECRET_DETECTED,
            EventType.SECURITY_ALERT: SecurityEventType.SECRET_DETECTED,
            EventType.SECURITY_BLOCK: SecurityEventType.SECRET_DETECTED,
        }
        event_type = mapping.get(event.event_type, SecurityEventType.SECRET_DETECTED)
        findings = [
            ScanFinding(
                pattern_name=f.get("pattern", ""),
                matched_text="",
                threat_level=ThreatLevel(f.get("threat", "low")),
                start=0,
                end=0,
                description=f.get("description", ""),
            )
            for f in data.get("findings", [])
        ]
        self.log(
            SecurityEvent(
                event_type=event_type,
                timestamp=event.timestamp,
                findings=findings,
                content_preview=data.get("content_preview", ""),
                action_taken=data.get("mode", ""),
            )
        )

    def _on_tool_event(self, event: Event) -> None:
        """Handle a TOOL_CALL_END / CAPABILITY_DENIED / RATE_LIMITED event."""
        data = event.data
        if event.event_type == EventType.TOOL_CALL_END:
            success = bool(data.get("success"))
            sec_event = SecurityEvent(
                event_type=SecurityEventType.TOOL_EXECUTED,
                timestamp=event.timestamp,
                findings=[],
                content_preview=(
                    f"tool={data.get('tool', '')} agent={data.get('agent', '')}"
                ),
                action_taken="success" if success else "failure",
            )
        else:
            sec_event = SecurityEvent(
                event_type=SecurityEventType.TOOL_BLOCKED,
                timestamp=event.timestamp,
                findings=[],
                content_preview=(
                    f"tool={data.get('tool', '')} agent={data.get('agent_id', '')}"
                ),
                action_taken=event.event_type.value,
            )
        self.log(sec_event)


__all__ = ["AuditLogger"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "security/audit.py")
