"""SQLite-backed persistence for scheduled tasks and run logs (Rust backend)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from edith._rust_bridge import get_rust_module


class SchedulerStore:
    """Thread-safe Rust SQLite CRUD store for scheduled tasks and run logs."""

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = str(db_path)
        self._rust = get_rust_module().TaskStore(self._db_path)

    # -- Task CRUD -----------------------------------------------------------

    def save_task(self, task: Dict[str, Any]) -> None:
        """Insert or replace a scheduled task record."""
        payload = {
            "id": task["id"],
            "prompt": task["prompt"],
            "schedule_type": task["schedule_type"],
            "schedule_value": task["schedule_value"],
            "context_mode": task.get("context_mode", "isolated"),
            "status": task.get("status", "active"),
            "next_run": task.get("next_run"),
            "last_run": task.get("last_run"),
            "agent": task.get("agent", "simple"),
            "tools": task.get("tools", ""),
            "metadata": task.get("metadata", {}),
        }
        self._rust.save_task(json.dumps(payload))

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve a single task by ID, or ``None`` if not found."""
        raw = self._rust.get_task(task_id)
        return json.loads(raw) if raw is not None else None

    def list_tasks(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        """Return all tasks, optionally filtered by *status*."""
        return json.loads(self._rust.list_tasks(status))

    def get_due_tasks(self, now_iso: str) -> List[Dict[str, Any]]:
        """Return active tasks whose ``next_run`` is at or before *now_iso*."""
        return json.loads(self._rust.get_due_tasks(now_iso))

    def update_task(self, task: Dict[str, Any]) -> None:
        """Update an existing task (same as save_task — uses INSERT OR REPLACE)."""
        self.save_task(task)

    def delete_task(self, task_id: str) -> None:
        """Delete a task by ID."""
        self._rust.delete_task(task_id)

    # -- Run logs ------------------------------------------------------------

    def log_run(
        self,
        task_id: str,
        started_at: str,
        finished_at: str,
        success: bool,
        result: str = "",
        error: str = "",
    ) -> None:
        """Record a single execution of a task."""
        self._rust.log_run(
            task_id,
            started_at,
            finished_at,
            bool(success),
            result,
            error,
        )

    def get_run_logs(self, task_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        """Return the most recent run logs for *task_id*."""
        return json.loads(self._rust.get_run_logs(task_id, int(limit)))

    # -- Lifecycle -----------------------------------------------------------

    def close(self) -> None:
        """Release the underlying Rust SQLite connection."""
        self._rust = None


__all__ = ["SchedulerStore"]


__all__ = ["SchedulerStore"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "scheduler/store.py")
