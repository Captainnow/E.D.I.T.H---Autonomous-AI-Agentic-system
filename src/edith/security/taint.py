"""Taint tracking — information flow control (Rust-backed regex & policy)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, FrozenSet, Optional, Set

from edith._rust_bridge import get_rust_module


class TaintLabel(str, Enum):
    """Labels for tainted data."""

    PII = "pii"
    SECRET = "secret"
    USER_PRIVATE = "user_private"
    EXTERNAL = "external"


@dataclass(frozen=True)
class TaintSet:
    """Immutable set of taint labels attached to data."""

    labels: FrozenSet[TaintLabel] = field(default_factory=frozenset)

    def union(self, other: TaintSet) -> TaintSet:
        """Merge two taint sets."""
        return TaintSet(labels=self.labels | other.labels)

    def has(self, label: TaintLabel) -> bool:
        """Check if a specific label is present."""
        return label in self.labels

    def __bool__(self) -> bool:
        return bool(self.labels)

    @classmethod
    def from_labels(cls, *labels: TaintLabel) -> TaintSet:
        """Create from one or more labels."""
        return cls(labels=frozenset(labels))


# Sink policy mirror (authoritative check executes in Rust `check_taint_labels`).
SINK_POLICY: Dict[str, Set[TaintLabel]] = {
    "web_search": {TaintLabel.PII, TaintLabel.SECRET},
    "http_request": {TaintLabel.PII, TaintLabel.SECRET},
    "channel_send": {TaintLabel.SECRET},
    "channel_tools": {TaintLabel.SECRET},
    "code_interpreter": {TaintLabel.SECRET},
    "file_write": {TaintLabel.SECRET},
}


def check_taint(tool_name: str, taint: TaintSet) -> Optional[str]:
    """Check if *taint* labels violate the sink policy via Rust."""
    return get_rust_module().check_taint_labels(
        tool_name, [label.value for label in taint.labels]
    )


def declassify(taint: TaintSet, remove: TaintLabel, reason: str) -> TaintSet:
    """Remove a taint label with an explicit reason (for audit)."""
    _ = reason
    return TaintSet(labels=taint.labels - {remove})


def auto_detect_taint(text: str) -> TaintSet:
    """Auto-detect taint labels in text content via Rust compiled regexes."""
    detected = get_rust_module().auto_detect_taint_labels(text)
    return TaintSet(labels=frozenset(TaintLabel(label) for label in detected))


def propagate_taint(
    input_taint: TaintSet,
    output_text: str,
) -> TaintSet:
    """Propagate taint: union of input taint with auto-detected output taint."""
    return input_taint.union(auto_detect_taint(output_text))


__all__ = [
    "SINK_POLICY",
    "TaintLabel",
    "TaintSet",
    "auto_detect_taint",
    "check_taint",
    "declassify",
    "propagate_taint",
]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "security/taint.py")
