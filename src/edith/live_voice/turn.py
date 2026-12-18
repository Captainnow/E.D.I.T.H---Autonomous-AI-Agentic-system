"""EDITH's turn-taking states and the moves between them."""

from __future__ import annotations

import enum
import threading
import time

from edith.live_voice.standby import FOLLOW_UP_S, StandbyGate


class State(str, enum.Enum):
    STANDBY = "STANDBY"
    LISTENING = "LISTENING"
    PROCESSING_OR_EXECUTING = "PROCESSING_OR_EXECUTING"
    SPEAKING = "SPEAKING"


# What the desktop app shows for each state (tray colour / HUD orb).
APP_STATE = {
    State.STANDBY: "standby",
    State.LISTENING: "follow",
    State.PROCESSING_OR_EXECUTING: "thinking",
    State.SPEAKING: "speaking",
}


class LiveTurn:
    """Owns the state; the mic loop and the voice report what happens."""

    def __init__(self, window_s: float = FOLLOW_UP_S, clock=time.monotonic) -> None:
        self.state = State.STANDBY
        self.gate = StandbyGate(window_s, clock)
        self.lock = threading.Lock()
        self.executing = False
        self.interruptions = 0

    def _go(self, state: State) -> State:
        self.state = state
        return state

    def woke(self) -> State:
        """Wake word heard (or a barge-in): listen; follow-ups need no wake word."""
        with self.lock:
            self.gate.arm()
            return self._go(State.LISTENING)

    def committed(self) -> State:
        """The user's turn ended: thinking / doing the task."""
        with self.lock:
            self.executing = True
            return self._go(State.PROCESSING_OR_EXECUTING)

    def speaking(self) -> State:
        with self.lock:
            return self._go(State.SPEAKING)

    def done(self) -> State:
        """Answer spoken and task finished: back to listening for a follow-up."""
        with self.lock:
            self.executing = False
            self.gate.arm()
            return self._go(State.LISTENING)

    def interrupted(self) -> State:
        """The user talked over EDITH: she stops at once and listens."""
        with self.lock:
            self.interruptions += 1
            self.gate.arm()
            return self._go(State.LISTENING)

    def standby(self) -> State:
        """ "Stop" / "that's all": go quiet until the wake word."""
        with self.lock:
            self.gate.disarm()
            self.executing = False
            return self._go(State.STANDBY)

    def tick(self, *, user_speaking: bool, edith_speaking: bool) -> State | None:
        """Returns State.STANDBY once, when 15 s of genuine silence have passed."""
        with self.lock:
            if self.state is State.STANDBY:
                return None
            if self.gate.tick(
                user_speaking=user_speaking,
                edith_speaking=edith_speaking,
                executing=self.executing,
            ):
                return self._go(State.STANDBY)
            return None
