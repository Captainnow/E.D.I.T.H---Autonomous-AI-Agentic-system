"""EDITH's presence: an inner mood, a sense of how your day is going, and the judgement
to speak up for your sake (a break, the hour, a scattered focus) without nagging.

Pure logic on an injected clock. The server feeds it the foreground app every few
seconds (app_tracker) and every message you send (edith_brain); her mood then colours
each reply and the tray orb. State survives restarts in ``~/.edith/presence.json``.

``EDITH_PRESENCE=0`` turns all of it off; ``EDITH_CARE=0`` only the spoken nudges.
``EDITH_DISTRACTING`` (comma-separated app names) replaces the distracting-app list.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import sys
import threading
import time
from collections import Counter, deque
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

log = logging.getLogger(__name__)

TICK_S = 5  # matches app_tracker's sampling
BREAK_AFTER_S = 90 * 60
BREAK_REPEAT_S = 45 * 60
IDLE_RESET_S = 5 * 60  # away this long and the work streak starts over
AWAY_GREET_S = 3 * 3600
NUDGE_GAP_S = 20 * 60  # never two nudges closer than this
TALKING_S = 120  # just talked to her: no unprompted remarks
LATE_HOURS = range(1, 5)
SWITCH_WINDOW_S = 10 * 60
SWITCHES_SCATTERED = 25
DISTRACT_WINDOW_S = 30 * 60
DISTRACT_MIN_S = 20 * 60
BASELINE = 0.3
HALF_LIFE_S = 2 * 3600

_DISTRACTING = {
    "Discord",
    "Steam",
    "Netflix",
    "Instagram",
    "WhatsApp",
    "Telegram",
    "Epic Games",
}
_PRAISE = re.compile(
    r"\b(thanks?|thank you|great|perfect|awesome|nice one|good job|well done|love (it|you)|brilliant|amazing|good girl)\b",
    re.I,
)
_FRUSTRATION = re.compile(
    r"\b(wrong|not what i|useless|stupid|idiot|dumb|come on|you (failed|broke)|"
    r"(does ?n.?t|is ?n.?t|not) work(ing)?|ugh|wtf|again\?|why did you)\b",
    re.I,
)
_TONE = {
    "bright": "You're in high spirits: warm, a touch playful.",
    "composed": "You're composed: crisp, calm, quietly witty.",
    "watchful": "You're quietly watchful of the user's wellbeing: still crisp, gently caring.",
    "concerned": "Things went wrong recently and the user may be frustrated: be steady, own "
    "any mistake in a few words, no jokes, focus on fixing it.",
    "quiet": "It's the small hours: keep it low-key and brief.",
}


def _pretty(seconds: float) -> str:
    m = int(seconds // 60)
    h, m = divmod(m, 60)
    if not h:
        return f"{m} minute{'s' * (m != 1)}"
    return f"{h} hour{'s' * (h != 1)}" + (f" {m} minute{'s' * (m != 1)}" if m else "")


def _part_of_day(hour: int) -> str:
    return (
        "morning"
        if 5 <= hour < 12
        else "afternoon"
        if hour < 17
        else "evening"
        if hour < 22
        else "night"
    )


def distracting_apps() -> set[str]:
    raw = os.environ.get("EDITH_DISTRACTING", "")
    return (
        {a.strip() for a in raw.split(",") if a.strip()}
        if raw.strip()
        else set(_DISTRACTING)
    )


class Presence:
    def __init__(
        self, path: Path | None = None, clock: Callable[[], float] = time.time
    ):
        self.path, self.clock, self.lock = path, clock, threading.RLock()
        self.valence_at, self.valence0 = 0.0, BASELINE
        self.last_user, self.late_night_day = 0.0, ""
        self._load()
        self.streak_start = self.last_active = 0.0
        self.app = ""
        self.samples: deque[tuple[float, str]] = deque(
            maxlen=DISTRACT_WINDOW_S // TICK_S + 1
        )
        self.switches: deque[float] = deque(maxlen=200)
        self.last_nudge = self.last_break_nudge = 0.0
        self._greet, self._gap = False, 0.0

    # -- persistence ---------------------------------------------------------------
    def _load(self) -> None:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8")) if self.path else {}
        except (OSError, ValueError):
            d = {}
        self.valence0 = float(d.get("valence", BASELINE))
        self.valence_at = float(d.get("at", 0.0))
        self.last_user = float(d.get("last_user", 0.0))
        self.late_night_day = str(d.get("late_night", ""))

    def _save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(
                    {
                        "valence": round(self.valence0, 3),
                        "at": self.valence_at,
                        "last_user": self.last_user,
                        "late_night": self.late_night_day,
                    }
                ),
                encoding="utf-8",
            )
        except OSError:
            log.debug("Couldn't save presence", exc_info=True)

    # -- mood ----------------------------------------------------------------------
    def valence(self, now: float | None = None) -> float:
        """-1 (low) .. 1 (high); drifts back to her baseline with a 2 h half-life."""
        now = self.clock() if now is None else now
        age = max(0.0, now - self.valence_at) if self.valence_at else math.inf
        return BASELINE + (self.valence0 - BASELINE) * (0.5 ** (age / HALF_LIFE_S))

    def _shift(self, delta: float, now: float) -> None:
        self.valence0 = max(-1.0, min(1.0, self.valence(now) + delta))
        self.valence_at = now

    def outcome(self, ok: bool) -> None:
        with self.lock:
            self._shift(0.08 if ok else -0.15, self.clock())
            self._save()

    def mood(self, now: float | None = None) -> str:
        now = self.clock() if now is None else now
        v = self.valence(now)
        if v <= 0.0:  # one sharp "that's wrong", or a few failed tools
            return "concerned"
        if datetime.fromtimestamp(now).hour in LATE_HOURS:
            return "quiet"
        if self.streak(now) >= BREAK_AFTER_S:
            return "watchful"
        return "bright" if v >= 0.6 else "composed"

    # -- what she notices -----------------------------------------------------------
    def on_user(self, text: str) -> None:
        """A message from the user: it moves her mood and tells her if you were away."""
        with self.lock:
            now = self.clock()
            prev = self.last_user
            self._gap = now - prev if prev else math.inf
            new_day = (
                bool(prev)
                and datetime.fromtimestamp(prev).date()
                != datetime.fromtimestamp(now).date()
            )
            self._greet = self._gap >= AWAY_GREET_S or new_day
            if _FRUSTRATION.search(text or ""):
                self._shift(-0.3, now)
            elif _PRAISE.search(text or ""):
                self._shift(0.25, now)
            self.last_user = now
            self._save()

    def observe(self, app: str, now: float | None = None) -> None:
        """One foreground-app sample ("" = idle, locked or unknown)."""
        with self.lock:
            now = self.clock() if now is None else now
            if app:
                if not self.last_active or now - self.last_active > IDLE_RESET_S:
                    self.streak_start, self.last_break_nudge = now, 0.0
                self.last_active = now
                if self.app and app != self.app:
                    self.switches.append(now)
                self.app = app
            self.samples.append((now, app))

    def streak(self, now: float | None = None) -> float:
        now = self.clock() if now is None else now
        if not self.last_active or now - self.last_active > IDLE_RESET_S:
            return 0.0
        return now - self.streak_start

    def _top_app(self, since: float) -> str:
        apps = Counter(a for t, a in self.samples if a and t >= since)
        return apps.most_common(1)[0][0] if apps else ""

    def hint(self) -> str:
        """One system line for the next reply: her mood, the moment, your day."""
        with self.lock:
            now = self.clock()
            mood = self.mood(now)
            hour = datetime.fromtimestamp(now).hour
            parts = [f"Your inner state right now: {mood}. {_TONE[mood]}"]
            if self._greet:
                away = (
                    f"after {_pretty(self._gap)} away"
                    if self._gap != math.inf
                    else "for the first time"
                )
                parts.append(
                    f"The user is back {away}; open with one brief, natural "
                    f"{_part_of_day(hour)} greeting, then answer."
                )
            st = self.streak(now)
            if st >= 30 * 60:
                top = self._top_app(self.streak_start)
                parts.append(
                    f"They've been at the computer {_pretty(st)} without a break"
                    + (f", mostly in {top}" if top else "")
                    + "."
                )
            parts.append("Let this shape your tone; never mention this note.")
            return " ".join(parts)

    def nudge(
        self, *, focus_active: bool = False, now: float | None = None
    ) -> str | None:
        """Something worth saying unprompted right now, or None. Records that it fired."""
        with self.lock:
            now = self.clock() if now is None else now
            if now - self.last_nudge < NUDGE_GAP_S or now - self.last_user < TALKING_S:
                return None
            if not self.last_active or now - self.last_active > 90:
                return None  # nobody at the desk
            st, msg = self.streak(now), None
            when = datetime.fromtimestamp(now)
            night = (
                (when - timedelta(days=1)).date().isoformat()
            )  # the evening it began
            if (
                when.hour in LATE_HOURS
                and st >= 20 * 60
                and self.late_night_day != night
            ):
                self.late_night_day = night
                msg = (
                    f"It's {when.hour}:{when.minute:02d} in the morning, sir. Whatever's left "
                    "will keep till daylight; shall I note where you stopped?"
                )
            elif st >= BREAK_AFTER_S and (
                not self.last_break_nudge
                or now - self.last_break_nudge >= BREAK_REPEAT_S
            ):
                self.last_break_nudge = now
                top = self._top_app(self.streak_start)
                msg = (
                    f"Sir, you've been at it for {_pretty(st)} straight"
                    + (f", mostly in {top}" if top else "")
                    + ". Five minutes away from the screen would do you good."
                )
            elif not focus_active:
                recent = [t for t in self.switches if now - t <= SWITCH_WINDOW_S]
                bad = distracting_apps()
                lost = Counter(
                    a
                    for t, a in self.samples
                    if a in bad and now - t <= DISTRACT_WINDOW_S
                )
                app, n = lost.most_common(1)[0] if lost else ("", 0)
                if len(recent) >= SWITCHES_SCATTERED:
                    self.switches.clear()
                    msg = (
                        f"You've jumped between windows {len(recent)} times in ten minutes, sir. "
                        "Shall I start a focus session?"
                    )
                elif n * TICK_S >= DISTRACT_MIN_S:
                    self.samples = deque(
                        ((t, a) for t, a in self.samples if a != app),
                        maxlen=self.samples.maxlen,
                    )
                    msg = (
                        f"That's {_pretty(n * TICK_S)} of {app} in the last half hour, sir. "
                        "Want a focus session to pull you back?"
                    )
            if msg:
                self.last_nudge = now
                self._save()
            return msg


# -- the server's single instance ----------------------------------------------------
_STATE: Presence | None = None
_STARTED = False


def enabled() -> bool:
    return os.environ.get("EDITH_PRESENCE", "1") != "0"


def get() -> Presence:
    global _STATE
    if _STATE is None:
        from edith.core.paths import get_config_dir

        _STATE = Presence(get_config_dir() / "presence.json")
    return _STATE


def note_user(text: str) -> str:
    """Record the user's message; return the system line for this reply ("" if off)."""
    if not enabled():
        return ""
    try:
        p = get()
        p.on_user(text)
        return p.hint()
    except Exception:  # presence is a nicety: never break a reply
        log.debug("presence note failed", exc_info=True)
        return ""


