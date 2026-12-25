"""Live conversation settings, in ~/.edith/live.json (read by the server, desktop app and HUD).

voice_interrupt  True: talking over EDITH stops her (while she's awake).
                 False: only a tap (HUD Interrupt, Ctrl+Alt+I, the tray) or her name does.
quick_ack        True: if an answer takes over 2.5 s to start, she says "One moment, sir" first.
listening_sounds True: a soft "Mm-hm" when you pause mid-sentence (off by default: with
                 loud speakers the mic can hear it).
awake_min        after "Hey Edith", how many minutes of real silence before she sleeps.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {
    "voice_interrupt": True,
    "quick_ack": True,
    "listening_sounds": False,
    "awake_min": 10,
}
SWITCHES = ("voice_interrupt", "quick_ack", "listening_sounds")
AWAKE_MIN, AWAKE_MAX = 1, 120
_LOCK = threading.Lock()
_CACHE: dict[str, Any] = {"mtime": -1.0, "data": dict(DEFAULTS)}


def path() -> Path:
    from edith.core.paths import get_config_dir

    return get_config_dir() / "live.json"


def clean(data: dict[str, Any]) -> dict[str, Any]:
    out = dict(DEFAULTS)
    for key in SWITCHES:
        if isinstance(data.get(key), bool):
            out[key] = data[key]
    try:
        out["awake_min"] = int(
            min(max(int(data.get("awake_min", out["awake_min"])), AWAKE_MIN), AWAKE_MAX)
        )
    except (TypeError, ValueError):
        pass
    return out


def load() -> dict[str, Any]:
    """Cheap to call often: re-read only when the file changed."""
    p = path()
    try:
        mt = p.stat().st_mtime
    except OSError:
        return dict(DEFAULTS)
    with _LOCK:
        if mt != _CACHE["mtime"]:
            try:
                _CACHE["data"] = clean(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                _CACHE["data"] = dict(DEFAULTS)
            _CACHE["mtime"] = mt
        return dict(_CACHE["data"])


def save(patch: dict[str, Any]) -> dict[str, Any]:
    """Apply the valid parts of *patch*; a bad value keeps the current setting."""
    merged = load()
    for key in SWITCHES:
        if isinstance(patch.get(key), bool):
            merged[key] = patch[key]
    if "awake_min" in patch:
        try:
            merged["awake_min"] = int(patch["awake_min"])
        except (TypeError, ValueError):
            pass
    data = clean(merged)
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(p)
    return data


def awake_s() -> float:
    return float(load()["awake_min"]) * 60.0
