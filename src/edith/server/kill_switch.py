"""The kill switch: one press stops everything EDITH is doing on the PC, at once.

Reached from the HUD's Stop all button, the tray menu, Ctrl+Alt+K (desktop app), the
voice ("stop everything", "kill switch", "emergency stop") or Esc twice. Once pressed:

  - nothing that began before the press may act again: every reply notes when it began
    (begin) and is refused tools, model rounds and spoken text after a kill (killed)
  - the running task stops before its next step; the command waiting after it is dropped
  - every Esc watcher reports a stop: Pilot runs, skill replays (and their waits)
  - Pilot mode is switched off; the self-development job is stopped
  - confirmations waiting for "yes" are dropped, and an unsent WhatsApp draft is
    disarmed, so a later "yes" or "send it" can't do what was stopped
  - modifier keys (Ctrl/Shift/Alt/Win) and mouse buttons left held are released
  - a learning recording is *paused*, not lost (say save or cancel afterwards)
  - both apps stop talking (they read ``kill_at`` from the events feed)

Out of band: the desktop app can also write the signal file (``kill.signal`` in
EDITH's folder). The server watches it, so the switch works even when its web
routes don't answer.
"""

from __future__ import annotations

import logging
import os
import re
import sys
import threading
import time

logger = logging.getLogger(__name__)

STATE = {"at": 0.0, "said": "", "int": 0.0}  # int: the last interrupt (tap / "stop")
_LOCK = threading.RLock()
_BEGAN: dict[str, float] = {}  # conversation -> when its current reply began
KILL_WHY = "You pressed the kill switch, so I stopped."
INT_WHY = "You interrupted, so I stopped."
WHY = KILL_WHY  # why the latest stop happened (read at the time it's needed)

KILL = re.compile(
    r"^\W*((hey|hi|ok|okay)\W+)?(edith\W+)?"
    r"(kill switch|emergency stop|stop (everything|all|it all|all tasks?|all of it"
    r"|whatever you'?re doing)|cancel (everything|all( tasks)?|all of it)"
    r"|abort( everything| all)?)(\W+(now|please|right now))*\W*$",
    re.I,
)


def is_kill(said: str) -> bool:
    return bool(KILL.match(said or ""))


def fired_since(t: float) -> bool:
    """The kill switch or an interrupt since *t*: whatever began before must not act."""
    return t > 0 and (STATE["at"] >= t or STATE["int"] >= t)


def begin(conv: str) -> float:
    """A reply starts: from now, a kill stops it wherever it is."""
    t = time.time()
    _BEGAN[conv] = t
    return t


def killed(conv: str) -> str:
    """WHY if the kill switch was pressed after this conversation's reply began."""
    return WHY if fired_since(_BEGAN.get(conv, 0.0)) else ""


def signal_path():
    from edith.core.paths import get_config_dir

    return get_config_dir() / "kill.signal"


def _release_inputs() -> None:
    """Keys and buttons a stopped action may have left down (a stuck Ctrl turns every
    later keystroke into a shortcut)."""
    if sys.platform != "win32":
        return
    import ctypes

    u = ctypes.windll.user32
    for vk in (0x10, 0x11, 0x12, 0x5B, 0x5C):  # Shift, Ctrl, Alt, left/right Win
        if u.GetAsyncKeyState(vk) & 0x8000:
            u.keybd_event(vk, 0, 0x0002, 0)  # KEYEVENTF_KEYUP
    for vk, up in ((0x01, 0x0004), (0x02, 0x0010), (0x04, 0x0040)):
        if u.GetAsyncKeyState(vk) & 0x8000:
            u.mouse_event(up, 0, 0, 0, 0)


def _step(what: str, fn) -> None:  # noqa: ANN001
    try:
        fn()
    except Exception:
        logger.warning("kill switch: %s", what, exc_info=True)