def outcome(ok: bool) -> None:
    if enabled():
        try:
            get().outcome(ok)
        except Exception:
            log.debug("presence outcome failed", exc_info=True)


def current_mood() -> str:
    try:
        return get().mood() if enabled() else ""
    except Exception:
        return ""


def _loop(
    sample: Callable[[], str],
    say: Callable[[str], None],
    focus_active: Callable[[], bool],
    busy: Callable[[], bool],
) -> None:
    p = get()
    while True:
        try:
            p.observe(sample())
            if os.environ.get("EDITH_CARE", "1") != "0" and not busy():
                if msg := p.nudge(focus_active=focus_active()):
                    log.info("presence nudge: %s", msg)
                    say(msg)
        except Exception:
            log.debug("presence tick failed", exc_info=True)
        time.sleep(TICK_S)


def start() -> None:
    """Start the background observer once (Windows: it needs the app tracker)."""
    global _STARTED
    if _STARTED or not enabled() or sys.platform != "win32":
        return
    _STARTED = True
    from edith.server import app_tracker, assistant_tools

    def focus_active() -> bool:
        try:
            from edith.server import focus_session

            return focus_session.active()
        except Exception:
            return False

    def busy() -> bool:  # Pilot is driving the PC: don't talk over it
        try:
            from edith.server import pilot_mode

            return pilot_mode.active()
        except Exception:
            return False

    threading.Thread(
        target=_loop,
        args=(
            lambda: app_tracker._current,
            lambda m: assistant_tools.push_event("care", m),
            focus_active,
            busy,
        ),
        name="edith-presence",
        daemon=True,
    ).start()
