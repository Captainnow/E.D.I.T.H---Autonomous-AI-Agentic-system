"""Shared statistics helpers for benchmark per-sample metrics (Rust-backed)."""

from __future__ import annotations

from typing import Dict, List

from edith._rust_bridge import get_rust_module


def compute_stats(name: str, values: List[float]) -> Dict[str, float]:
    """Compute mean/p50/p95/min/max/std for a list of per-sample values.

    Returns dict with keys like ``mean_{name}``, ``p50_{name}``, etc.
    Returns empty dict if *values* is empty.
    """
    res = get_rust_module().compute_summary_stats([float(v) for v in values])
    if res is None:
        return {}
    mean, p50, p95, min_v, max_v, std = res
    return {
        f"mean_{name}": mean,
        f"p50_{name}": p50,
        f"p95_{name}": p95,
        f"min_{name}": min_v,
        f"max_{name}": max_v,
        f"std_{name}": std,
    }


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "bench/_stats.py")
