"""One learning session: "learn how to X" -> HUD + recording -> Save -> .eskill.

Recording runs inside EDITH's server process (it already has UI Automation and
the screen tools loaded); the HUD is a separate, tiny tkinter process that only
draws, so the overlay itself stays light. They talk over the HUD's stdin/stdout
in JSON lines.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from edith.neural_learner import eskill, gestures, index, zones

log = logging.getLogger(__name__)

_LOCK = threading.Lock()
_LAST_COMMAND: dict[str, str] = {}  # conversation -> the user's last real command


def note_command(conv: str, text: str) -> None:
    """Remembered so "No, learn how to do this" knows what "this" was."""
    _LAST_COMMAND[conv] = text[:200]


def task_name(said: str) -> str:
    m = re.search(r"learn (?:how )?to (.+)", said, re.I)
    name = (m.group(1) if m else said).strip(" .!?")
    return re.sub(r"\s+", " ", name)[:80]


class Session:
    def __init__(
        self, task: str, corrective: bool = False, for_command: str | None = None
    ) -> None:
        from edith.neural_learner import recorder

        self.task = task
        self.corrective = corrective
        self.for_command = for_command
        self.started = time.time()
        self.paused = False
        self.full = False
        self.hud_hwnds: set[int] = set()
        self.builder = gestures.Builder(double_click_ms=_double_click_ms())
        self.targets = recorder.Targets(self._ignore)
        self.worker = recorder.Worker(self.builder, self.targets, self._on_step)
        self.hooks = recorder.Hooks(self.worker.push)
        self.hud: subprocess.Popen | None = None
        self.said: list[str] = []  # narration, for the index

    # -- life ---------------------------------------------------------------------
    def start(self) -> None:
        self.hud = subprocess.Popen(
            # by file path: the HUD loads only tkinter, not EDITH's packages
            [
                sys.executable,
                str(Path(__file__).with_name("recorder_hud.py")),
                "--task",
                self.task,
                "--ignore-pid",  # EDITH's own windows are never the app being taught
                str(os.getpid()),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        threading.Thread(
            target=self._read_hud, daemon=True, name="edith-learn-hud"
        ).start()
        self.worker.start()
        self.hooks.start()
        self._send(state="rec", steps=0)

    def _ignore(self, hwnd: int) -> bool:
        from edith.server import desktop_control as dc

        return hwnd in self.hud_hwnds or dc._ours(hwnd)

    def _send(self, **msg: Any) -> None:
        try:
            if self.hud and self.hud.stdin:
                self.hud.stdin.write(json.dumps(msg) + "\n")
                self.hud.stdin.flush()
        except (OSError, ValueError):
            pass

    def _read_hud(self) -> None:
        assert self.hud and self.hud.stdout
        for line in self.hud.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if "hwnds" in msg:
                self.hud_hwnds = set(msg["hwnds"])
            cmd = msg.get("cmd")
            if cmd in ("pause", "play"):
                pause(cmd == "pause")
            elif cmd == "save":
                threading.Thread(target=save, daemon=True).start()
            elif cmd == "cancel":
                threading.Thread(target=cancel, daemon=True).start()
            elif cmd == "undo":
                undo()

    def _on_step(self, step: dict[str, Any]) -> None:
        t = step.get("t") or step.get("from") or {}
        n = len(self.builder.out)
        if step["g"] == "undo":
            gone = step.get("removed") or {}
            label = (
                (gone.get("t") or gone.get("from") or {}).get("label")
                or gone.get("text")
                or ""
            )
            self._send(
                badge=f"Removed: {label[:60]}" if gone else "Nothing to remove", steps=n
            )
            return
        if step["g"] == "say":
            self.said.append(step["text"])
            self._send(badge=f"\u201c{step['text'][:70]}\u201d", voice=True, steps=n)
        else:
            what = step["g"] if step["g"] != "click" else "click"
            self._send(
                badge=zones.badge(
                    t.get("zone", ""), t.get("label", ""), step.get("n", 1), what
                ),
                steps=n,
            )
        if n >= gestures.MAX_STEPS - 1 and not self.full:
            self.full = True
            pause(True)
            self._send(note="Memory for this skill is full: save it, or cancel.")

    def stop(self) -> None:
        self.hooks.stop()
        self.worker.stop()
        self._send(quit=True)
        if self.hud:
            try:
                self.hud.wait(3)
            except subprocess.TimeoutExpired:
                self.hud.kill()


SESSION: Session | None = None


def _double_click_ms() -> int:
    try:
        return int(ctypes.windll.user32.GetDoubleClickTime())
    except Exception:
        return 500


def _map():
    """Mapping an app's controls (mapper.py) shares the learn commands and the HUD."""
    from edith.neural_learner import mapper

    return mapper if mapper.active() else None


def active() -> bool:
    return SESSION is not None or _map() is not None


