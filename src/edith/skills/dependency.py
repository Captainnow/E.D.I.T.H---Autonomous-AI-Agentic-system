"""Dependency graph: cycle detection, topological sort, capability union (Rust)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Dict, List, Optional, Set

from edith._rust_bridge import get_rust_module

if TYPE_CHECKING:
    from edith.skills.types import SkillManifest


class DependencyCycleError(Exception):
    """Raised when a cycle is detected in the skill dependency graph."""

    def __init__(self, message: str, skills: Optional[Set[str]] = None) -> None:
        super().__init__(message)
        self.skills: Set[str] = skills if skills is not None else set()


class DepthExceededError(Exception):
    """Raised when the dependency depth exceeds the configured maximum."""


def _serialize_skills(skills: Dict[str, "SkillManifest"]) -> str:
    payload = {
        name: {
            "depends": list(manifest.depends),
            "step_skill_names": [
                step.skill_name for step in manifest.steps if step.skill_name
            ],
            "required_capabilities": list(manifest.required_capabilities),
        }
        for name, manifest in skills.items()
    }
    return json.dumps(payload)


def build_dependency_graph(skills: Dict[str, "SkillManifest"]) -> Dict[str, Set[str]]:
    """Build a directed graph of skill dependencies via Rust."""
    raw = get_rust_module().build_skill_dependency_graph(_serialize_skills(skills))
    return {name: set(deps) for name, deps in json.loads(raw).items()}


def validate_dependencies(
    skills: Dict[str, "SkillManifest"],
    *,
    max_depth: int = 5,
) -> List[str]:
    """Validate skill dependencies and return a topological order via Rust."""
    raw = get_rust_module().validate_skill_dependencies(
        _serialize_skills(skills), int(max_depth)
    )
    res = json.loads(raw)
    status = res["status"]
    if status == "ok":
        return list(res["order"])
    if status == "cycle":
        raise DependencyCycleError(res["message"], skills=set(res["skills"]))
    raise DepthExceededError(res["message"])


def compute_capability_union(
    skill_name: str,
    skills: Dict[str, "SkillManifest"],
) -> List[str]:
    """Compute transitive union of required_capabilities via Rust."""
    return list(
        get_rust_module().compute_skill_capability_union(
            skill_name, _serialize_skills(skills)
        )
    )


__all__ = [
    "DependencyCycleError",
    "DepthExceededError",
    "build_dependency_graph",
    "validate_dependencies",
    "compute_capability_union",
]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "skills/dependency.py")
