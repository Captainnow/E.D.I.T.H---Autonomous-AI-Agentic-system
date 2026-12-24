"""SQLite-backed telemetry storage (Rust-backed with batching)."""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any

from edith._rust_bridge import get_rust_module
from edith.core.events import Event, EventBus, EventType
from edith.core.types import TelemetryRecord

logger = logging.getLogger(__name__)


def _record_to_dict(rec: TelemetryRecord) -> dict[str, Any]:
    return {
        "timestamp": rec.timestamp,
        "model_id": rec.model_id,
        "engine": rec.engine,
        "agent": rec.agent,
        "prompt_tokens": rec.prompt_tokens,
        "prompt_tokens_evaluated": rec.prompt_tokens_evaluated,
        "completion_tokens": rec.completion_tokens,
        "total_tokens": rec.total_tokens,
        "latency_seconds": rec.latency_seconds,
        "ttft": rec.ttft,
        "cost_usd": rec.cost_usd,
        "energy_joules": rec.energy_joules,
        "power_watts": rec.power_watts,
        "gpu_utilization_pct": rec.gpu_utilization_pct,
        "gpu_memory_used_gb": rec.gpu_memory_used_gb,
        "gpu_temperature_c": rec.gpu_temperature_c,
        "throughput_tok_per_sec": rec.throughput_tok_per_sec,
        "prefill_latency_seconds": rec.prefill_latency_seconds,
        "decode_latency_seconds": rec.decode_latency_seconds,
        "energy_method": rec.energy_method,
        "energy_vendor": rec.energy_vendor,
        "batch_id": rec.batch_id,
        "is_warmup": bool(rec.is_warmup),
        "cpu_energy_joules": rec.cpu_energy_joules,
        "gpu_energy_joules": rec.gpu_energy_joules,
        "dram_energy_joules": rec.dram_energy_joules,
        "ane_energy_joules": rec.ane_energy_joules,
        "soc_energy_joules": rec.soc_energy_joules,
        "energy_basis": rec.energy_basis,
        "tokens_per_joule": rec.tokens_per_joule,
        "energy_per_output_token_joules": rec.energy_per_output_token_joules,
        "throughput_per_watt": rec.throughput_per_watt,
        "prefill_energy_joules": rec.prefill_energy_joules,
        "decode_energy_joules": rec.decode_energy_joules,
        "mean_itl_ms": rec.mean_itl_ms,
        "median_itl_ms": rec.median_itl_ms,
        "p90_itl_ms": rec.p90_itl_ms,
        "p95_itl_ms": rec.p95_itl_ms,
        "p99_itl_ms": rec.p99_itl_ms,
        "std_itl_ms": rec.std_itl_ms,
        "is_streaming": bool(rec.is_streaming),
        "token_counting_version": rec.token_counting_version,
        "mining_session_id": rec.mining_session_id,
        "metadata": rec.metadata,
    }


class TelemetryStore:
    """Append-only SQLite store for inference telemetry records (Rust-backed)."""

    def __init__(
        self,
        db_path: str | Path,
        batch_size: int = 50,
        flush_interval_seconds: float = 5.0,
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be >= 1")
        if flush_interval_seconds < 0:
            raise ValueError("flush_interval_seconds must be >= 0")

        self._db_path = str(db_path)
        if self._db_path != ":memory:":
            from edith.security.file_utils import secure_create

            secure_create(Path(self._db_path))

        path_arg = None if self._db_path == ":memory:" else self._db_path
        self._rust = get_rust_module().TelemetryStore(
            path=path_arg,
            batch_size=batch_size,
            flush_interval_seconds=flush_interval_seconds,
        )
        self._lock = threading.Lock()
        self._closed = False
        self._event_bus: EventBus | None = None
        self._flush_interval_seconds = flush_interval_seconds

        self._stop_flusher = threading.Event()
        self._flusher: threading.Thread | None = None
        if flush_interval_seconds > 0:
            self._flusher = threading.Thread(
                target=self._flush_loop,
                name="telemetry-store-flusher",
                daemon=True,
            )
            self._flusher.start()

    def _flush_loop(self) -> None:
        """Periodically flush pending batches until ``close()`` stops us."""
        while not self._stop_flusher.wait(self._flush_interval_seconds):
            with self._lock:
                if self._stop_flusher.is_set() or self._closed:
                    break
                try:
                    self._rust.flush()
                except Exception as exc:
                    logger.debug("Telemetry background flush failed: %s", exc)

    def record(self, rec: TelemetryRecord) -> None:
        """Persist a single telemetry record."""
        with self._lock:
            if self._closed:
                raise RuntimeError("TelemetryStore is closed")
            self._rust.record(json.dumps(_record_to_dict(rec)))

    def record_mining_stats(self, stats: Any) -> None:
        """Persist one mining stats snapshot."""
        payload = {
            "provider_id": stats.provider_id,
            "shares_submitted": stats.shares_submitted,
            "shares_accepted": stats.shares_accepted,
            "blocks_found": stats.blocks_found,
            "hashrate": stats.hashrate,
            "uptime_seconds": stats.uptime_seconds,
            "last_share_at": stats.last_share_at,
            "last_error": stats.last_error,
            "payout_target": stats.payout_target,
            "fees_owed": stats.fees_owed,
        }
        with self._lock:
            if self._closed:
                raise RuntimeError("TelemetryStore is closed")
            self._rust.record_mining_stats(json.dumps(payload))

    def flush(self) -> None:
        """Write all pending records to the database."""
        with self._lock:
            if not self._closed:
                self._rust.flush()

    def list_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return recent telemetry rows as dictionaries."""
        with self._lock:
            return json.loads(self._rust.list_recent(limit))

    def list_recent_mining_stats(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return recent mining stats snapshots as dictionaries."""
        with self._lock:
            return json.loads(self._rust.list_recent_mining_stats(limit))

    def pragmas(self) -> tuple[str, int, int]:
        """Return (journal_mode, synchronous, busy_timeout)."""
        with self._lock:
            return self._rust.pragmas()

    def subscribe_to_bus(self, bus: EventBus) -> None:
        """Subscribe to ``TELEMETRY_RECORD`` events on *bus*."""
        with self._lock:
            if self._closed:
                raise RuntimeError("TelemetryStore is closed")
            if self._event_bus is bus:
                return
            if self._event_bus is not None:
                self._event_bus.unsubscribe(EventType.TELEMETRY_RECORD, self._on_event)
            bus.subscribe(EventType.TELEMETRY_RECORD, self._on_event)
            self._event_bus = bus

    def _on_event(self, event: Event) -> None:
        rec = event.data.get("record")
        if isinstance(rec, TelemetryRecord):
            try:
                self.record(rec)
            except Exception as exc:
                logger.debug("Failed to record telemetry event: %s", exc)

    def close(self) -> None:
        """Flush pending records and close the underlying SQLite connection."""
        self._stop_flusher.set()
        with self._lock:
            if self._closed:
                return
            if self._event_bus is not None:
                self._event_bus.unsubscribe(
                    EventType.TELEMETRY_RECORD,
                    self._on_event,
                )
                self._event_bus = None
            self._rust.close()
            self._closed = True
        if self._flusher is not None:
            self._flusher.join(timeout=1.0)
            self._flusher = None

    def _fetchall(self, sql: str = "SELECT * FROM telemetry") -> list[tuple[Any, ...]]:
        with self._lock:
            return [tuple(row) for row in json.loads(self._rust.fetchall_raw(sql))]


__all__ = ["TelemetryStore"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "telemetry/store.py")
