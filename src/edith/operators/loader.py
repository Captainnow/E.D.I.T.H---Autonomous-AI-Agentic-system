"""Operator loader — load operator manifests from TOML files (Rust TOML parser)."""

from __future__ import annotations

import json
from pathlib import Path

from edith._rust_bridge import get_rust_module
from edith.operators.types import OperatorManifest


def load_operator(path: str | Path) -> OperatorManifest:
    """Load an operator manifest from a TOML file via Rust."""
    path = Path(path)
    rust_recipe = get_rust_module().load_recipe(path.read_text(encoding="utf-8"))
    data = json.loads(rust_recipe.to_json())
    op_data = data.get("operator", {}) if isinstance(data.get("operator"), dict) else {}
    agent_data = (
        op_data.get("agent", {}) if isinstance(op_data.get("agent"), dict) else {}
    )

    system_prompt = data.get("system_prompt") or ""
    system_prompt_path = agent_data.get(
        "system_prompt_path",
        op_data.get("system_prompt_path", ""),
    )
    if not system_prompt and system_prompt_path:
        prompt_path = Path(system_prompt_path)
        if not prompt_path.is_absolute():
            prompt_path = path.parent / prompt_path
        if prompt_path.exists():
            system_prompt = prompt_path.read_text(encoding="utf-8")

    return OperatorManifest(
        id=op_data.get("id", path.stem),
        name=data.get("name") or path.stem,
        version=data.get("version") or "0.1.0",
        description=data.get("description") or "",
        author=op_data.get("author", ""),
        tools=list(data.get("tools") or []),
        system_prompt=system_prompt,
        system_prompt_path=system_prompt_path,
        max_turns=data.get("max_turns") if data.get("max_turns") is not None else 20,
        temperature=(
            data.get("temperature") if data.get("temperature") is not None else 0.3
        ),
        schedule_type=data.get("schedule_type") or "interval",
        schedule_value=str(data.get("schedule_value") or "300"),
        metrics=op_data.get("metrics", []),
        required_capabilities=list(data.get("required_capabilities") or []),
        settings=op_data.get("settings", {}),
        metadata=op_data.get("metadata", {}),
    )


__all__ = ["load_operator"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "operators/loader.py")
