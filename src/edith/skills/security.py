"""Skill security — capability validation and trust tiers (Rust-backed)."""

from __future__ import annotations

from enum import Enum
from typing import List, Set

from edith._rust_bridge import get_rust_module
from edith.skills.types import SkillManifest

DANGEROUS_CAPABILITIES: frozenset[str] = frozenset(
    {"shell:execute", "network:listen", "filesystem:write"}
)


class TrustTier(str, Enum):
    """Trust tier for a skill, ordered from most to least trusted."""

    BUNDLED = "bundled"
    INDEXED = "indexed"
    WORKSPACE = "workspace"
    UNREVIEWED = "unreviewed"


def classify_trust_tier(
    *,
    is_bundled: bool = False,
    is_workspace: bool = False,
    has_signature: bool = False,
    in_index: bool = False,
) -> TrustTier:
    """Return the trust tier for a skill based on its provenance via Rust."""
    tier = get_rust_module().classify_skill_trust_tier(
        bool(is_bundled),
        bool(is_workspace),
        bool(has_signature),
        bool(in_index),
    )
    return TrustTier(tier)


def validate_capabilities(manifest: SkillManifest, allowed: Set[str]) -> List[str]:
    """Return capabilities required by *manifest* not present in *allowed*."""
    return list(
        get_rust_module().validate_skill_capabilities(
            list(manifest.required_capabilities),
            list(allowed),
        )
    )


def has_dangerous_capabilities(manifest: SkillManifest) -> List[str]:
    """Return dangerous capabilities required by *manifest* via Rust."""
    return list(
        get_rust_module().has_dangerous_skill_capabilities(
            list(manifest.required_capabilities)
        )
    )


__all__ = [
    "DANGEROUS_CAPABILITIES",
    "TrustTier",
    "classify_trust_tier",
    "validate_capabilities",
    "has_dangerous_capabilities",
]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "skills/security.py")