def start(task: str, corrective: bool = False, for_command: str | None = None) -> str:
    global SESSION
    if (mp := _map()) is not None:
        return f"I'm mapping {mp.SESSION.title}. Say save or cancel first."
    with _LOCK:
        if SESSION is not None:
            return f'I\'m already learning "{SESSION.task}". Say save or cancel first.'
        if not task:
            return "What should I learn? Say: learn how to, and the step."
        s = Session(task, corrective, for_command)
        s.start()
        SESSION = s
    return (
        f'Learning "{task}". Switch to the app and do it once; talk me through it '
        "if you like. Say pause, save or cancel, or use the buttons."
    )


def narrate(text: str) -> str:
    """Speech while learning: recorded as the intent of the steps, never acted on."""
    if (mp := _map()) is not None:
        return mp.narrate(text)
    s = SESSION
    if s is None:
        return ""
    if s.paused:
        return "Paused; say play to carry on."
    s.worker.push(("say", text, time.time() - s.started))
    return "Noted."


def undo() -> str:
    """Remove the last recorded step (a stray click), in order with the input queue."""
    if (mp := _map()) is not None:
        return mp.undo()
    s = SESSION
    if s is None:
        return "I'm not learning anything right now."
    s.worker.q.put(("undo",))  # even while paused: undo is a correction, not input
    return "Removed the last step."


def status() -> dict[str, Any]:
    """What the HUD's Learn button shows."""
    if (mp := _map()) is not None:
        return mp.status()
    s = SESSION
    if s is None:
        return {"on": False}
    return {
        "on": True,
        "task": s.task,
        "state": "paused" if s.paused else "rec",
        "steps": len(s.builder.out),
    }


def pause(on: bool = True) -> str:
    if (mp := _map()) is not None:
        return mp.pause(on)
    s = SESSION
    if s is None:
        return "I'm not learning anything right now."
    s.paused = on
    (s.worker.paused.set if on else s.worker.paused.clear)()
    s._send(state="paused" if on else "rec")
    return "Paused." if on else "Recording again."


def cancel() -> str:
    global SESSION
    if (mp := _map()) is not None:
        return mp.cancel()
    with _LOCK:
        s, SESSION = SESSION, None
    if s is None:
        return "I'm not learning anything right now."
    s.stop()
    s.builder.out.clear()
    return f'Cancelled. I didn\'t keep "{s.task}".'


def save(name: str | None = None) -> str:
    """Compile the recording into an .eskill and add it to the index."""
    global SESSION
    if (mp := _map()) is not None:
        return mp.save()
    with _LOCK:
        s, SESSION = SESSION, None
    if s is None:
        return "I'm not learning anything right now."
    s.hooks.stop()  # no more input; then let the worker finish what it has
    time.sleep(0.15)
    s.worker.stop()
    try:
        final = s.targets.window_state(
            s.targets._top(ctypes.windll.user32.GetForegroundWindow())
        )
    except Exception:
        final = None
    steps = s.builder.finish(final)
    s.builder.out.clear()  # the recording buffer is freed the moment it is compiled
    s._send(quit=True)
    if s.hud:
        try:
            s.hud.wait(3)
        except subprocess.TimeoutExpired:
            s.hud.kill()
    hand = [st for st in steps if st["g"] != "say"]
    if not hand:
        return "Nothing was recorded, so there's nothing to save."
    apps = [st.get("t", st.get("from", {})).get("app", "") for st in hand]
    apps = [a for a in apps if a] or [""]
    app = max(set(apps), key=apps.count) if apps else ""
    meta = {
        "name": (name or s.task)[:80],
        "app": app,
        "created": int(time.time()),
        "seconds": round(time.time() - s.started, 1),
        "corrective": s.corrective,
        "for": s.for_command,
        "kind": "part",  # a building block of bigger tasks, never a whole task on its own
    }
    path, size, ms = eskill.write(index.folder(), meta, steps)
    index.add(
        {
            "id": path.stem,
            "name": meta["name"],
            "app": app,
            "steps": len(hand),
            "file": path.name,
            "kb": round(size / 1024, 1),
            "params": len(eskill.params_of(steps)),
            "corrective": s.corrective,
            "for": s.for_command,
            "secret": any(st.get("secret") for st in steps),
            "said": " ".join(s.said)[:160],  # narration: more words to find it by
            "runs": "",
            "ts": meta["created"],
        }
    )
    log.info(
        "Learned %s: %d steps, %d bytes, compiled in %.1f ms",
        path.name,
        len(steps),
        size,
        ms,
    )
    told = len(steps) - len(hand)
    return (
        f'Learned "{meta["name"]}": {len(hand)} steps'
        + (f" with {told} spoken note{'s' * (told != 1)}" if told else "")
        + f", {size / 1024:.0f} KB. I can use it as a step from now on."
    )
