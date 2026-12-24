"""The kill switch: one press stops everything EDITH is doing on the PC, at once.

Backed by the lock-free Rust ``KillSwitchCore`` in ``openjarvis_rust`` for
sub-millisecond atomic epoch sequencing, GIL-free condvar wakeups, compiled
voice-control regex matching, and fast signal-file checks. Falls back cleanly
to an equivalent Python core when the compiled extension is unavailable.

Reached from the HUD's Stop all button, the tray menu, Ctrl+Alt+K (desktop app), the
voice ("stop everything", "kill switch", "emergency stop") or Esc twice. Once pressed:

  - nothing that began before the press may act again: every reply notes the
    atomic epoch sequence when it began (``begin``) and is refused tools, model
    rounds, in-flight HTTP streams, and spoken text after a kill (``killed``)
  - active HTTP streams / racing model calls are aborted immediately via
    registered abort hooks (no 18 s timeout hang)
  - the running task stops before its next step; the command waiting after it is dropped
  - every Esc watcher reports a stop: Pilot runs, skill replays (and their waits)
  - Pilot mode is switched off; the self-development job (and self-test) is stopped
  - confirmations waiting for "yes" are dropped, and an unsent WhatsApp draft is
    disarmed, so a later "yes" or "send it" can't do what was stopped
  - modifier keys (Ctrl/Shift/Alt/Win) and mouse buttons left held are released
  - a learning recording is *paused*, not lost (say save or cancel afterwards)
  - both apps stop talking immediately (long-poll ``/v1/edith/control/wait`` + ``kill_at``)

Out of band: the desktop app can also write the signal file (``kill.signal`` in
EDITH's folder). The server watches it 20 times a second, so the switch works
even when its web routes don't answer.
"""

from __future__ import annotations

import logging
import os
import re
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

from edith._rust_bridge import RUST_AVAILABLE, get_rust_module

logger = logging.getLogger(__name__)

KILL_WHY = "You pressed the kill switch, so I stopped."
INT_WHY = "You interrupted, so I stopped."
WHY = KILL_WHY  # why the latest stop happened (kept for callers reading the module global)

STATE: dict[str, Any] = {
    "at": 0.0,
    "said": "",
    "int": 0.0,
    "seq": 0,
}  # int: the last interrupt (tap / "stop")
_LOCK = threading.RLock()
_ABORT_LOCK = threading.Lock()
_ABORT_NEXT_ID = 0
_ABORTS: dict[int, tuple[str, Callable[[], None]]] = {}
_SEEN: dict[str, float] = {"mtime": 0.0}

KILL = re.compile(
    r"^\W*((hey|hi|ok|okay)\W+)?(edith\W+)?"
    r"(kill switch|emergency stop|stop (everything|all|it all|all tasks?|all of it"
    r"|whatever you'?re doing)|cancel (everything|all( tasks)?|all of it)"
    r"|abort( everything| all)?)(\W+(now|please|right now))*\W*$",
    re.I,
)
STOP = re.compile(
    r"^\W*((hey\s+)?edith[\s,.!]+)?(stop|wait|hold on|enough|quiet|shut up|pause|"
    r"cancel( that)?|never ?mind|ruko|bas|chup)([\s,.!]+(it|that|please|now|edith))*\W*$",
    re.I,
)
SLEEP = re.compile(
    r"^\W*((ok(ay)?|alright|thanks|thank you|cool)[\s,.!]+)*((hey\s+)?edith[\s,.!]+)?"
    r"(go to sleep|sleep( now)?|go to standby|standby|that'?s all( for now)?|that will be all|"
    r"that'?s it for now|you can (rest|sleep|go)( now)?|stop listening|bye( bye)?|good ?bye|"
    r"good ?night|dismissed|see you( later)?|talk (to you )?later|i'?m done( for now)?)"
    r"([\s,.!]+(edith|sir|now|please|for now|thanks|thank you|bye))*\W*$",
    re.I,
)


