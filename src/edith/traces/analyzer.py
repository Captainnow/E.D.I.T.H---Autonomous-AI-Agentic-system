"""TraceAnalyzer — read-only query layer over stored traces (Rust-backed)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from edith._rust_bridge import get_rust_module
from edith.core.types import Trace
from edith.traces.store import TraceStore, _dict_to_trace


@dataclass(slots=True)
class RouteStats:
    """Aggregated statistics for a specific routing decision (model+agent)."""

    model: str
    agent: str
    count: int = 0
    avg_latency: float = 0.0
    avg_tokens: float = 0.0
    success_rate: float = 0.0
    avg_feedback: Optional[float] = None


@dataclass(slots=True)
class ToolStats:
    """Aggregated statistics for a specific tool."""

    tool_name: str
    call_count: int = 0
    avg_latency: float = 0.0
    success_rate: float = 0.0


@dataclass(slots=True)
class StepTypeStats:
    """Aggregated statistics for a specific step type across traces."""

    count: int = 0
    avg_duration: float = 0.0
    median_duration: float = 0.0
    min_duration: float = 0.0
    max_duration: float = 0.0
    std_duration: float = 0.0
    total_energy: float = 0.0
    avg_input_tokens: float = 0.0
    median_input_tokens: float = 0.0
    min_input_tokens: float = 0.0
    max_input_tokens: float = 0.0
    std_input_tokens: float = 0.0
    avg_output_tokens: float = 0.0
    median_output_tokens: float = 0.0
    min_output_tokens: float = 0.0
    max_output_tokens: float = 0.0
    std_output_tokens: float = 0.0


@dataclass(slots=True)
class TraceSummary:
    """Overall summary statistics across all traces."""

    total_traces: int = 0
    total_steps: int = 0
    avg_steps_per_trace: float = 0.0
    avg_latency: float = 0.0
    avg_tokens: float = 0.0
    success_rate: float = 0.0
    step_type_distribution: Dict[str, int] = field(default_factory=dict)
    total_energy_joules: float = 0.0
    total_generate_energy_joules: float = 0.0
    step_type_stats: Dict[str, StepTypeStats] = field(default_factory=dict)


class TraceAnalyzer:
    """Read-only query layer over a :class:`TraceStore` (Rust-backed)."""

    def __init__(self, store: TraceStore) -> None:
        self._store = store
        self._rust = get_rust_module().TraceAnalyzer(store._rust)

    def summary(
        self,
        *,
        since: Optional[float] = None,
        until: Optional[float] = None,
    ) -> TraceSummary:
        """Compute an overall summary of all traces in the time range."""
        data = json.loads(self._rust.summary(since, until))
        sts_map = {
            k: StepTypeStats(**v) for k, v in data.pop("step_type_stats", {}).items()
        }
        return TraceSummary(step_type_stats=sts_map, **data)

    def per_route_stats(
        self,
        *,
        since: Optional[float] = None,
        until: Optional[float] = None,
    ) -> List[RouteStats]:
        """Compute stats grouped by (model, agent) routing decisions."""
        rows = json.loads(self._rust.per_route_stats(since, until))
        return [RouteStats(**r) for r in rows]

    def per_tool_stats(
        self,
        *,
        since: Optional[float] = None,
        until: Optional[float] = None,
    ) -> List[ToolStats]:
        """Compute stats grouped by tool name."""
        rows = json.loads(self._rust.per_tool_stats(since, until))
        return [ToolStats(**r) for r in rows]

    def traces_for_query_type(
        self,
        *,
        has_code: bool = False,
        min_length: Optional[int] = None,
        max_length: Optional[int] = None,
        since: Optional[float] = None,
        until: Optional[float] = None,
    ) -> List[Trace]:
        """Retrieve traces matching query characteristics."""
        raw = self._rust.traces_for_query_type(
            has_code, min_length, max_length, since, until
        )
        return [_dict_to_trace(d) for d in json.loads(raw)]

    def export_traces(
        self,
        *,
        since: Optional[float] = None,
        until: Optional[float] = None,
        limit: int = 1000,
    ) -> List[Dict[str, Any]]:
        """Export traces as plain dicts (for JSON serialization)."""
        return json.loads(self._rust.export_traces(since, until, limit))


__all__ = ["RouteStats", "StepTypeStats", "ToolStats", "TraceAnalyzer", "TraceSummary"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "traces/analyzer.py")
