"""SQLite-backed session store for channel conversations (Rust-backed)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from edith._rust_bridge import get_rust_module
from edith.core.paths import get_config_dir


class SessionStore:
    """Manages per-sender, per-channel conversation sessions (Rust-backed)."""

    def __init__(self, db_path: str = "") -> None:
        if not db_path:
            db_path = str(get_config_dir() / "sessions.db")
        self._db_path = db_path
        if db_path != ":memory:":
            from edith.security.file_utils import secure_create

            secure_create(Path(db_path))
        self._rust = get_rust_module().ChannelSessionStore(db_path)

    def get_or_create(self, sender_id: str, channel_type: str) -> Dict[str, Any]:
        return json.loads(self._rust.get_or_create(sender_id, channel_type))

    def append_message(
        self,
        sender_id: str,
        channel_type: str,
        role: str,
        content: str,
    ) -> None:
        self._rust.append_message(sender_id, channel_type, role, content)

    def set_notification_preference(
        self,
        sender_id: str,
        channel_type: str,
        preferred: str,
    ) -> None:
        self._rust.set_notification_preference(sender_id, channel_type, preferred)

    def set_pending_response(
        self,
        sender_id: str,
        channel_type: str,
        response: Optional[str],
    ) -> None:
        self._rust.set_pending_response(sender_id, channel_type, response)

    def clear_pending_response(self, sender_id: str, channel_type: str) -> None:
        self.set_pending_response(sender_id, channel_type, None)

    def expire_sessions(self, max_age_hours: int = 24) -> int:
        return self._rust.expire_sessions(max_age_hours)

    def get_last_active_channel(self, sender_id: str) -> Optional[str]:
        return self._rust.get_last_active_channel(sender_id)

    def get_notification_targets(self) -> List[Dict[str, str]]:
        """Return all senders with a notification channel."""
        return json.loads(self._rust.get_notification_targets())

    def close(self) -> None:
        self._rust.close()


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "server/session_store.py")
