"""Query complexity analyzer — scores queries and suggests token budgets (Rust)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Optional

from edith._rust_bridge import get_rust_module
from edith.core.types import RoutingContext
from edith.learning._stubs import QueryAnalyzer


@dataclass(frozen=True)
class ComplexityResult:
    """Output of the complexity analysis."""

    score: float  # 0.0–1.0
    tier: str
    suggested_max_tokens: int
    signals: dict


def score_complexity(query: str) -> ComplexityResult:
    """Score a query's complexity from 0.0 (trivial) to 1.0 (very complex) via Rust."""
    data = json.loads(get_rust_module().score_complexity(query))
    return ComplexityResult(
        score=float(data["score"]),
        tier=data["tier"],
        suggested_max_tokens=int(data["suggested_max_tokens"]),
        signals=dict(data["signals"]),
    )


def is_thinking_model(model_name: str) -> bool:
    """Return True if the model is known to use internal chain-of-thought."""
    return bool(get_rust_module().is_thinking_model(model_name))


def adjust_tokens_for_model(suggested: int, model_name: Optional[str] = None) -> int:
    """Multiply the token budget when the target is a thinking model."""
    return int(get_rust_module().adjust_tokens_for_model(int(suggested), model_name))


class ComplexityQueryAnalyzer(QueryAnalyzer):
    """Query analyzer that produces a complexity-aware RoutingContext."""

    def analyze(self, query: str, **kwargs: object) -> RoutingContext:
        urgency = kwargs.get("urgency", 0.5)
        if not isinstance(urgency, (int, float)):
            urgency = 0.5
        model_name = kwargs.get("model")
        if not isinstance(model_name, str):
            model_name = None

        result = score_complexity(query)
        tokens = adjust_tokens_for_model(result.suggested_max_tokens, model_name)

        return RoutingContext(
            query=query,
            query_length=len(query),
            has_code=result.signals.get("has_code", False),
            has_math=result.signals.get("has_math", False),
            has_reasoning=result.signals.get("has_reasoning", False),
            urgency=float(urgency),
            complexity_score=result.score,
            suggested_max_tokens=tokens,
            metadata={"complexity_tier": result.tier, "signals": result.signals},
        )


__all__ = [
    "ComplexityQueryAnalyzer",
    "ComplexityResult",
    "adjust_tokens_for_model",
    "is_thinking_model",
    "score_complexity",
]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "learning/routing/complexity.py")
