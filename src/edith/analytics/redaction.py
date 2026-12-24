"""PII redaction for analytics property values (Rust-backed RegexSet + SHA-256).

Fail-closed: when in doubt, drop. Combined with the event-spec allowlist
in :mod:`edith.analytics.events` this gives two independent layers of
protection.
"""

from __future__ import annotations

from typing import Any

from edith._rust_bridge import get_rust_module

MAX_STR_LEN = 200


def looks_like_pii(s: str) -> bool:
    """Return True if any PII pattern matches anywhere in ``s``."""
    return bool(get_rust_module().looks_like_pii(s))


def redact(properties: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of ``properties`` with PII-bearing string values dropped."""
    rust = get_rust_module()
    out: dict[str, Any] = {}
    for key, value in properties.items():
        if isinstance(value, str):
            if rust.should_drop_string(value, MAX_STR_LEN):
                continue
        elif isinstance(value, (list, dict, set, tuple)):
            continue
        out[key] = value
    return out


def hash_id(s: str) -> str:
    """Return a 16-char sha256 prefix of ``s``."""
    return str(get_rust_module().hash_id(s))


__all__ = ["MAX_STR_LEN", "redact", "looks_like_pii", "hash_id"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "analytics/redaction.py")
