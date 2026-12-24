"""FLOPs estimation and Model FLOPs Utilization (MFU) computation (Rust-backed)."""

from __future__ import annotations

from edith._rust_bridge import get_rust_module

GPU_PEAK_TFLOPS_BF16: dict[str, float] = {
    "H100": 989.0,
    "H200": 989.0,
    "A100": 312.0,
    "A10G": 31.2,
    "L4": 30.3,
    "L40": 181.0,
    "L40S": 362.0,
    "T4": 65.1,
    "V100": 125.0,
    "4090": 82.6,
    "4080": 48.7,
    "3090": 35.6,
    "M3 Max": 14.2,
    "M3 Ultra": 27.0,
    "M4 Max": 18.0,
}

MODEL_PARAMS_B: dict[str, float] = {
    "qwen3:8b": 8.0,
    "qwen3:0.6b": 0.6,
    "qwen3:4b": 4.0,
    "llama-3.1-70b": 70.0,
    "llama-3.1-8b": 8.0,
    "mistral-7b": 7.0,
    "mixtral-8x7b": 47.0,
    "afm-3-core-advanced": 4.0,
    "afm-3-core": 3.0,
    "afm-3": 3.0,
}


def estimate_flops(
    model: str, input_tokens: int, output_tokens: int
) -> tuple[float, float]:
    """Estimate FLOPs for an inference pass (assumes KV caching)."""
    return get_rust_module().FlopsEstimator.estimate_flops(
        model, int(input_tokens), int(output_tokens)
    )


def estimate_flops_no_kv_cache(
    model: str, input_tokens: int, output_tokens: int
) -> tuple[float, float]:
    """Estimate FLOPs without KV caching (full recompute per token)."""
    return get_rust_module().FlopsEstimator.estimate_flops_no_kv_cache(
        model, int(input_tokens), int(output_tokens)
    )


def compute_mfu(
    flops: float, duration_s: float, gpu_name: str, num_gpus: int = 1
) -> float:
    """Compute Model FLOPs Utilization (percentage)."""
    return get_rust_module().FlopsEstimator.compute_mfu_pct(
        float(flops), float(duration_s), gpu_name, int(num_gpus)
    )


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "telemetry/flops.py")
