"""The .eskill file: a learned skill in 15-45 KB, compiled in well under 50 ms.

Layout: b"ESK1" + zlib(msgpack({...})). Pictures are stored as raw WebP bytes
and ORB descriptors as raw bytes (msgpack bin), so nothing is base64-bloated.
No screen coordinates may appear anywhere: compile() refuses them.
"""

from __future__ import annotations

import re
import time
import zlib
from pathlib import Path
from typing import Any

MAGIC = b"ESK1"
VERSION = 1
# Keys that would mean a screen position slipped in.
COORD_KEYS = {
    "x", "y", "dx", "dy", "cx", "cy", "left", "top", "right", "bottom", "rect", "box",
    "pos", "position", "point", "pt", "coords", "coordinates", "xy", "width", "height",
}


class CoordinateError(ValueError):
    pass


def assert_no_coordinates(obj: Any, path: str = "") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in COORD_KEYS:
                raise CoordinateError(f"screen coordinate field {path}{k!r} in a skill")
            assert_no_coordinates(v, f"{path}{k}.")
    elif isinstance(obj, (list, tuple)):
        if len(obj) in (2, 4) and all(isinstance(n, int) and not isinstance(n, bool) for n in obj) and path.endswith(("t.", "from.", "to.")):
            raise CoordinateError(f"bare point/box in {path}")
        for i, v in enumerate(obj):
            assert_no_coordinates(v, f"{path}{i}.")


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:48] or "skill"


def params_of(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Typed text becomes a parameter the brain may change ("10 mm" -> "25 mm")."""
    return [{"step": i, "default": s["text"]} for i, s in enumerate(steps) if s["g"] == "text" and s.get("text")]


def compile_skill(meta: dict[str, Any], steps: list[dict[str, Any]]) -> bytes:
    import msgpack

    obj = {"v": VERSION, **meta, "params": params_of(steps), "steps": steps}
    assert_no_coordinates(obj)
    return MAGIC + zlib.compress(msgpack.packb(obj, use_bin_type=True), 6)


def load(data: bytes) -> dict[str, Any]:
    import msgpack

    if not data.startswith(MAGIC):
        raise ValueError("not an .eskill file")
    return msgpack.unpackb(zlib.decompress(data[len(MAGIC):]), raw=False, strict_map_key=False)


def write(folder: Path, meta: dict[str, Any], steps: list[dict[str, Any]]) -> tuple[Path, int, float]:
    """Compile and save. Returns (file, bytes, milliseconds spent compiling)."""
    t0 = time.perf_counter()
    data = compile_skill(meta, steps)
    ms = (time.perf_counter() - t0) * 1000
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{slug(meta['name'])}.eskill"
    n = 2
    while path.exists():
        path = folder / f"{slug(meta['name'])}-{n}.eskill"
        n += 1
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return path, len(data), ms
