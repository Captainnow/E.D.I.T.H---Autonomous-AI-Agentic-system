"""SkillParser — strict spec validation + tolerant field mapping (Rust-backed)."""

from __future__ import annotations

import json
import logging
from typing import Any, Dict

from edith._rust_bridge import get_rust_module
from edith.skills.types import SkillManifest

LOGGER = logging.getLogger(__name__)

MAX_NAME_LENGTH = 64
MAX_DESCRIPTION_LENGTH = 1024
MAX_COMPATIBILITY_LENGTH = 500

SPEC_FIELDS = frozenset(
    {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
)

FIELD_MAPPING: Dict[str, tuple[str, str]] = {
    "version": ("field", "version"),
    "author": ("field", "author"),
    "tags": ("field", "tags"),
    "depends": ("field", "depends"),
    "required_capabilities": ("field", "required_capabilities"),
    "user_invocable": ("field", "user_invocable"),
    "disable_model_invocation": ("field", "disable_model_invocation"),
    "platforms": ("openjarvis_meta", "platforms"),
    "prerequisites": ("openjarvis_meta", "prerequisites"),
}


class SkillParseError(ValueError):
    """Raised when a skill frontmatter cannot be parsed."""


class SkillParser:
    """Parse SKILL.md frontmatter into a SkillManifest via Rust."""

    def parse_frontmatter(
        self,
        frontmatter: Dict[str, Any],
        *,
        markdown_content: str = "",
    ) -> SkillManifest:
        """Validate and normalize frontmatter via Rust."""
        try:
            raw = get_rust_module().parse_skill_frontmatter(json.dumps(frontmatter))
        except ValueError as exc:
            raise SkillParseError(str(exc)) from exc

        data = json.loads(raw)
        manifest = SkillManifest(
            name=data["name"],
            description=data["description"],
            markdown_content=markdown_content,
        )
        for attr, value in data.get("fields", {}).items():
            setattr(manifest, attr, value)
        for key in data.get("unmapped_keys", []):
            LOGGER.warning(
                "Unmapped frontmatter field '%s' in skill '%s' "
                "(value preserved in metadata.openjarvis.original_frontmatter)",
                key,
                manifest.name,
            )
        manifest.metadata = data.get("metadata", {})
        return manifest


__all__ = ["SkillParseError", "SkillParser", "SPEC_FIELDS", "FIELD_MAPPING"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "skills/parser.py")
