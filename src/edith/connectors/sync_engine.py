"""SyncEngine — checkpoint/resume orchestration (Rust SQLite state store)."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from edith._rust_bridge import get_rust_module
from edith.connectors._stubs import BaseConnector
from edith.connectors.pipeline import IngestionPipeline
from edith.core.config import DEFAULT_CONFIG_DIR

_BATCH_SIZE = 100


class SyncEngine:
    """Orchestrate connector syncs with Rust-backed checkpoint tracking."""

    def __init__(self, pipeline: IngestionPipeline, *, state_db: str = "") -> None:
        self._pipeline = pipeline
        db_path = (
            DEFAULT_CONFIG_DIR / "sync_state.db" if not state_db else Path(state_db)
        )
        self._rust = get_rust_module().SyncStateStore(str(db_path))

    def __enter__(self) -> "SyncEngine":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def sync(
        self,
        connector: BaseConnector,
        *,
        cancel_event: Optional[threading.Event] = None,
    ) -> int:
        """Run a full sync for *connector* and return the number of items ingested."""
        connector_id: str = connector.connector_id
        checkpoint = self.get_checkpoint(connector_id)
        prior_cursor: Optional[str] = checkpoint["cursor"] if checkpoint else None
        prior_items: int = checkpoint["items_synced"] if checkpoint else 0

        since: Optional[datetime] = None
        if checkpoint and checkpoint.get("last_sync"):
            try:
                since = datetime.fromisoformat(checkpoint["last_sync"])
            except (ValueError, TypeError):
                pass

        sync_started_at = datetime.now(tz=timezone.utc).isoformat()
        items_ingested = 0
        current_cursor: Optional[str] = prior_cursor

        try:
            doc_iter = connector.sync(since=since, cursor=prior_cursor)
            batch = []
            for doc in doc_iter:
                if cancel_event is not None and cancel_event.is_set():
                    break
                batch.append(doc)
                if len(batch) >= _BATCH_SIZE:
                    items_ingested += self._pipeline.ingest(batch)
                    batch = []
                    self._save_checkpoint(
                        connector_id,
                        prior_items + items_ingested,
                        cursor=current_cursor,
                    )
            if batch and not (cancel_event is not None and cancel_event.is_set()):
                items_ingested += self._pipeline.ingest(batch)
        except Exception as exc:
            self._save_checkpoint(
                connector_id,
                prior_items + items_ingested,
                cursor=current_cursor,
                error=str(exc),
            )
            raise

        if cancel_event is not None and cancel_event.is_set():
            self._save_checkpoint(
                connector_id,
                prior_items + items_ingested,
                cursor=current_cursor,
                error=None,
            )
            return items_ingested

        self._save_checkpoint(
            connector_id,
            prior_items + items_ingested,
            cursor=current_cursor,
            error=None,
            last_sync=sync_started_at,
        )
        return items_ingested

    def close(self) -> None:
        """Close the checkpoint database connection."""
        self._rust.close()

    def get_checkpoint(self, connector_id: str) -> Optional[Dict[str, Any]]:
        """Return the last checkpoint, or ``None`` if never synced."""
        try:
            raw = self._rust.get_checkpoint(connector_id)
        except RuntimeError as exc:
            if "closed" in str(exc):
                raise sqlite3.ProgrammingError(str(exc)) from exc
            raise
        return json.loads(raw) if raw is not None else None

    def reset_checkpoint(self, connector_id: str) -> None:
        """Clear the saved checkpoint for *connector_id*."""
        self._rust.reset_checkpoint(connector_id)

    def restore_checkpoint(
        self,
        connector_id: str,
        checkpoint: Optional[Dict[str, Any]],
    ) -> None:
        """Restore an exact checkpoint snapshot after a failed cleanup."""
        raw = json.dumps(checkpoint) if checkpoint is not None else None
        self._rust.restore_checkpoint(connector_id, raw)

    def _save_checkpoint(
        self,
        connector_id: str,
        items_synced: int,
        *,
        cursor: Optional[str] = None,
        error: Optional[str] = None,
        last_sync: Optional[str] = None,
    ) -> None:
        self._rust.save_checkpoint(
            connector_id,
            items_synced,
            cursor,
            error,
            last_sync,
        )


__all__ = ["SyncEngine"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "connectors/sync_engine.py")