class _FallbackKillSwitchCore:
    """Pure-Python fallback matching ``openjarvis_rust.KillSwitchCore``."""

    def __init__(self) -> None:
        self._seq = 0
        self._kind = "none"
        self._kill_at = 0.0
        self._interrupt_at = 0.0
        self._seen_mtime = 0.0
        self._began: dict[str, tuple[int, float]] = {}
        self._reason = KILL_WHY
        self._source = ""
        self._said = ""
        self._cond = threading.Condition()

    def epoch(self) -> int:
        with self._cond:
            return self._seq

    def begin(self, conv: str) -> tuple[int, float]:
        t = time.time()
        with self._cond:
            self._began[conv] = (self._seq, t)
            return self._seq, t

    def fire(self, source: str = "hud") -> tuple[int, float]:
        with self._cond:
            now = time.time()
            self._kill_at = now if now > self._kill_at else self._kill_at + 1e-6
            self._kind = "kill"
            self._reason = KILL_WHY
            self._source = source
            self._seq += 1
            self._cond.notify_all()
            return self._seq, self._kill_at

    def interrupt(self, source: str = "hud") -> tuple[int, float]:
        with self._cond:
            now = time.time()
            self._interrupt_at = (
                now if now > self._interrupt_at else self._interrupt_at + 1e-6
            )
            self._kind = "interrupt"
            self._reason = INT_WHY
            self._source = source
            self._seq += 1
            self._cond.notify_all()
            return self._seq, self._interrupt_at

    def set_said(self, said: str) -> None:
        with self._cond:
            self._said = said

    def is_aborted(self, started_seq: int) -> bool:
        with self._cond:
            return self._seq > started_seq

    def fired_since(self, t_secs: float) -> bool:
        if t_secs <= 0:
            return False
        with self._cond:
            return self._kill_at >= t_secs or self._interrupt_at >= t_secs

    def killed_for(self, conv: str) -> str | None:
        with self._cond:
            began = self._began.get(conv)
            if began is None:
                return None
            return self._reason if self._seq > began[0] else None

    def reason(self) -> str:
        with self._cond:
            return self._reason

    def kill_at(self) -> float:
        with self._cond:
            return self._kill_at

    def interrupt_at(self) -> float:
        with self._cond:
            return self._interrupt_at

    def snapshot(self) -> tuple[int, str, float, float, str, str, str]:
        with self._cond:
            return (
                self._seq,
                self._kind,
                self._kill_at,
                self._interrupt_at,
                self._reason,
                self._source,
                self._said,
            )

    def wait_for_change(
        self, seen_seq: int, timeout_ms: int = 25000
    ) -> tuple[bool, int, str, float, float, str, str, str]:
        deadline = time.monotonic() + max(0, timeout_ms) / 1000.0
        with self._cond:
            while self._seq <= seen_seq:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    break
                self._cond.wait(timeout=rem)
            changed = self._seq > seen_seq
            return (
                changed,
                self._seq,
                self._kind,
                self._kill_at,
                self._interrupt_at,
                self._reason,
                self._source,
                self._said,
            )

    def set_timestamps(
        self, kill_at: float | None = None, interrupt_at: float | None = None
    ) -> None:
        with self._cond:
            if kill_at is not None:
                self._kill_at = kill_at
            if interrupt_at is not None:
                self._interrupt_at = interrupt_at

    def reset(self) -> None:
        with self._cond:
            self._seq = 0
            self._kind = "none"
            self._kill_at = 0.0
            self._interrupt_at = 0.0
            self._seen_mtime = 0.0
            self._began.clear()
            self._reason = KILL_WHY
            self._source = ""
            self._said = ""
            self._cond.notify_all()

    def prime_signal_file(self, path: str) -> None:
        try:
            self._seen_mtime = os.stat(path).st_mtime
        except OSError:
            self._seen_mtime = 0.0

    def touch_signal_file(self, path: str) -> float:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        ts = time.time()
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"{ts:.6f}")
        self._seen_mtime = os.stat(path).st_mtime
        return ts

    def check_signal_file(self, path: str, max_age_secs: float = 30.0) -> bool:
        try:
            m = os.stat(path).st_mtime
        except OSError:
            return False
        if m <= self._seen_mtime:
            return False
        self._seen_mtime = m
        if time.time() - m < max_age_secs:
            self.fire("signal")
            return True
        return False

    def set_seen_signal_mtime(self, mtime_secs: float) -> None:
        self._seen_mtime = mtime_secs

    def seen_signal_mtime(self) -> float:
        return self._seen_mtime


