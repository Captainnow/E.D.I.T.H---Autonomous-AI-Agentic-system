"""The .eskill file: a learned skill in 15-45 KB, compiled in well under 50 ms.

Layout: b"ESK2" + zlib(msgpack({... "pool": [targets], "steps": [...]})).
Each distinct target (zone + UIA signature + picture + ORB descriptors, ~2 KB) is
stored once in the pool; a step names it by its pool index. Real sessions keep
returning to the same few controls, and zlib's 32 KB window can't see repeats
further apart than that: a 400-step session over 20 controls was 581 KB as ESK1
and is ~30 KB pooled, at zlib speed (lzma got close but compiled ~1.5x slower).
Pictures are raw WebP bytes and ORB descriptors raw bytes (msgpack bin), so
nothing is base64-bloated. ``load`` still reads ESK1 files.
No screen coordinates may appear anywhere: compile() refuses them.
"""

from __future__ import annotations

import re
import time
import zlib
from pathlib import Path
from typing import Any

MAGIC = b"ESK2"
VERSION = 2
MAGIC_V1 = b"ESK1"
_TARGET_KEYS = ("t", "from", "to")
# Keys that would mean a screen position slipped in.
COORD_KEYS = {
    "x",
    "y",
    "dx",
    "dy",
    "cx",
    "cy",
    "left",
    "top",
    "right",
    "bottom",
    "rect",
    "box",
    "pos",
    "position",
    "point",
    "pt",
    "coords",
    "coordinates",
    "xy",
    "width",
    "height",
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
        if (
            len(obj) in (2, 4)
            and all(isinstance(n, int) and not isinstance(n, bool) for n in obj)
            and path.endswith(("t.", "from.", "to."))
        ):
            raise CoordinateError(f"bare point/box in {path}")
        for i, v in enumerate(obj):
            assert_no_coordinates(v, f"{path}{i}.")


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:48] or "skill"


def params_of(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Typed text becomes a parameter the brain may change ("10 mm" -> "25 mm")."""
    return [
        {"step": i, "default": s["text"]}
        for i, s in enumerate(steps)
        if s["g"] == "text" and s.get("text")
    ]


def _pooled(steps: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[Any]]:
    """Steps with every target replaced by its index in a pool of distinct targets."""
    import msgpack

    pool: list[Any] = []
    seen: dict[bytes, int] = {}
    out = []
    for st in steps:
        st = dict(st)
        for k in _TARGET_KEYS:
            if isinstance(st.get(k), dict):
                key = msgpack.packb(st[k], use_bin_type=True)
                if key not in seen:
                    seen[key] = len(pool)
                    pool.append(st[k])
                st[k] = seen[key]
        out.append(st)
    return out, pool


def compile_skill(meta: dict[str, Any], steps: list[dict[str, Any]]) -> bytes:
    import msgpack

    assert_no_coordinates(
        {**meta, "steps": steps}
    )  # checked before targets become indexes
    refs, pool = _pooled(steps)
    obj = {
        "v": VERSION,
        **meta,
        "params": params_of(steps),
        "pool": pool,
        "steps": refs,
    }
    return MAGIC + zlib.compress(msgpack.packb(obj, use_bin_type=True), 6)


def load(data: bytes) -> dict[str, Any]:
    """Read an ESK2 (pooled) or ESK1 file; steps always come back with full targets."""
    import msgpack

    if data.startswith(MAGIC):
        body = data[len(MAGIC) :]
    elif data.startswith(MAGIC_V1):
        body = data[len(MAGIC_V1) :]
    else:
        raise ValueError("not an .eskill file")
    obj = msgpack.unpackb(zlib.decompress(body), raw=False, strict_map_key=False)
    pool = obj.pop("pool", None)
    if pool is not None:
        for st in obj["steps"]:
            for k in _TARGET_KEYS:
                if isinstance(st.get(k), int):
                    st[k] = pool[st[k]]
    return obj


def write(
    folder: Path, meta: dict[str, Any], steps: list[dict[str, Any]]
) -> tuple[Path, int, float]:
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
