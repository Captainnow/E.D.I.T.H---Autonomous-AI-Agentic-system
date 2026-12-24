"""Recipe loader — load and resolve TOML recipe files.

Recipes are the universal composition format for EDITH.  Each recipe
specifies all five primitives (Intelligence, Engine, Agent, Tools, Learning)
and carries a ``kind`` that determines its lifecycle:

* ``"discrete"`` — one-shot or benchmark-oriented agents
* ``"operator"`` — persistent, scheduled agents
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from edith._rust_bridge import get_rust_module
from edith.core.paths import get_config_dir

# Built-in recipes directory (package data)
_PROJECT_RECIPES_DIR = Path(__file__).resolve().parent / "data"
_PROJECT_OPERATORS_DIR = _PROJECT_RECIPES_DIR / "operators"
# User-level directories
_USER_RECIPES_DIR = get_config_dir() / "recipes"
_USER_OPERATORS_DIR = get_config_dir() / "operators"


@dataclass(slots=True)
class Recipe:
    """A composable primitive configuration loaded from TOML.

    Covers both *discrete* agents (benchmarking / one-shot) and *operator*
    agents (persistent / scheduled) through the ``kind`` field.
    """

    name: str
    description: str = ""
    version: str = "0.1.0"
    kind: str = "discrete"  # "discrete" | "operator"

    # Intelligence
    model: Optional[str] = None
    quantization: Optional[str] = None
    provider: Optional[str] = None

    # Engine
    engine_key: Optional[str] = None

    # Agent
    agent_type: Optional[str] = None
    max_turns: Optional[int] = None
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None
    tools: List[str] = field(default_factory=list)
    system_prompt: Optional[str] = None
    system_prompt_path: Optional[str] = None

    # Learning
    routing_policy: Optional[str] = None
    agent_policy: Optional[str] = None

    # Eval (discrete agents)
    eval_suites: List[str] = field(default_factory=list)
    eval_benchmarks: List[str] = field(default_factory=list)
    eval_backend: Optional[str] = None
    eval_max_samples: Optional[int] = None
    eval_judge_model: Optional[str] = None

    # Schedule (operators)
    schedule_type: Optional[str] = None
    schedule_value: Optional[str] = None

    # Channels (operators)
    channels: List[str] = field(default_factory=list)

    # Security
    required_capabilities: List[str] = field(default_factory=list)

    # Raw TOML data for forward-compat
    raw: Dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------------ #
    # Conversion helpers
    # ------------------------------------------------------------------ #

    def to_builder_kwargs(self) -> Dict[str, Any]:
        """Convert recipe fields to kwargs for SystemBuilder/EDITH.

        Returns a dict with only the non-None fields, keyed to match
        the SystemBuilder fluent API or EDITH constructor parameters.
        """
        kwargs: Dict[str, Any] = {}
        if self.model is not None:
            kwargs["model"] = self.model
        if self.engine_key is not None:
            kwargs["engine_key"] = self.engine_key
        if self.agent_type is not None:
            kwargs["agent"] = self.agent_type
        if self.tools:
            kwargs["tools"] = self.tools
        if self.temperature is not None:
            kwargs["temperature"] = self.temperature
        if self.max_turns is not None:
            kwargs["max_turns"] = self.max_turns
        prompt = self.system_prompt
        if prompt is None and self.system_prompt_path is not None:
            p = Path(self.system_prompt_path)
            if p.exists():
                prompt = p.read_text(encoding="utf-8")
        if prompt is not None:
            kwargs["system_prompt"] = prompt
        if self.routing_policy is not None:
            kwargs["routing_policy"] = self.routing_policy
        if self.agent_policy is not None:
            kwargs["agent_policy"] = self.agent_policy
        if self.quantization is not None:
            kwargs["quantization"] = self.quantization
        if self.provider is not None:
            kwargs["provider"] = self.provider
        if self.eval_suites:
            kwargs["eval_suites"] = self.eval_suites
        return kwargs

    def to_eval_suite(
        self,
        benchmarks: Optional[List[str]] = None,
        max_samples: Optional[int] = None,
        judge_model: Optional[str] = None,
    ) -> Any:
        """Convert this recipe into an ``EvalSuiteConfig``.

        Uses the recipe's model/engine as the single ``[[models]]`` entry
        and the recipe's benchmarks (or *benchmarks* override) as
        ``[[benchmarks]]``, inheriting agent type and tools.
        """
        from edith.recipes.composer import recipe_to_eval_suite

        return recipe_to_eval_suite(
            self,
            benchmarks=benchmarks,
            max_samples=max_samples,
            judge_model=judge_model,
        )

    def to_operator_manifest(self) -> Any:
        """Convert this recipe into an ``OperatorManifest``."""
        from edith.recipes.composer import recipe_to_operator

        return recipe_to_operator(self)


# ------------------------------------------------------------------ #
# TOML loader
# ------------------------------------------------------------------ #


def load_recipe(path: str | Path) -> Recipe:
    """Load a recipe from a TOML file using the Rust parser."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Recipe file not found: {path}")

    rust_recipe = get_rust_module().load_recipe(path.read_text(encoding="utf-8"))
    data = json.loads(rust_recipe.to_json())

    # Raw TOML sections preserved at top level by Rust serde flatten
    known_keys = {
        "name",
        "description",
        "version",
        "kind",
        "model",
        "quantization",
        "provider",
        "engine_key",
        "agent_type",
        "max_turns",
        "temperature",
        "max_tokens",
        "tools",
        "system_prompt",
        "routing_policy",
        "agent_policy",
        "eval_suites",
        "eval_benchmarks",
        "schedule_type",
        "schedule_value",
        "channels",
        "required_capabilities",
    }
    raw = {k: v for k, v in data.items() if k not in known_keys}
    agent_sec = raw.get("agent", {}) if isinstance(raw.get("agent"), dict) else {}
    eval_sec = raw.get("eval", {}) if isinstance(raw.get("eval"), dict) else {}
    op_sec = raw.get("operator", {}) if isinstance(raw.get("operator"), dict) else {}
    op_agent = op_sec.get("agent", {}) if isinstance(op_sec.get("agent"), dict) else {}

    system_prompt = data.get("system_prompt")
    system_prompt_path = agent_sec.get("system_prompt_path") or op_agent.get(
        "system_prompt_path", op_sec.get("system_prompt_path")
    )
    if not system_prompt and system_prompt_path:
        prompt_p = Path(system_prompt_path)
        if not prompt_p.is_absolute():
            prompt_p = path.parent / prompt_p
        if prompt_p.exists():
            system_prompt = prompt_p.read_text(encoding="utf-8")
            system_prompt_path = str(prompt_p)

    # Rust's #[serde(flatten)] raw map shares the "channels" key with the
    # [channels] TOML section table, so handle both shapes cleanly.
    raw_channels = data.get("channels")
    if isinstance(raw_channels, dict):
        channels = list(raw_channels.get("output") or [])
    else:
        channels = list(raw_channels or [])
    if isinstance(raw_channels, dict):
        raw["channels"] = raw_channels

    return Recipe(
        name=data.get("name") or path.stem,
        description=data.get("description") or "",
        version=data.get("version") or "0.1.0",
        kind=data.get("kind") or "discrete",
        model=data.get("model"),
        quantization=data.get("quantization"),
        provider=data.get("provider"),
        engine_key=data.get("engine_key"),
        agent_type=data.get("agent_type"),
        max_turns=data.get("max_turns"),
        temperature=data.get("temperature"),
        max_tokens=data.get("max_tokens"),
        tools=list(data.get("tools") or []),
        system_prompt=system_prompt,
        system_prompt_path=system_prompt_path or None,
        routing_policy=data.get("routing_policy"),
        agent_policy=data.get("agent_policy"),
        eval_suites=list(data.get("eval_suites") or []),
        eval_benchmarks=list(data.get("eval_benchmarks") or []),
        eval_backend=eval_sec.get("backend"),
        eval_max_samples=eval_sec.get("max_samples"),
        eval_judge_model=eval_sec.get("judge_model"),
        schedule_type=data.get("schedule_type"),
        schedule_value=data.get("schedule_value"),
        channels=channels,
        required_capabilities=list(data.get("required_capabilities") or []),
        raw=raw,
    )