def _make_core():
    if RUST_AVAILABLE:
        mod = get_rust_module()
        cls = getattr(mod, "KillSwitchCore", None)
        if cls is not None:
            return cls(True)
    return _FallbackKillSwitchCore()


_CORE = _make_core()
RUST_BACKED: bool = not isinstance(_CORE, _FallbackKillSwitchCore)


def _rust_voice_fn(name: str):
    if RUST_AVAILABLE:
        return getattr(get_rust_module(), name, None)
    return None


_RS_IS_KILL = _rust_voice_fn("is_kill_phrase")
_RS_IS_STOP = _rust_voice_fn("is_stop_phrase")
_RS_IS_SLEEP = _rust_voice_fn("is_sleep_phrase")
_RS_CLASSIFY = _rust_voice_fn("classify_voice_control")


def is_kill(said: str) -> bool:
    if not said:
        return False
    if _RS_IS_KILL is not None:
        return bool(_RS_IS_KILL(said))
    return bool(KILL.match(said))


def is_stop(said: str) -> bool:
    if not said:
        return False
    if _RS_IS_STOP is not None:
        return bool(_RS_IS_STOP(said))
    return bool(STOP.match(said))


def is_sleep(said: str) -> bool:
    if not said:
        return False
    if _RS_IS_SLEEP is not None:
        return bool(_RS_IS_SLEEP(said))
    return bool(SLEEP.match(said))


def classify_voice(said: str) -> str:
    """Fast single-pass Rust voice control classifier: 'kill' | 'stop' | 'sleep' | 'none'."""
    if not said:
        return "none"
    if _RS_CLASSIFY is not None:
        return str(_RS_CLASSIFY(said))
    if KILL.match(said):
        return "kill"
    if SLEEP.match(said):
        return "sleep"
    if STOP.match(said):
        return "stop"
    return "none"


def epoch() -> int:
    """Current atomic kill/interrupt sequence counter."""
    return int(_CORE.epoch())


def is_aborted(started_seq: int) -> bool:
    """True when a kill or interrupt has fired since *started_seq* (lock-free atomic)."""
    return bool(_CORE.is_aborted(int(started_seq)))


def fired_since(t: float) -> bool:
    """The kill switch or an interrupt since *t*: whatever began before must not act."""
    if t <= 0:
        return False
    return bool(STATE["at"] >= t or STATE["int"] >= t or _CORE.fired_since(float(t)))


def begin(conv: str) -> float:
    """A reply starts: from now, a kill stops it wherever it is."""
    seq, t = _CORE.begin(conv)
    STATE["seq"] = int(seq)
    return float(t)


def begin_token(conv: str) -> tuple[int, float]:
    """Start a reply and return ``(epoch_seq, started_at_secs)`` for fast stream guards."""
    seq, t = _CORE.begin(conv)
    STATE["seq"] = int(seq)
    return int(seq), float(t)


def killed(conv: str) -> str:
    """WHY if the kill switch or an interrupt fired after this conversation's reply began."""
    hit = _CORE.killed_for(conv)
    if hit:
        return str(hit)
    return ""


def wait_for_change(seen_seq: int, timeout_ms: int = 25000) -> dict[str, Any]:
    """GIL-free Rust condvar wait until a kill/interrupt fires or *timeout_ms* elapses."""
    changed, seq, kind, kill_at, int_at, reason, source, said = _CORE.wait_for_change(
        int(seen_seq), max(0, int(timeout_ms))
    )
    return {
        "changed": bool(changed),
        "seq": int(seq),
        "kind": str(kind),
        "kill_at": float(kill_at),
        "interrupt_at": float(int_at),
        "reason": str(reason),
        "source": str(source),
        "said": str(said),
        "rust": RUST_BACKED,
    }


