"""Tasks that finish, and only Esc stops them.

Once EDITH starts *doing* something (a tool round: clicking, typing, opening, running
code), that task runs to the end on the server, even if the app that asked stops
listening because the user spoke over it. Speech never stops a task; pressing Esc
twice within a second does.

A command that arrives while a task runs waits. Only the latest one is kept (newer
commands replace older waiting ones), and it runs as soon as the task ends. Answers
that no app is listening for any more are spoken through the events feed, which the
HUD and the desktop app both read out.

When EDITH is only *talking* (no task), nothing here applies: speaking over it stops
it at once and the new command runs (the apps do that by dropping the old request).
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from typing import Any

logger = logging.getLogger(__name__)

STATE: dict[str, Any] = {"running": False, "conv": "", "since": 0.0, "stop": ""}
_LOCK = threading.Lock()
_NEXT: dict[str, Any] = {}  # the latest command waiting: {"conv", "messages", "ts"}
_WATCH: dict[str, Any] = {"esc": None}
NEXT_MAX_AGE = 180  # a waiting command older than this is dropped (it went stale)


def running() -> bool:
    return bool(STATE["running"])


def start(conv: str) -> None:
    """A task begins (its first tool round). Idempotent for the same reply."""
    with _LOCK:
        if STATE["running"]:
            return
        STATE.update(running=True, conv=conv, since=time.time(), stop="")
    if sys.platform == "win32":
        try:
            from edith.server.pilot_mode import _Stop

            _WATCH["esc"] = _Stop()  # Esc twice within a second
        except Exception:
            logger.warning("Esc watcher unavailable", exc_info=True)


def ignore_own_esc(seconds: float = 0.6) -> None:
    """EDITH is about to press Esc itself (e.g. closing a menu): don't count it."""
    if (w := _WATCH["esc"]) is not None:
        w.quiet_until = time.time() + seconds


def stopped() -> str:
    """Why the task must stop now ("" to keep going): Esc pressed twice, or stop()."""
    if STATE["stop"]:
        return STATE["stop"]
    w = _WATCH["esc"]
    if w is not None and getattr(w, "why", ""):
        STATE["stop"] = "You pressed Esc twice, so I stopped."
    return STATE["stop"]


def stop(why: str = "Stopped.") -> None:
    """Stop the running task at its next step (Esc, or the HUD's stop button)."""
    if STATE["running"]:
        STATE["stop"] = why


def finish() -> None:
    """The task ended (done, failed or stopped): run the command that waited, if any."""
    with _LOCK:
        if not STATE["running"]:
            return
        STATE.update(running=False, conv="", since=0.0)
        w, _WATCH["esc"] = _WATCH["esc"], None
        from edith.server import self_report

        self_report.note("tasks")
        nxt = dict(_NEXT)
        _NEXT.clear()
    try:  # the task's screenshots: deleted (Temp + Recycle Bin) and their memory freed
        from edith.server import screen_sight

        screen_sight.after_task()
    except Exception:
        logger.warning("Screenshot cleanup failed", exc_info=True)
    if w is not None:
        try:
            w.close()
        except Exception:
            pass
    if nxt and time.time() - nxt["ts"] < NEXT_MAX_AGE:
        threading.Thread(
            target=_run_next, args=(nxt,), daemon=True, name="edith-next"
        ).start()


def queue(conv: str, messages: list[dict[str, Any]]) -> str:
    """Keep this command for after the running task (only the latest one waits)."""
    with _LOCK:
        _NEXT.update(conv=conv, messages=messages, ts=time.time())
    return "I'm still finishing the last task. I'll do that right after; press Esc twice to stop it now."


def _run_next(nxt: dict[str, Any]) -> None:
    from edith.server import assistant_tools, edith_brain

    try:
        text = "".join(
            x
            for x in edith_brain.reply_events(nxt["conv"], nxt["messages"])
            if isinstance(x, str)
        ).strip()
    except Exception:
        logger.warning("Waiting command failed", exc_info=True)
        text = "Sorry, that next command didn't work."
    if text:
        assistant_tools.push_event("reply", text)


def speak_later(text: str) -> None:
    """A task's answer whose app stopped listening: say it through the events feed."""
    if text.strip():
        from edith.server import assistant_tools

        assistant_tools.push_event("reply", text.strip())
