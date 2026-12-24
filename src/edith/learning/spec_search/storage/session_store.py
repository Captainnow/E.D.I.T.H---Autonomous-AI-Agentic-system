"""SQLite-backed storage for spec-search LearningSession records (Rust-backed)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Optional, Union

from edith._rust_bridge import get_rust_module
from edith.learning.spec_search.models import (
    AutonomyMode,
    BenchmarkSnapshot,
    EditOutcome,
    LearningSession,
    SessionStatus,
    TriggerKind,
)


def _dt_to_iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


def _iso_to_dt(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s else None


def _row_to_outcome(row: dict[str, Any]) -> EditOutcome:
    return EditOutcome(
        edit_id=row["edit_id"],
        status=row["status"],
        benchmark_delta=row.get("benchmark_delta"),
        cluster_deltas=json.loads(row.get("cluster_deltas_json", "{}")),
        error=row.get("error"),
        applied_at=_iso_to_dt(row.get("applied_at")),
    )


def _row_to_session(row: dict[str, Any]) -> LearningSession:
    bench_after = row.get("benchmark_after_json")
    return LearningSession(
        id=row["id"],
        parent_session_id=row.get("parent_session_id"),
        trigger=TriggerKind(row["trigger"]),
        trigger_metadata=json.loads(row.get("trigger_metadata_json", "{}")),
        status=SessionStatus(row["status"]),
        autonomy_mode=AutonomyMode(row["autonomy_mode"]),
        started_at=datetime.fromisoformat(row["started_at"]),
        ended_at=_iso_to_dt(row.get("ended_at")),
        diagnosis_path=Path(row["diagnosis_path"]),
        plan_path=Path(row["plan_path"]),
        benchmark_before=BenchmarkSnapshot.model_validate_json(
            row["benchmark_before_json"]
        ),
        benchmark_after=(
            BenchmarkSnapshot.model_validate_json(bench_after)
            if bench_after is not None
            else None
        ),
        edit_outcomes=[_row_to_outcome(o) for o in row.get("outcomes", [])],
        git_checkpoint_pre=row["git_checkpoint_pre"],
        git_checkpoint_post=row.get("git_checkpoint_post"),
        teacher_cost_usd=row["teacher_cost_usd"],
        error=row.get("error"),
    )


class SessionStore:
    """SQLite-backed storage for LearningSession and EditOutcome records."""

    def __init__(self, db_path: Union[str, Path]) -> None:
        self._db_path = str(db_path)
        self._rust = get_rust_module().SpecSearchSessionStore(self._db_path)

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self._rust.close()

    def save_session(self, session: LearningSession) -> None:
        """Insert or update a LearningSession (idempotent on session.id)."""
        payload = {
            "id": session.id,
            "parent_session_id": session.parent_session_id,
            "trigger": session.trigger.value,
            "trigger_metadata_json": json.dumps(session.trigger_metadata),
            "status": session.status.value,
            "autonomy_mode": session.autonomy_mode.value,
            "started_at": session.started_at.isoformat(),
            "ended_at": _dt_to_iso(session.ended_at),
            "diagnosis_path": str(session.diagnosis_path),
            "plan_path": str(session.plan_path),
            "benchmark_before_json": session.benchmark_before.model_dump_json(),
            "benchmark_after_json": (
                session.benchmark_after.model_dump_json()
                if session.benchmark_after is not None
                else None
            ),
            "git_checkpoint_pre": session.git_checkpoint_pre,
            "git_checkpoint_post": session.git_checkpoint_post,
            "teacher_cost_usd": session.teacher_cost_usd,
            "error": session.error,
            "outcomes": [],
        }
        self._rust.save_session(json.dumps(payload))

    def get_session(self, session_id: str) -> Optional[LearningSession]:
        """Return the LearningSession with the given id, or None if missing."""
        raw = self._rust.get_session(session_id)
        if raw is None:
            return None
        return _row_to_session(json.loads(raw))

    def list_sessions(
        self,
        status: SessionStatus | None = None,
        limit: int | None = None,
    ) -> list[LearningSession]:
        """List sessions ordered by ``started_at DESC``."""
        st = status.value if status is not None else None
        raw = self._rust.list_sessions(st, limit)
        return [_row_to_session(r) for r in json.loads(raw)]

    def save_outcome(
        self,
        session_id: str,
        outcome: EditOutcome,
        *,
        pillar: str,
        op: str,
        target: str,
        risk_tier: str,
        rationale: str = "",
    ) -> None:
        """Insert an EditOutcome row."""
        self._rust.save_outcome(
            session_id,
            outcome.edit_id,
            pillar,
            op,
            target,
            risk_tier,
            outcome.status,
            outcome.benchmark_delta,
            json.dumps(outcome.cluster_deltas),
            rationale,
            outcome.error,
            _dt_to_iso(outcome.applied_at),
        )

    def list_outcomes(self, session_id: str) -> list[EditOutcome]:
        """Return all EditOutcomes for a session, ordered by insertion id."""
        rows = json.loads(self._rust.list_outcomes(session_id))
        return [_row_to_outcome(r) for r in rows]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "learning/spec_search/storage/session_store.py")
