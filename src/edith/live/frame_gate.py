"""Change-gated frame helpers adapted from Freefall (MIT).

Compares tiny 96x60 grayscale thumbnails so unchanged screens skip redundant
encoding, transport, and VLM calls while a heartbeat guarantees freshness.
"""

from __future__ import annotations

import io
from typing import Any

THUMB = (96, 60)


def fit_size(width: int, height: int, max_edge: int) -> tuple[int, int]:
    """Scale *(width, height)* so the longest edge is at most *max_edge*."""
    long_edge = max(width, height)
    if long_edge <= max_edge:
        return width, height
    s = max_edge / long_edge
    return max(1, round(width * s)), max(1, round(height * s))


def downscale(img: Any, max_edge: int) -> Any:
    """Downscale a PIL image while preserving aspect ratio (never upscales)."""
    from PIL import Image

    size = fit_size(img.width, img.height, max_edge)
    if size == img.size:
        return img
    return img.resize(size, Image.Resampling.BILINEAR)


def encode_jpeg(img: Any, quality: int = 70) -> bytes:
    """Encode a PIL image as RGB JPEG bytes."""
    if img.mode != "RGB":
        img = img.convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=False)
    return buf.getvalue()


def thumbnail(img: Any) -> Any:
    """Shrink a PIL image to a 96x60 grayscale thumbnail for fast diffing."""
    from PIL import Image

    return img.convert("L").resize(THUMB, Image.Resampling.BILINEAR)


def diff_score(a: Any | None, b: Any) -> float:
    """Mean absolute pixel difference of two grayscale thumbnails (0..255)."""
    if a is None:
        return 255.0
    from PIL import ImageChops, ImageStat

    return float(ImageStat.Stat(ImageChops.difference(a, b)).mean[0])


def screen_changed(
    before: Any, after: Any, threshold: float = 1.5
) -> tuple[bool, float]:
    """Fast local before/after comparison returning *(changed, diff_score)*."""
    score = diff_score(thumbnail(before), thumbnail(after))
    return score >= threshold, score


class ChangeGate:
    """Keep a frame when it differs enough from the last kept frame, or when
    *heartbeat_s* has passed so callers never act on a stale screen view."""

    def __init__(self, threshold: float = 1.5, heartbeat_s: float = 2.0):
        self.threshold = threshold
        self.heartbeat_s = heartbeat_s
        self.last_thumb: Any | None = None
        self.last_kept_t: float | None = None

    def check(self, img: Any, t: float) -> tuple[bool, bool, float]:
        """Return *(keep, changed, score)* for *img* captured at time *t*."""
        th = thumbnail(img)
        score = diff_score(self.last_thumb, th)
        changed = score >= self.threshold
        heartbeat = (
            self.last_kept_t is None or (t - self.last_kept_t) >= self.heartbeat_s
        )
        keep = changed or heartbeat
        if keep:
            self.last_thumb = th
            self.last_kept_t = t
        return keep, changed, score
