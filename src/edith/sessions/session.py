"""Session management — cross-channel persistent sessions (Rust SQLite backend).

Supports consolidation, decay, and cross-channel user linking.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from edith._rust_bridge import get_rust_module
from edith.core.config import DEFAULT_CONFIG_DIR


@dataclass(slots=True)
class SessionIdentity:
    """Canonical user identity across channels."""

    user_id: str
    display_name: str = ""
    channel_ids: Dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class SessionMessage:
    """A single message within a session."""

    role: str
    content: str
    channel: str = ""
    timestamp: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Session:
    """A conversation session with cross-channel message history."""

    session_id: str = ""
    identity: Optional[SessionIdentity] = None
    messages: List[SessionMessage] = field(default_factory=list)
    created_at: float = 0.0
    last_activity: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def add_message(self, role: str, content: str, *, channel: str = "") -> None:
        self.messages.append(
            SessionMessage(
                role=role,
                content=content,
                channel=channel,
                timestamp=time.time(),
            )
        )
        self.last_activity = time.time()


def _session_from_dict(data: Dict[str, Any]) -> Session:
    ident_raw = data.get("identity")
    identity = (
        SessionIdentity(
            user_id=ident_raw.get("user_id", ""),
            display_name=ident_raw.get("display_name", ""),
            channel_ids=dict(ident_raw.get("channel_ids", {})),
        )
        if ident_raw
        else None
    )
    messages = [
        SessionMessage(
            role=m.get("role", ""),
            content=m.get("content", ""),
            channel=m.get("channel", ""),
            timestamp=float(m.get("timestamp", 0.0)),
            metadata=dict(m.get("metadata", {})),
        )
        for m in data.get("messages", [])
    ]
    return Session(
        session_id=data.get("session_id", ""),
        identity=identity,
        messages=messages,
        created_at=float(data.get("created_at", 0.0)),
        last_activity=float(data.get("last_activity", 0.0)),
        metadata=dict(data.get("metadata", {})),
    )


class SessionStore:
    """Rust SQLite-backed session persistence with consolidation and decay."""

    def __init__(
        self,
        db_path: Union[str, Path] = DEFAULT_CONFIG_DIR / "sessions.db",
        *,
        max_age_hours: float = 24.0,
        consolidation_threshold: int = 100,
    ) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._max_age_hours = max_age_hours
        self._consolidation_threshold = consolidation_threshold
        self._rust = get_rust_module().SessionStore(
            str(self._db_path),
            float(max_age_hours),
            int(consolidation_threshold),
        )

    def get_or_create(
        self,
        user_id: str,
        *,
        channel: str = "",
        channel_user_id: str = "",
        display_name: str = "",
    ) -> Session:
        """Get existing active session for user/channel or create a new one."""
        raw = self._rust.get_or_create(user_id, channel, channel_user_id, display_name)
        return _session_from_dict(json.loads(raw))

    def save_message(
        self,
        session_id: str,
        role: str,
        content: str,
        *,
        channel: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Persist a message to a session and auto-consolidate when over threshold."""
        self._rust.save_message_ext(
            session_id,
            role,
            content,
            channel,
            json.dumps(metadata or {}),
            True,
        )

    def consolidate(self, session_id: str) -> None:
        """Consolidate old messages when over threshold."""
        self._rust.consolidate(session_id)

    def decay(self, max_age_hours: Optional[float] = None) -> int:
        """Remove sessions older than max_age_hours. Returns count removed."""
        return int(
            self._rust.decay(
                float(max_age_hours) if max_age_hours is not None else None
            )
        )

    def link_channel(self, session_id: str, channel: str, channel_user_id: str) -> None:
        """Link a channel identity to an existing session."""
        self._rust.link_channel(session_id, channel, channel_user_id)

    def list_sessions(
        self,
        *,
        active_only: bool = True,
        limit: int = 50,
    ) -> List[Session]:
        """List sessions, optionally filtering to active only."""
        raw = self._rust.list_sessions(bool(active_only), int(limit))
        return [_session_from_dict(item) for item in json.loads(raw)]

    def close(self) -> None:
        self._rust = None


__all__ = ["Session", "SessionIdentity", "SessionMessage", "SessionStore"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "sessions/session.py")
