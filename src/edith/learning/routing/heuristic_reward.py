"""Heuristic reward function — weighted score from latency, cost, efficiency (Rust)."""

from __future__ import annotations

from typing import Any

from edith._rust_bridge import get_rust_module
from edith.learning._stubs import RewardFunction, RoutingContext


class HeuristicRewardFunction(RewardFunction):
    """Computes a scalar reward in ``[0, 1]`` using Rust ``HeuristicRewardFunction``."""

    def __init__(
        self,
        *,
        weight_latency: float = 0.4,
        weight_cost: float = 0.3,
        weight_efficiency: float = 0.3,
        max_latency: float = 30.0,
        max_cost: float = 0.01,
    ) -> None:
        self.weight_latency = weight_latency
        self.weight_cost = weight_cost
        self.weight_efficiency = weight_efficiency
        self.max_latency = max_latency
        self.max_cost = max_cost
        self._rust = get_rust_module().HeuristicRewardFunction(
            float(weight_latency),
            float(weight_cost),
            float(weight_efficiency),
            float(max_latency),
            float(max_cost),
        )

    def compute(
        self,
        context: RoutingContext,
        model_key: str,
        response: str,
        **kwargs: Any,
    ) -> float:
        return float(
            self._rust.compute(
                float(kwargs.get("latency_seconds", 0.0)),
                float(kwargs.get("cost_usd", 0.0)),
                int(kwargs.get("prompt_tokens", 0)),
                int(kwargs.get("completion_tokens", 0)),
            )
        )


__all__ = ["HeuristicRewardFunction"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "learning/routing/heuristic_reward.py")
