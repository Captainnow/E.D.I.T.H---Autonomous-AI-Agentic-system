"""Agent template loader — load pre-configured agent manifests (Rust TOML parser)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from edith._rust_bridge import get_rust_module
from edith.core.paths import get_config_dir


@dataclass(slots=True)
class AgentTemplate:
    """A pre-configured agent manifest loaded from a TOML template."""

    name: str
    description: str = ""
    system_prompt: str = ""
    agent_type: str = "simple"
    tools: List[str] = field(default_factory=list)
    max_turns: int = 10
    temperature: float = 0.7


def load_template(path: str | Path) -> AgentTemplate:
    """Load an agent template from a TOML file using the Rust parser."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Template file not found: {path}")

    tpl = get_rust_module().load_template(path.read_text(encoding="utf-8"))
    return AgentTemplate(
        name=tpl.name or path.stem,
        description=tpl.description,
        system_prompt=tpl.system_prompt,
        agent_type=tpl.agent_type,
        tools=list(tpl.tools),
        max_turns=tpl.max_turns,
        temperature=tpl.temperature,
    )


def _builtin_templates_dir() -> Path:
    """Return the path to the built-in templates shipped with the package."""
    return Path(__file__).resolve().parent / "data"


def _user_templates_dir() -> Path:
    """Return the path to user-defined templates (~/.edith/templates/agents/)."""
    return get_config_dir() / "templates" / "agents"


def discover_templates(
    extra_dirs: Optional[List[str | Path]] = None,
) -> List[AgentTemplate]:
    """Discover and load all agent templates from known directories.

    Search order:
    1. Built-in templates shipped with the package (``templates/data/``).
    2. User templates at ``~/.edith/templates/agents/``.
    3. Any additional directories supplied via *extra_dirs*.

    Returns a list of :class:`AgentTemplate` instances sorted by name.
    """
    dirs: List[Path] = [_builtin_templates_dir(), _user_templates_dir()]
    if extra_dirs:
        dirs.extend(Path(d) for d in extra_dirs)

    seen: Dict[str, AgentTemplate] = {}
    for directory in dirs:
        if not directory.is_dir():
            continue
        for toml_path in sorted(directory.glob("*.toml")):
            tpl = load_template(toml_path)
            # Later directories override earlier ones (user overrides builtin).
            seen[tpl.name] = tpl

    return sorted(seen.values(), key=lambda t: t.name)


__all__ = ["AgentTemplate", "discover_templates", "load_template"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "templates/agent_templates.py")
