"""Turns raw input into gestures: 1x-4x clicks, right/middle clicks, holds,
semantic drags, wheel scrolls, typed text and key chords.

Targets arrive already described (zone + UIA + picture + window state); no
screen position reaches this module. Each step's ``after`` is the state the
next step started from: the readiness condition to wait for on replay.
"""

from __future__ import annotations

import collections
from typing import Any

MAX_STEPS = 512
HOLD_MS = 400  # a press longer than this is a hold, and the hold time is kept
WHEEL_GAP = 0.45  # wheel ticks closer than this (s) are one scroll


def same_target(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return a.get("zone") == b.get("zone") and a.get("uia") == b.get("uia")


class Builder:
    def __init__(
        self, double_click_ms: int = 500, out: collections.deque | None = None
    ) -> None:
        self.dbl = double_click_ms / 1000
        self.out: collections.deque = (
            out if out is not None else collections.deque(maxlen=MAX_STEPS)
        )
        self.down: tuple[str, float, dict] | None = None
        self.text: dict[str, Any] | None = None
        self.scroll: dict[str, Any] | None = None

    # -- output -----------------------------------------------------------------
    def _emit(self, step: dict[str, Any]) -> dict[str, Any]:
        start = step.get("t") or step.get("from") or {}
        if start.get("before"):
            # the readiness to wait for belongs to the last *hand* step, past any narration
            for prev in reversed(self.out):
                if prev["g"] != "say":
                    prev.setdefault("after", start["before"])
                    break
        self.out.append(step)
        return step

    def _flush_text(self) -> None:
        if self.text is not None and (self.text["text"] or self.text.get("secret")):
            self._emit(self.text)
        self.text = None

    def _flush_scroll(self) -> None:
        if self.scroll is not None:
            self._emit(self.scroll)
        self.scroll = None

    def _flush(self) -> None:
        self._flush_text()
        self._flush_scroll()

    # -- voice ------------------------------------------------------------------
    def say(self, text: str, t: float) -> dict[str, Any] | None:
        """What the user said while showing the task ("now pick the sketch"): kept in
        order between the hand steps as their intent. Replay skips it; the index and
        the brain read it."""
        text = " ".join(str(text).split())[:200]
        if not text or self.down is not None:  # mid-press: the click comes first
            return None
        self._flush()
        return self._emit({"g": "say", "text": text})

    def undo(self) -> dict[str, Any] | None:
        """Drop the last hand step (and any narration after it): a stray click while
        teaching would otherwise be replayed every time."""
        self.down = None
        self.text = self.scroll = None  # an unfinished word or scroll goes first
        while self.out and self.out[-1]["g"] == "say":
            self.out.pop()
        return self.out.pop() if self.out else None

    # -- mouse ------------------------------------------------------------------
    def mouse_down(self, btn: str, t: float, target: dict[str, Any]) -> None:
        self._flush()
        self.down = (btn, t, target)

    def mouse_up(
        self, btn: str, t: float, target: dict[str, Any], moved: bool
    ) -> dict[str, Any] | None:
        if self.down is None or self.down[0] != btn:
            return None
        b0, t0, start = self.down
        self.down = None
        hold = int(round((t - t0) * 1000))
        if moved:
            return self._emit(
                {"g": "drag", "btn": b0, "hold": hold, "from": start, "to": target}
            )
        last = self.out[-1] if self.out else None
        if (
            last is not None
            and last["g"] == "click"
            and last["btn"] == b0
            and last["n"] < 4
            and t0 - last.get("_t", 0) <= self.dbl
            and same_target(last["t"], start)
        ):
            last["n"] += 1  # double, triple, quadruple click
            last["_t"] = t
            return last
        return self._emit(
            {
                "g": "click",
                "btn": b0,
                "n": 1,
                "hold": hold if hold >= HOLD_MS else 0,
                "t": start,
                "_t": t,
            }
        )

    def wheel(self, notches: int, t: float, target: dict[str, Any]) -> None:
        self._flush_text()
        s = self.scroll
        if (
            s is not None
            and t - s["_t"] <= WHEEL_GAP
            and same_target(s["t"], target)
            and (s["notches"] > 0) == (notches > 0)
        ):
            s["notches"] += notches
            s["_t"] = t
            return
        self._flush_scroll()
        self.scroll = {"g": "wheel", "notches": notches, "t": target, "_t": t}

    # -- keyboard ---------------------------------------------------------------
    def char(
        self, ch: str, t: float, target: dict[str, Any], secret: bool = False
    ) -> None:
        self._flush_scroll()
        if self.text is None or not same_target(self.text["t"], target):
            self._flush_text()
            self.text = {"g": "text", "text": "", "t": target}
        if secret:
            self.text["secret"] = True  # passwords are never stored; replay asks
        elif ch == "\b":
            self.text["text"] = self.text["text"][:-1]
        else:
            self.text["text"] += ch

    def keys(self, combo: str, t: float, target: dict[str, Any]) -> None:
        self._flush()
        self._emit({"g": "keys", "k": combo, "t": target})

    # -- end ----------------------------------------------------------------------
    def finish(self, final_state: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        self._flush()
        if self.out and final_state:
            self.out[-1].setdefault("after", final_state)
        steps = []
        for s in self.out:
            steps.append({k: v for k, v in s.items() if not k.startswith("_")})
        return steps
