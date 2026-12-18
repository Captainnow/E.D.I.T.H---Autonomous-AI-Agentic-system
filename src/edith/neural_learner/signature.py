"""What a step's target *is*, without where it is: UIA fields + a tiny picture."""

from __future__ import annotations

import io
from typing import Any

PATCH = 64  # stored picture side (px)
CROP = 128  # what is cut around the pointer before shrinking to PATCH
ORB_N = 32  # strongest ORB keypoints kept


def dhash(img) -> int:
    """64-bit difference hash of a PIL image (robust to scale and small shifts)."""
    from PIL import Image

    g = img.convert("L").resize((9, 8), Image.BILINEAR)
    px = g.tobytes()
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (px[row * 9 + col] > px[row * 9 + col + 1])
    return bits


def hamming(a: int, b: int) -> int:
    return bin((a ^ b) & (2**64 - 1)).count("1")


def webp(img, quality: int = 85) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    img.convert("RGB").resize((PATCH, PATCH), Image.LANCZOS).save(
        out, "WEBP", quality=quality, method=4
    )
    return out.getvalue()


def orb_detector(n: int):
    """The same ORB settings when learning and when replaying, or descriptors never match."""
    import cv2

    return cv2.ORB_create(nfeatures=n, edgeThreshold=8, patchSize=15, fastThreshold=10)


def orb(img) -> bytes:
    """Top-32 ORB descriptors of the crop (32 bytes each), or b"" without OpenCV."""
    try:
        import numpy as np
    except Exception:
        return b""
    gray = np.asarray(img.convert("L"))
    det = orb_detector(ORB_N)
    kps, des = det.detectAndCompute(gray, None)
    if des is None:
        return b""
    order = sorted(range(len(kps)), key=lambda i: -kps[i].response)[:ORB_N]
    return des[order].tobytes()


def visual(crop) -> dict[str, Any]:
    """The picture signature of a CROP x CROP image around the pointer."""
    return {"p": webp(crop), "h": dhash(crop), "o": orb(crop)}


def uia(control: Any, *, secret: bool = False) -> dict[str, Any]:
    """The control's identity from UI Automation. Never its rectangle."""

    def get(fn, default=""):
        try:
            v = fn()
            return v if v is not None else default
        except Exception:
            return default

    sig: dict[str, Any] = {
        "aid": get(lambda: control.AutomationId)[:80],
        "name": get(lambda: control.Name)[:80],
        "ct": get(lambda: control.ControlTypeName),
        "cls": get(lambda: control.ClassName)[:60],
    }
    if not secret and not get(lambda: control.IsPassword, False):
        val = get(lambda: control.GetValuePattern().Value)
        if val and len(val) <= 80:
            sig["val"] = val
    parent = get(lambda: control.GetParentControl(), None)
    if parent is not None:
        sig["parent"] = (
            f"{get(lambda: parent.ControlTypeName)}:{get(lambda: parent.Name)[:40]}"
        )
        try:
            same = [c for c in parent.GetChildren() if c.ControlTypeName == sig["ct"]]
            sig["sib"] = next(
                (
                    i
                    for i, c in enumerate(same)
                    if c.NativeWindowHandle == control.NativeWindowHandle
                    and c.Name == sig["name"]
                    and c.AutomationId == sig["aid"]
                ),
                -1,
            )
        except Exception:
            sig["sib"] = -1
    return {k: v for k, v in sig.items() if v not in ("", None)}


def label(sig: dict[str, Any]) -> str:
    """A short human name for the HUD badge: "Create > Extrude"."""
    name = sig.get("name") or sig.get("aid") or sig.get("ct", "").replace("Control", "")
    parent = sig.get("parent", "").split(":", 1)[-1]
    return f"{parent} > {name}" if parent and parent != name else name


def uia_score(want: dict[str, Any], have: dict[str, Any]) -> float:
    """0..1: how well a live control matches a stored signature."""
    score = 0.0
    if want.get("aid") and want["aid"] == have.get("aid"):
        score += 0.45
    if want.get("name") and want["name"] == have.get("name"):
        score += 0.3
    if want.get("ct") == have.get("ct"):
        score += 0.1
    if want.get("cls") and want["cls"] == have.get("cls"):
        score += 0.05
    if want.get("parent") and want["parent"] == have.get("parent"):
        score += 0.07
    if "sib" in want and want.get("sib") == have.get("sib"):
        score += 0.03
    return min(score, 1.0)
