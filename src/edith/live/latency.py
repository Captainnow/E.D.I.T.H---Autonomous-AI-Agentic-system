"""Where the time goes in a spoken turn, measured on every turn.

    you go quiet -> turn judged over -> text heard (STT) -> first word -> first sound

Marks are monotonic times. The clock starts at your last word, so the pause EDITH waits
to be sure you're done counts too. Each finished turn is logged once
("latency: reply 1.42 s = pause 0.48 + hear 0.01 + think 0.68 + voice 0.25") and kept in a small
ring the HUD's System card reads. Tool round trips (call -> settled -> answered)
are kept the same way.
"""

from __future__ import annotations

import collections
import logging
import threading
import time
from typing import Any

log = logging.getLogger("edith.latency")

_LOCK = threading.Lock()
TURNS: collections.deque[dict[str, float]] = collections.deque(maxlen=20)
TOOLS: collections.deque[dict[str, Any]] = collections.deque(maxlen=40)
_CUR: dict[str, float] = {}


def mark(name: str, t: float | None = None) -> None:
    """speech_end | commit | heard | first_token | first_audio | barge_in | silent."""
    t = time.monotonic() if t is None else t
    with _LOCK:
        if name == "speech_end":
            _CUR.clear()
        if name not in _CUR:
            _CUR[name] = t
        if name == "first_audio" and "speech_end" in _CUR:
            _finish()
        if name == "silent" and "barge_in" in _CUR:
            ms = (t - _CUR["barge_in"]) * 1000
            log.info("latency: barge-in -> silent %.0f ms", ms)
            TURNS.append({"barge_ms": round(ms)})
            _CUR.pop("barge_in", None)


def _finish() -> None:
    c = dict(_CUR)
    end = c["speech_end"]
    row = {"reply_ms": round((c["first_audio"] - end) * 1000)}
    turn_over = c.get("commit", end)
    if "commit" in c:
        row["pause_ms"] = round((turn_over - end) * 1000)
    if "heard" in c:
        row["hear_ms"] = round((c["heard"] - turn_over) * 1000)
    if "first_token" in c:
        row["think_ms"] = round((c["first_token"] - c.get("heard", end)) * 1000)
        row["voice_ms"] = round((c["first_audio"] - c["first_token"]) * 1000)
    TURNS.append(row)
    log.info(
        "latency: reply %.2f s = pause %.2f + hear %.2f + think %.2f + voice %.2f",
        row["reply_ms"] / 1000,
        row.get("pause_ms", 0) / 1000,
        row.get("hear_ms", 0) / 1000,
        row.get("think_ms", 0) / 1000,
        row.get("voice_ms", 0) / 1000,
    )
    _CUR.clear()


def tool(name: str, ms: float, settle_ms: float, changed: bool) -> None:
    with _LOCK:
        TOOLS.append(
            {
                "tool": name,
                "ms": round(ms),
                "settle_ms": round(settle_ms),
                "changed": changed,
            }
        )
    log.info(
        "latency: tool %s %.0f ms (settle %.0f ms, changed=%s)",
        name,
        ms,
        settle_ms,
        changed,
    )


def summary() -> dict[str, Any]:
    """Medians of the recent turns, for the HUD."""
    with _LOCK:
        turns = [t for t in TURNS if "reply_ms" in t]
        barges = [t["barge_ms"] for t in TURNS if "barge_ms" in t]
        tools = list(TOOLS)

    def med(xs: list[float]) -> int | None:
        xs = sorted(xs)
        return round(xs[len(xs) // 2]) if xs else None

    return {
        "reply_ms": med([t["reply_ms"] for t in turns]),
        "pause_ms": med([t["pause_ms"] for t in turns if "pause_ms" in t]),
        "hear_ms": med([t["hear_ms"] for t in turns if "hear_ms" in t]),
        "think_ms": med([t["think_ms"] for t in turns if "think_ms" in t]),
        "voice_ms": med([t["voice_ms"] for t in turns if "voice_ms" in t]),
        "barge_ms": med(barges),
        "tool_ms": med([t["ms"] for t in tools]),
        "turns": len(turns),
    }
