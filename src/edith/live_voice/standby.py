"""The 15 s follow-up window: counts only genuine silence.

The clock never runs while the user speaks, while EDITH speaks or while a task is
executing. It starts when all three stop; 15 s of real quiet ends the conversation
and EDITH goes to standby until she hears "Edith" again.
"""

from __future__ import annotations

import time

FOLLOW_UP_S = 15.0


class StandbyGate:
    def __init__(self, window_s: float = FOLLOW_UP_S, clock=time.monotonic) -> None:
        self.window_s = window_s
        self.clock = clock
        self.armed = False
        self.quiet_since = clock()

    def arm(self) -> None:
        """A conversation started (wake word or barge-in): follow-ups need no wake word."""
        self.armed = True
        self.quiet_since = self.clock()

    def disarm(self) -> None:
        self.armed = False

    def tick(
        self, *, user_speaking: bool, edith_speaking: bool, executing: bool
    ) -> bool:
        """Call often. Returns True once, when the window runs out (enter standby)."""
        now = self.clock()
        if user_speaking or edith_speaking or executing:
            self.quiet_since = now
            return False
        if self.armed and now - self.quiet_since >= self.window_s:
            self.armed = False
            return True
        return False

    @property
    def remaining(self) -> float:
        if not self.armed:
            return 0.0
        return max(0.0, self.window_s - (self.clock() - self.quiet_since))