# ------------------------------------------------------------------ #
# Discovery
# ------------------------------------------------------------------ #


def discover_recipes(
    extra_dirs: Optional[List[str | Path]] = None,
    *,
    kind: Optional[str] = None,
) -> List[Recipe]:
    """Discover all TOML recipes from known directories.

    Search order (later entries override earlier ones by name):
    1. Project ``recipes/data/`` directory (discrete recipes)
    2. Project ``recipes/data/operators/`` directory (operator recipes)
    3. User ``~/.edith/recipes/`` directory
    4. User ``~/.edith/operators/`` directory
    5. Any additional directories in *extra_dirs*

    Args:
        extra_dirs: Additional directories to scan.
        kind: If set, filter to only "discrete" or "operator" recipes.
    """
    dirs: List[Path] = [
        _PROJECT_RECIPES_DIR,
        _PROJECT_OPERATORS_DIR,
        _USER_RECIPES_DIR,
        _USER_OPERATORS_DIR,
    ]
    if extra_dirs:
        dirs.extend(Path(d) for d in extra_dirs)

    recipes: Dict[str, Recipe] = {}
    for d in dirs:
        if not d.is_dir():
            continue
        for toml_path in sorted(d.glob("*.toml")):
            try:
                recipe = load_recipe(toml_path)
                if kind is None or recipe.kind == kind:
                    recipes[recipe.name] = recipe
            except Exception:
                continue

    return list(recipes.values())


def resolve_recipe(name: str) -> Optional[Recipe]:
    """Find a recipe by name from all known directories.

    Returns ``None`` if no recipe with the given name is found.
    """
    for recipe in discover_recipes():
        if recipe.name == name:
            return recipe
    return None


__all__ = ["Recipe", "discover_recipes", "load_recipe", "resolve_recipe"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "recipes/loader.py")