def wait_since(started_seq: int, seconds: float) -> bool:
    """Sleep up to *seconds*, returning True immediately if a kill/interrupt fired."""
    if seconds <= 0:
        return is_aborted(started_seq)
    changed, *_rest = _CORE.wait_for_change(int(started_seq), int(seconds * 1000))
    return bool(changed)


def register_abort(conv: str, callback: Callable[[], None]) -> int:
    """Register a fast cancellation callback (e.g. closing an active HTTP stream)."""
    global _ABORT_NEXT_ID
    with _ABORT_LOCK:
        _ABORT_NEXT_ID += 1
        handle = _ABORT_NEXT_ID
        _ABORTS[handle] = (conv, callback)
        return handle


def unregister_abort(handle: int) -> None:
    with _ABORT_LOCK:
        _ABORTS.pop(handle, None)


def _abort_active(conv: str | None = None) -> int:
    """Immediately fire all registered abort callbacks outside locks."""
    with _ABORT_LOCK:
        targets = [cb for (c, cb) in _ABORTS.values() if conv is None or c == conv]
    for cb in targets:
        try:
            cb()
        except Exception:
            logger.debug("abort hook failed", exc_info=True)
    return len(targets)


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
    # Step 1: lock-free atomic flip & condvar wakeup BEFORE acquiring any lock.
    seq, at = _CORE.interrupt(source)
    WHY = INT_WHY
    STATE["int"] = float(at)
    STATE["seq"] = int(seq)
    # Step 2: abort all in-flight HTTP streams / model races immediately.
    _step("aborts", _abort_active)

    with _LOCK:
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
        _CORE.set_said(say)
    logger.warning("Interrupt (%s, seq=%d): %s", source, seq, say)
    return say


def _fire_actions(source: str, seq: int, at: float) -> str:
    global WHY
    WHY = KILL_WHY
    STATE["at"] = float(at)
    STATE["seq"] = int(seq)
    # Immediately cut off in-flight HTTP streams & racing threads.
    _step("aborts", _abort_active)

    with _LOCK:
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
        _CORE.set_said(say)
    logger.warning("Kill switch (%s, seq=%d): %s", source, seq, say)
    return say


def fire(source: str = "hud") -> str:
    """Stop everything now. Never raises. Returns what EDITH says about it."""
    # Lock-free atomic flip & condvar wakeup BEFORE taking any Python lock.
    seq, at = _CORE.fire(source)
    return _fire_actions(source, int(seq), float(at))


# -- the signal file: a way in that doesn't need the web routes ----------------------------


def _touch() -> None:
    p = str(signal_path())
    _CORE.touch_signal_file(p)
    _SEEN["mtime"] = float(_CORE.seen_signal_mtime())


def check_signal() -> bool:
    """Fire if another process (the desktop app) wrote the signal file since last look."""
    p = str(signal_path())
    if _SEEN["mtime"] == 0.0 and _CORE.seen_signal_mtime() > 0.0:
        _CORE.set_seen_signal_mtime(0.0)
    if _CORE.check_signal_file(p, 30.0):
        _SEEN["mtime"] = float(_CORE.seen_signal_mtime())
        _fire_actions("signal", int(_CORE.epoch()), float(_CORE.kill_at()))
        return True
    return False


_WATCHING = {"on": False}


def watch() -> None:
    """Server start-up: watch the signal file 20 times a second (50 ms latency)."""
    if _WATCHING["on"]:
        return
    _WATCHING["on"] = True
    _CORE.prime_signal_file(str(signal_path()))
    _SEEN["mtime"] = float(_CORE.seen_signal_mtime())

    def loop() -> None:
        while True:
            _step("signal watch", check_signal)
            time.sleep(0.05)

    threading.Thread(target=loop, name="edith-kill-signal", daemon=True).start()
