"""Inter-token latency percentile computation (Rust-backed via openjarvis_rust)."""

from __future__ import annotations

from edith._rust_bridge import get_rust_module


def compute_itl_stats(token_timestamps: list[float]) -> dict:
    """Compute ITL statistics from token arrival timestamps (in ms).

    Returns dict with p50_ms, p90_ms, p95_ms, p99_ms, mean_ms, min_ms, max_ms.
    """
    return get_rust_module().ItlStats.compute([float(t) for t in token_timestamps])
