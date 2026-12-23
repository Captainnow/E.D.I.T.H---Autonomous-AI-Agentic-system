"""Shared query classification utilities for routing policies (Rust-backed)."""

from __future__ import annotations

from edith._rust_bridge import get_rust_module


def classify_query(query: str) -> str:
    """Classify a query into a broad category for routing via Rust."""
    return str(get_rust_module().classify_query(query))


__all__ = ["classify_query"]
