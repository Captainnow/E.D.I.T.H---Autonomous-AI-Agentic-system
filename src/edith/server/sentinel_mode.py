"""EDITH's look: the orb, or the humanoid 3D hologram (Sentinel mode).

The choice is saved here; the EDITH window reads it and draws the hologram in place of
the orb. The desktop app reports its voice state so the hologram also reacts to
wake-word conversations.
"""

from __future__ import annotations

import json
import time
from typing import Any

from edith.core.paths import get_config_dir

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "sentinel_mode",
            "description": (
                "Switch EDITH's look between the humanoid 3D hologram (Sentinel "
                "mode; also called humanoid, human version, hologram, avatar) and "
                "the usual orb. on=true shows the humanoid, on=false the orb."
            ),
            "parameters": {
                "type": "object",
                "properties": {"on": {"type": "boolean"}},
            },
        },
    },
]
NAMES = {t["function"]["name"] for t in TOOLS}

_FILE = get_config_dir() / "edith-look.json"
_presence = {"state": "idle", "at": 0.0}
# Captions for the HUD: the desktop voice's last words each way, in memory only.
CAPTION_S = 15
_captions: dict[str, dict[str, Any]] = {}


def look() -> str:
    try:
        return json.loads(_FILE.read_text())["look"]
    except Exception:
        return "orb"


def set_look(value: str) -> None:
    _FILE.parent.mkdir(parents=True, exist_ok=True)
    _FILE.write_text(json.dumps({"look": value}))


def set_presence(state: str) -> None:
    _presence.update(state=state, at=time.time())


def set_caption(who: str, text: str) -> None:
    if who in ("you", "edith") and text.strip():
        seq = time.time_ns() // 1_000_000
        _captions[who] = {"text": text.strip()[:400], "seq": seq}


def presence() -> dict[str, Any]:
    # A desktop app that stopped reporting is treated as idle.
    fresh = time.time() - _presence["at"] < 120
    since = (time.time() - CAPTION_S) * 1000
    return {
        "state": _presence["state"] if fresh else "idle",
        "look": look(),
        "captions": {w: c for w, c in _captions.items() if c["seq"] > since},
    }


def run(name: str, args: dict[str, Any], said: str) -> str:
    on = args.get("on") is not False
    set_look("humanoid" if on else "orb")
    return "Switching to my humanoid form." if on else "Back to the orb."