def interrupt(source: str = "hud") -> str:
    """Tap to interrupt (or "stop"): EDITH stops talking and stops the task she is on,
    and keeps listening. Unlike the kill switch it leaves Pilot mode on, keeps answers
    waiting for your yes, and doesn't touch learning. Never raises."""
    global WHY
    with _LOCK:
        STATE["int"] = time.time()
        WHY = INT_WHY
        stopped: list[str] = []

        def task() -> None:
            from edith.server import task_runner

            if task_runner.running():
                task_runner.stop(INT_WHY)
                stopped.append("the task")
            task_runner._NEXT.clear()

        def runs() -> None:
            from edith.server import pilot_mode

            pilot_mode.stop_all(INT_WHY)  # the Pilot run or skill replay in progress

        for what, fn in (("task", task), ("runs", runs), ("inputs", _release_inputs)):
            _step(what, fn)
        say = "Stopped " + " and ".join(stopped) + "." if stopped else "Okay."
    logger.warning("Interrupt (%s): %s", source, say)
    return say


def fire(source: str = "hud") -> str:
    """Stop everything now. Never raises. Returns what EDITH says about it."""
    global WHY
    with _LOCK:
        STATE["at"] = time.time()
        WHY = KILL_WHY
        stopped: list[str] = []

        def task() -> None:
            from edith.server import task_runner

            if task_runner.running():
                task_runner.stop(WHY)
                stopped.append("the task")
            task_runner._NEXT.clear()  # the command that was waiting never starts

        def pilot() -> None:
            from edith.server import pilot_mode

            pilot_mode.stop_all(WHY)  # Esc watchers: tasks, Pilot runs, skill replays
            if pilot_mode.STATE.get("on"):
                pilot_mode.set_on(False)
                stopped.append("Pilot mode")

        def waiting() -> None:
            from edith.server import edith_brain, whatsapp

            if edith_brain._DRAFTS:
                edith_brain._DRAFTS.clear()  # "Say yes to close Brave" won't happen later
                stopped.append("the action waiting for your yes")
            if whatsapp.DRAFT:
                whatsapp.DRAFT.clear()  # typed, never sent; "send it" won't send it now
                stopped.append("the WhatsApp draft (not sent)")

        def learning() -> None:
            from edith.neural_learner import session

            if session.active() and not session.SESSION.paused:
                session.pause(True)
                stopped.append("the recording (paused, not lost)")

        def self_dev() -> None:
            from edith.server import self_dev as sd

            if sd.stop() != "Nothing is running.":
                stopped.append("self-development")

        for what, fn in (
            ("task", task),
            ("pilot", pilot),
            ("waiting", waiting),
            ("learning", learning),
            ("self-dev", self_dev),
            ("inputs", _release_inputs),
        ):
            _step(what, fn)
        _step("signal", _touch)
        say = (
            "Stopped everything."
            if not stopped
            else "Stopped " + ", ".join(stopped) + "."
        )
        STATE["said"] = say
    logger.warning("Kill switch (%s): %s", source, say)
    return say


# -- the signal file: a way in that doesn't need the web routes ----------------------------

_SEEN = {"mtime": 0.0}


def _touch() -> None:
    p = signal_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(str(time.time()), encoding="utf-8")
    _SEEN["mtime"] = p.stat().st_mtime  # our own press: not a new one


def check_signal() -> bool:
    """Fire if another process (the desktop app) wrote the signal file since last look."""
    try:
        m = os.stat(signal_path()).st_mtime
    except OSError:
        return False
    if m <= _SEEN["mtime"]:
        return False
    _SEEN["mtime"] = m
    if time.time() - m < 30:  # a stale file from an old run is not a press
        fire("signal")
        return True
    return False


_WATCHING = {"on": False}


def watch() -> None:
    """Server start-up: look at the signal file five times a second."""
    if _WATCHING["on"]:
        return
    _WATCHING["on"] = True
    try:
        _SEEN["mtime"] = os.stat(signal_path()).st_mtime  # earlier presses don't count
    except OSError:
        pass

    def loop() -> None:
        while True:
            _step("signal watch", check_signal)
            time.sleep(0.2)

    threading.Thread(target=loop, name="edith-kill-signal", daemon=True).start()
