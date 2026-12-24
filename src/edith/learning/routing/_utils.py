"""Shared query classification utilities for routing policies (Rust-backed)."""

from __future__ import annotations

from edith._rust_bridge import get_rust_module


def classify_query(query: str) -> str:
    """Classify a query into a broad category for routing via Rust."""
    return str(get_rust_module().classify_query(query))


__all__ = ["classify_query"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "learning/routing/_utils.py")
