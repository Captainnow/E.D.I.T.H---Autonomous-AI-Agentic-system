"""SQLite-backed storage for optimization runs and trials (Rust-backed)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from edith._rust_bridge import get_rust_module
from edith.learning.optimize.types import (
    BenchmarkScore,
    OptimizationRun,
    SampleScore,
    SearchDimension,
    SearchSpace,
    TrialConfig,
    TrialFeedback,
    TrialResult,
)


def _search_space_to_dict(space: SearchSpace) -> Dict[str, Any]:
    return {
        "dimensions": [
            {
                "name": d.name,
                "dim_type": d.dim_type,
                "values": d.values,
                "low": d.low,
                "high": d.high,
                "description": d.description,
                "primitive": d.primitive,
            }
            for d in space.dimensions
        ],
        "fixed": space.fixed,
        "constraints": space.constraints,
    }


def _dict_to_search_space(data: Dict[str, Any]) -> SearchSpace:
    dims = [
        SearchDimension(
            name=d.get("name", ""),
            dim_type=d.get("dim_type", "categorical"),
            values=d.get("values", []),
            low=d.get("low"),
            high=d.get("high"),
            description=d.get("description", ""),
            primitive=d.get("primitive", ""),
        )
        for d in data.get("dimensions", [])
    ]
    return SearchSpace(
        dimensions=dims,
        fixed=data.get("fixed", {}),
        constraints=data.get("constraints", []),
    )


def _sample_score_to_dict(s: SampleScore) -> Dict[str, Any]:
    return {
        "record_id": s.record_id,
        "is_correct": s.is_correct,
        "score": s.score,
        "latency_seconds": s.latency_seconds,
        "prompt_tokens": s.prompt_tokens,
        "completion_tokens": s.completion_tokens,
        "cost_usd": s.cost_usd,
        "error": s.error,
        "ttft": s.ttft,
        "energy_joules": s.energy_joules,
        "power_watts": s.power_watts,
        "gpu_utilization_pct": s.gpu_utilization_pct,
        "throughput_tok_per_sec": s.throughput_tok_per_sec,
        "mfu_pct": s.mfu_pct,
        "mbu_pct": s.mbu_pct,
        "ipw": s.ipw,
        "ipj": s.ipj,
        "energy_per_output_token_joules": s.energy_per_output_token_joules,
        "throughput_per_watt": s.throughput_per_watt,
        "mean_itl_ms": s.mean_itl_ms,
    }


def _dict_to_sample_score(s: Dict[str, Any]) -> SampleScore:
    return SampleScore(
        record_id=s.get("record_id", ""),
        is_correct=s.get("is_correct"),
        score=s.get("score"),
        latency_seconds=s.get("latency_seconds", 0.0),
        prompt_tokens=s.get("prompt_tokens", 0),
        completion_tokens=s.get("completion_tokens", 0),
        cost_usd=s.get("cost_usd", 0.0),
        error=s.get("error"),
        ttft=s.get("ttft", 0.0),
        energy_joules=s.get("energy_joules", 0.0),
        power_watts=s.get("power_watts", 0.0),
        gpu_utilization_pct=s.get("gpu_utilization_pct", 0.0),
        throughput_tok_per_sec=s.get("throughput_tok_per_sec", 0.0),
        mfu_pct=s.get("mfu_pct", 0.0),
        mbu_pct=s.get("mbu_pct", 0.0),
        ipw=s.get("ipw", 0.0),
        ipj=s.get("ipj", 0.0),
        energy_per_output_token_joules=s.get(
            "energy_per_output_token_joules",
            0.0,
        ),
        throughput_per_watt=s.get("throughput_per_watt", 0.0),
        mean_itl_ms=s.get("mean_itl_ms", 0.0),
    )


def _trial_to_dict(trial: TrialResult) -> Dict[str, Any]:
    fb = trial.structured_feedback
    return {
        "trial_id": trial.trial_id,
        "config": {
            "trial_id": trial.config.trial_id,
            "params": trial.config.params,
            "reasoning": trial.config.reasoning,
        },
        "accuracy": trial.accuracy,
        "mean_latency_seconds": trial.mean_latency_seconds,
        "total_cost_usd": trial.total_cost_usd,
        "total_energy_joules": trial.total_energy_joules,
        "total_tokens": trial.total_tokens,
        "samples_evaluated": trial.samples_evaluated,
        "analysis": trial.analysis,
        "failure_modes": trial.failure_modes,
        "sample_scores": [_sample_score_to_dict(s) for s in trial.sample_scores],
        "structured_feedback": (
            {
                "summary_text": fb.summary_text,
                "failure_patterns": fb.failure_patterns,
                "primitive_ratings": fb.primitive_ratings,
                "suggested_changes": fb.suggested_changes,
                "target_primitive": fb.target_primitive,
            }
            if fb
            else None
        ),
        "per_benchmark": [
            {
                "benchmark": b.benchmark,
                "accuracy": b.accuracy,
                "mean_latency_seconds": b.mean_latency_seconds,
                "total_cost_usd": b.total_cost_usd,
                "total_energy_joules": b.total_energy_joules,
                "total_tokens": b.total_tokens,
                "samples_evaluated": b.samples_evaluated,
                "errors": b.errors,
                "weight": b.weight,
                "sample_scores": [],
            }
            for b in trial.per_benchmark
        ],
    }


def _dict_to_trial(data: Dict[str, Any]) -> TrialResult:
    cfg = data.get("config", {})
    trial_id = data.get("trial_id", cfg.get("trial_id", ""))
    raw_fb = data.get("structured_feedback")
    structured_feedback: Optional[TrialFeedback] = None
    if isinstance(raw_fb, dict) and raw_fb.get("summary_text", "") != "":
        structured_feedback = TrialFeedback(
            summary_text=raw_fb.get("summary_text", ""),
            failure_patterns=raw_fb.get("failure_patterns", []),
            primitive_ratings=raw_fb.get("primitive_ratings", {}),
            suggested_changes=raw_fb.get("suggested_changes", []),
            target_primitive=raw_fb.get("target_primitive", ""),
        )
    return TrialResult(
        trial_id=trial_id,
        config=TrialConfig(
            trial_id=trial_id,
            params=cfg.get("params", {}),
            reasoning=cfg.get("reasoning", ""),
        ),
        accuracy=data.get("accuracy", 0.0),
        mean_latency_seconds=data.get("mean_latency_seconds", 0.0),
        total_cost_usd=data.get("total_cost_usd", 0.0),
        total_energy_joules=data.get("total_energy_joules", 0.0),
        total_tokens=data.get("total_tokens", 0),
        samples_evaluated=data.get("samples_evaluated", 0),
        analysis=data.get("analysis", ""),
        failure_modes=data.get("failure_modes", []),
        sample_scores=[_dict_to_sample_score(s) for s in data.get("sample_scores", [])],
        structured_feedback=structured_feedback,
        per_benchmark=[
            BenchmarkScore(
                benchmark=b.get("benchmark", ""),
                accuracy=b.get("accuracy", 0.0),
                mean_latency_seconds=b.get("mean_latency_seconds", 0.0),
                total_cost_usd=b.get("total_cost_usd", 0.0),
                total_energy_joules=b.get("total_energy_joules", 0.0),
                total_tokens=b.get("total_tokens", 0),
                samples_evaluated=b.get("samples_evaluated", 0),
                errors=b.get("errors", 0),
                weight=b.get("weight", 1.0),
            )
            for b in data.get("per_benchmark", [])
        ],
    )


class OptimizationStore:
    """SQLite-backed storage for optimization runs and trials (Rust-backed)."""

    def __init__(self, db_path: Union[str, Path]) -> None:
        self._db_path = str(db_path)
        self._rust = get_rust_module().OptimizationStore(self._db_path)

    def save_run(self, run: OptimizationRun) -> None:
        """Persist an optimization run (insert or update)."""
        payload = {
            "run_id": run.run_id,
            "search_space": _search_space_to_dict(run.search_space),
            "trials": [],
            "best_trial": _trial_to_dict(run.best_trial) if run.best_trial else None,
            "best_recipe_path": run.best_recipe_path,
            "status": run.status,
            "optimizer_model": run.optimizer_model,
            "benchmark": run.benchmark,
            "benchmarks": run.benchmarks,
            "pareto_frontier": [_trial_to_dict(t) for t in run.pareto_frontier],
        }
        self._rust.save_run(json.dumps(payload))

    def get_run(self, run_id: str) -> Optional[OptimizationRun]:
        """Retrieve an optimization run by id, or ``None``."""
        raw = self._rust.get_run(run_id)
        if raw is None:
            return None
        data = json.loads(raw)
        trials = [_dict_to_trial(t) for t in data.get("trials", [])]
        raw_best = data.get("best_trial")
        best_trial = _dict_to_trial(raw_best) if isinstance(raw_best, dict) else None
        pareto_frontier = [_dict_to_trial(t) for t in data.get("pareto_frontier", [])]
        return OptimizationRun(
            run_id=data["run_id"],
            search_space=_dict_to_search_space(data.get("search_space", {})),
            trials=trials,
            best_trial=best_trial,
            best_recipe_path=data.get("best_recipe_path"),
            status=data.get("status", "running"),
            optimizer_model=data.get("optimizer_model", ""),
            benchmark=data.get("benchmark", ""),
            benchmarks=data.get("benchmarks", []),
            pareto_frontier=pareto_frontier,
        )

    def list_runs(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Return summary dicts of recent optimization runs."""
        return json.loads(self._rust.list_runs(limit))

    def save_trial(self, run_id: str, trial: TrialResult) -> None:
        """Persist a single trial result."""
        self._rust.save_trial(run_id, json.dumps(_trial_to_dict(trial)))

    def get_trials(self, run_id: str) -> List[TrialResult]:
        """Retrieve all trial results for a given run."""
        raw = self._rust.get_trials(run_id)
        return [_dict_to_trial(t) for t in json.loads(raw)]

    def journal_mode(self) -> str:
        """Return the active SQLite journal mode."""
        return self._rust.journal_mode()

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self._rust.close()


__all__ = ["OptimizationStore"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "learning/optimize/store.py")
