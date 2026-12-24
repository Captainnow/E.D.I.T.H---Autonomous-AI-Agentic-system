"""Background-sampling telemetry session.

Uses Rust ring buffer — Rust backend is mandatory.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, List, Optional

from edith._rust_bridge import get_rust_module

if TYPE_CHECKING:
    from edith.telemetry.energy_monitor import EnergyMonitor

logger = logging.getLogger(__name__)


@dataclass
class TelemetrySample:
    """Single telemetry sample."""

    timestamp_ns: int
    gpu_power_w: float = 0.0
    cpu_power_w: float = 0.0
    ane_power_w: float = 0.0
    soc_power_w: float = 0.0
    gpu_energy_j: float = 0.0
    cpu_energy_j: float = 0.0
    ane_energy_j: float = 0.0
    soc_energy_j: float = 0.0
    gpu_util_pct: float = 0.0
    gpu_temp_c: float = 0.0
    gpu_mem_gb: float = 0.0


class _PythonRingBuffer:
    """Rust-backed ring buffer wrapper (TelemetrySessionCore)."""

    def __init__(self, capacity: int = 100_000):
        self._rust = get_rust_module()
        self._core = self._rust.TelemetrySessionCore(capacity=capacity)

    def push(self, sample: TelemetrySample) -> None:
        self._core.add_sample(
            self._rust.TelemetrySample(
                timestamp_ns=sample.timestamp_ns,
                gpu_power_w=sample.gpu_power_w,
                cpu_power_w=sample.cpu_power_w,
                ane_power_w=sample.ane_power_w,
                soc_power_w=sample.soc_power_w,
                gpu_energy_j=sample.gpu_energy_j,
                cpu_energy_j=sample.cpu_energy_j,
                ane_energy_j=sample.ane_energy_j,
                soc_energy_j=sample.soc_energy_j,
                gpu_util_pct=sample.gpu_util_pct,
                gpu_temp_c=sample.gpu_temp_c,
                gpu_mem_gb=sample.gpu_mem_gb,
            )
        )

    def window(self, start_ns: int, end_ns: int) -> List[TelemetrySample]:
        return [
            TelemetrySample(
                timestamp_ns=s.timestamp_ns,
                gpu_power_w=s.gpu_power_w,
                cpu_power_w=s.cpu_power_w,
                ane_power_w=s.ane_power_w,
                soc_power_w=s.soc_power_w,
                gpu_energy_j=s.gpu_energy_j,
                cpu_energy_j=s.cpu_energy_j,
                ane_energy_j=s.ane_energy_j,
                soc_energy_j=s.soc_energy_j,
                gpu_util_pct=s.gpu_util_pct,
                gpu_temp_c=s.gpu_temp_c,
                gpu_mem_gb=s.gpu_mem_gb,
            )
            for s in self._core.window(start_ns, end_ns)
        ]

    def compute_energy_delta(self, start_ns: int, end_ns: int) -> tuple[float, float]:
        return self._core.compute_energy_delta(start_ns, end_ns)

    def compute_avg_power(self, start_ns: int, end_ns: int) -> tuple[float, float]:
        return self._core.compute_avg_power(start_ns, end_ns)

    def clear(self) -> None:
        self._core.clear()

    def __len__(self) -> int:
        return self._core.len()


class TelemetrySession:
    """Background-sampling telemetry session.

    Spawns a daemon thread that calls monitor.snapshot() at the configured
    interval. Stores samples in a ring buffer (Rust-backed if available,
    else pure-Python fallback).
    """

    def __init__(
        self,
        monitor: Optional[EnergyMonitor] = None,
        interval_ms: int = 100,
        buffer_size: int = 100_000,
    ) -> None:
        self._monitor = monitor
        self._interval_ms = interval_ms
        self._buffer = _PythonRingBuffer(buffer_size)
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

    def _sample_loop(self) -> None:
        """Daemon thread loop: poll monitor and push samples."""
        interval_s = self._interval_ms / 1000.0
        while not self._stop_event.is_set():
            try:
                if self._monitor is not None:
                    es = self._monitor.snapshot()
                    # `cpu_power_w` was previously hardcoded to 0.0, so every
                    # eval trace reported zero CPU power regardless of vendor.
                    # Monitors that attribute power per rail now fill it in;
                    # those that don't still report 0.0.
                    sample = TelemetrySample(
                        timestamp_ns=time.time_ns(),
                        gpu_power_w=es.gpu_power_watts or es.mean_power_watts,
                        cpu_power_w=es.cpu_power_watts,
                        ane_power_w=es.ane_power_watts,
                        soc_power_w=es.soc_power_watts or es.mean_power_watts,
                        gpu_energy_j=es.gpu_energy_joules,
                        cpu_energy_j=es.cpu_energy_joules,
                        ane_energy_j=es.ane_energy_joules,
                        soc_energy_j=es.soc_energy_joules or es.energy_joules,
                        gpu_util_pct=es.mean_utilization_pct,
                        gpu_temp_c=es.mean_temperature_c,
                        gpu_mem_gb=es.mean_memory_used_gb,
                    )
                    self._buffer.push(sample)
            except Exception as exc:
                logger.debug("Failed to record telemetry session: %s", exc)
            self._stop_event.wait(interval_s)

    def start(self) -> None:
        """Start background sampling thread."""
        if self._monitor is None:
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._sample_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop sampling thread."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def window(self, start_ns: int, end_ns: int) -> List[TelemetrySample]:
        return self._buffer.window(start_ns, end_ns)

    def energy_delta(self, start_ns: int, end_ns: int) -> tuple[float, float]:
        return self._buffer.compute_energy_delta(start_ns, end_ns)

    def avg_power(self, start_ns: int, end_ns: int) -> tuple[float, float]:
        return self._buffer.compute_avg_power(start_ns, end_ns)

    def __enter__(self) -> TelemetrySession:
        self.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self.stop()


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "telemetry/session.py")
