"""Read-only telemetry aggregation — query stored inference records (Rust-backed)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from edith._rust_bridge import get_rust_module


@dataclass(slots=True)
class ModelStats:
    """Aggregated statistics for a single model."""

    model_id: str = ""
    call_count: int = 0
    total_tokens: int = 0
    prompt_tokens: int = 0
    prompt_tokens_evaluated: int = 0
    completion_tokens: int = 0
    total_latency: float = 0.0
    avg_latency: float = 0.0
    total_cost: float = 0.0
    avg_ttft: float = 0.0
    total_energy_joules: float = 0.0
    avg_gpu_utilization_pct: float = 0.0
    avg_throughput_tok_per_sec: float = 0.0
    avg_tokens_per_joule: float = 0.0
    avg_energy_per_output_token_joules: float = 0.0
    avg_throughput_per_watt: float = 0.0
    total_prefill_energy_joules: float = 0.0
    total_decode_energy_joules: float = 0.0
    total_ane_energy_joules: float = 0.0
    total_soc_energy_joules: float = 0.0
    avg_mean_itl_ms: float = 0.0
    avg_median_itl_ms: float = 0.0
    avg_p95_itl_ms: float = 0.0


@dataclass(slots=True)
class EngineStats:
    """Aggregated statistics for a single engine backend."""

    engine: str = ""
    call_count: int = 0
    total_tokens: int = 0
    total_latency: float = 0.0
    avg_latency: float = 0.0
    total_cost: float = 0.0
    avg_ttft: float = 0.0
    total_energy_joules: float = 0.0
    avg_gpu_utilization_pct: float = 0.0
    avg_throughput_tok_per_sec: float = 0.0
    avg_tokens_per_joule: float = 0.0
    avg_energy_per_output_token_joules: float = 0.0
    avg_throughput_per_watt: float = 0.0
    total_prefill_energy_joules: float = 0.0
    total_decode_energy_joules: float = 0.0
    total_ane_energy_joules: float = 0.0
    total_soc_energy_joules: float = 0.0
    avg_mean_itl_ms: float = 0.0
    avg_median_itl_ms: float = 0.0
    avg_p95_itl_ms: float = 0.0


@dataclass(slots=True)
class AggregatedStats:
    """Top-level summary combining per-model and per-engine stats."""

    total_calls: int = 0
    total_tokens: int = 0
    total_cost: float = 0.0
    total_latency: float = 0.0
    total_energy_joules: float = 0.0
    avg_throughput_tok_per_sec: float = 0.0
    avg_gpu_utilization_pct: float = 0.0
    avg_energy_per_output_token_joules: float = 0.0
    avg_throughput_per_watt: float = 0.0
    total_prefill_energy_joules: float = 0.0
    total_decode_energy_joules: float = 0.0
    total_ane_energy_joules: float = 0.0
    total_soc_energy_joules: float = 0.0
    avg_mean_itl_ms: float = 0.0
    avg_median_itl_ms: float = 0.0
    avg_p95_itl_ms: float = 0.0
    per_model: List[ModelStats] = field(default_factory=list)
    per_engine: List[EngineStats] = field(default_factory=list)


def _methodology_ver(current_methodology_only: bool) -> Optional[int]:
    if not current_methodology_only:
        return None
    from edith.core.types import TOKEN_COUNTING_VERSION

    return TOKEN_COUNTING_VERSION


class TelemetryAggregator:
    """Read-only query layer over the telemetry SQLite database (Rust-backed)."""

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = str(db_path)
        self._rust = get_rust_module().TelemetryAggregatorDb(self._db_path)

    def pragmas(self) -> tuple[str, int, int]:
        """Return (journal_mode, synchronous, busy_timeout)."""
        return self._rust.pragmas()

    def per_model_stats(
        self,
        *,
        since: Optional[float] = None,
        until: Optional[float] = None,
        current_methodology_only: bool = False,
    ) -> List[ModelStats]:
        ver = _methodology_ver(current_methodology_only)
        rows = json.loads(self._rust.per_model_stats(since, until, ver))
        return [ModelStats(**r) for r in rows]

    def per_engine_stats(
        self,
        *,
        since: Optional[float] = None,
        until: Optional[float] = None,
        current_methodology_only: bool = False,
    ) -> List[EngineStats]:
        ver = _methodology_ver(current_methodology_only)
        rows = json.loads(self._rust.per_engine_stats(since, until, ver))
        return [EngineStats(**r) for r in rows]

    def top_models(
        self,
        n: int = 5,
        *,
        since: Optional[float] = None,
    ) -> List[ModelStats]:
        return self.per_model_stats(since=since)[:n]

    def summary(
        self,
        *,
        since: Optional[float] = None,
        until: Optional[float] = None,
        current_methodology_only: bool = False,
    ) -> AggregatedStats:
        ver = _methodology_ver(current_methodology_only)
        data = json.loads(self._rust.summary(since, until, ver))
        per_model = [ModelStats(**r) for r in data.pop("per_model", [])]
        per_engine = [EngineStats(**r) for r in data.pop("per_engine", [])]
        return AggregatedStats(per_model=per_model, per_engine=per_engine, **data)

    def per_batch_stats(
        self,
        *,
        since: Optional[float] = None,
        until: Optional[float] = None,
        exclude_warmup: bool = False,
    ) -> List[Dict[str, Any]]:
        """Aggregate telemetry by batch_id."""
        return json.loads(self._rust.per_batch_stats(since, until, exclude_warmup))

    def export_records(
        self,
        *,
        since: Optional[float] = None,
        until: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        return json.loads(self._rust.export_records(since, until))

    def record_count(self) -> int:
        return self._rust.record_count()

    def clear(self) -> int:
        return self._rust.clear()

    def close(self) -> None:
        self._rust.close()


__all__ = [
    "AggregatedStats",
    "EngineStats",
    "ModelStats",
    "TelemetryAggregator",
]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "telemetry/aggregator.py")
