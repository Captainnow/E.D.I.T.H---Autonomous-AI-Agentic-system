"""Teaching an app's controls: Learn -> which app -> name a control -> click it.

    You:   "Learn the Inzx app"           (or the HUD: Learn mode -> app: Inzx)
    EDITH: brings Inzx forward; the frame and dock follow it
    You:   "search bar"  + click it        -> mapped: search bar
           "next"        + click it        -> mapped: next
           "play"        + click it        -> mapped: play  (also answers "pause")
           "task play song"                -> recording a task from the controls
           click search bar, type a song, press Enter, click the first result
           "done"                          -> task saved: play song (types your song)
           "save"                          -> Inzx's map is written

The name may come just before or just after the click (speech is a beat behind your
hand): a name said within a few seconds of an unnamed click goes to that click.
Clicks in other apps are ignored. Typing is only kept inside a task, where it
becomes the value the command fills in ("play Believer" types "Believer").
"""

from __future__ import annotations

import ctypes
import json
import logging
import math
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from edith.neural_learner import app_map

log = logging.getLogger(__name__)

LATE_NAME_S = 4.0  # a name this soon after an unnamed click goes to that click
DOUBLE_S = 0.45
DRAG_PX = 12
_ARTICLES = {"a", "an", "the", "some", "any", "my", "this", "that"}

_END = re.compile(
    r"^(ok(ay)?[, ]+)?(done|end( the)? task|finish(ed)?( the)?( task)?|that'?s it|task (done|finished|over)|"
    r"stop( the)? task|that'?s the task)$",
    re.I,
)
_TASK = re.compile(
    r"^(ok(ay)?[, ]+)?(now[, ]+)?((new|teach|start|record|add)\s+(a\s+)?)?task\s*(to\s+|called\s+|named\s+|:\s*)?(?P<name>.+)$"
    r"|^(ok(ay)?[, ]+)?(now[, ]+)?(teach you\s+|i'?ll show you\s+)?how to\s+(?P<name2>.+)$",
    re.I,
)
_LABEL_PREFIX = re.compile(
    r"^((ok(ay)?|and|now|so)[, ]+)*(this is|that'?s|it'?s|here'?s|here is|call (it|this)|name (it|this)|"
    r"label( it)?|map( it)?( as)?|this one is|that one is)?\s*((the|my|a|an)\s+)?",
    re.I,
)


def label_of(said: str) -> str:
    """'This is the next button.' -> 'next'; 'search bar' -> 'search bar'."""
    raw = app_map._TAUGHT_AS.sub(
        "", said.strip(" .!?,")
    ).strip()  # "when I say close tabs"
    raw = _LABEL_PREFIX.sub("", raw).strip()
    raw = re.sub(r"\s+(please|now)$", "", raw, flags=re.I)
    return app_map.norm(raw) or raw.lower()


def task_title(said: str) -> str:
    ws = [w for w in re.findall(r"[\w'&.+-]+", said.lower())]
    while ws and ws[-1] in ("please", "now"):
        ws.pop()
    return " ".join(ws)


class MapSession:
    """The teaching state. Fed already-described clicks and keys (see Live for Windows),
    so it is the same in tests and on the desktop."""

    def __init__(
        self, title: str, app: str = "", on_badge: Callable[[str], None] | None = None
    ) -> None:
        self.title = title.strip() or "the app"
        self.app = ""
        self.base: dict[str, Any] = {}
        self.controls: dict[str, dict[str, Any]] = {}
        self.tasks: dict[str, dict[str, Any]] = {}
        self.pending: str | None = None
        self.task: dict[str, Any] | None = None
        self.text, self.text_eg_t = "", 0.0
        self.orphan: tuple[dict[str, Any], float] | None = (
            None  # an unnamed click, waiting for its name
        )
        self.last_auto: tuple[str, float] | None = (
            None  # in a task: an unnamed control, renamable
        )
        self.last_click: tuple[str, float] | None = None
        self.history: list[tuple] = []
        self.paused = False
        self.started = time.time()
        self.badge = on_badge or (lambda _msg: None)
        self.lock = threading.RLock()
        if app:
            self.bind(app)

    # -- what is known ------------------------------------------------------------------
    def bind(self, exe: str) -> None:
        if not self.app and exe:
            self.app = exe.lower()
            self.base = app_map.load(self.app) or {}

    def all_controls(self) -> dict[str, dict[str, Any]]:
        return {**self.base.get("controls", {}), **self.controls}

    def known_at(self, ctrl: dict[str, Any]) -> str | None:
        """A control already mapped at this place (or with this identity)."""
        w, h = ctrl.get("win") or (1000, 700)
        here = app_map.point_of(ctrl, (0, 0, w, h))
        uia = ctrl.get("uia") or {}
        best, best_d = None, 14.0
        for name, c in self.all_controls().items():
            if app_map.strong_identity(uia) and (c.get("uia") or {}) == uia:
                return name
            d = math.dist(here, app_map.point_of(c, (0, 0, w, h)))
            if d < best_d:
                best, best_d = name, d
        return best

    def visible(self) -> list[str]:
        return sorted(k for k in self.all_controls() if not k.startswith("~"))

    # -- the hand -----------------------------------------------------------------------
    def _set(self, name: str, ctrl: dict[str, Any]) -> dict[str, Any] | None:
        prev = self.controls.get(name)
        self.controls[name] = {
            **ctrl,
            "kind": app_map.kind_of(ctrl.get("uia") or {}, name),
            "ts": int(time.time()),
        }
        return prev

    def on_click(self, info: dict[str, Any]) -> None:
        """A left click, described: app, uia, label, zone, vis, ax, ay, win, dpi, t."""
        with self.lock:
            if self.paused:
                return
            exe = (info.get("app") or "").lower()
            if not exe:
                return
            if self.app and exe != self.app:
                self.badge(
                    f"That's {exe.removesuffix('.exe')}, not {self.title}: not mapped"
                )
                return
            self.bind(exe)
            t = info.get("t", time.monotonic())
            ctrl = {
                k: info[k]
                for k in ("uia", "label", "zone", "vis", "ax", "ay", "win", "dpi")
                if k in info
            }
            if self.task is not None:
                self._task_click(ctrl, t)
            elif self.pending:
                name, self.pending = self.pending, None
                prev = self._set(name, ctrl)
                self.history.append(("control", name, prev))
                self.badge(f"Mapped \u201c{name}\u201d")
            else:
                known = self.known_at(ctrl)
                if known and not known.startswith("~"):
                    self.badge(f"That's \u201c{known}\u201d")
                else:
                    self.orphan = (ctrl, t)
                    self.badge("What is this? Say or type its name")
                self.last_click = ("", t)

    def _task_click(self, ctrl: dict[str, Any], t: float) -> None:
        assert self.task is not None
        self._flush(t)
        steps = self.task["steps"]
        created, prev = None, None
        if self.pending:
            name, self.pending = self.pending, None
            prev, created = self._set(name, ctrl), name
        else:
            name = self.known_at(ctrl)
            if name is None:
                name = f"~{self.task['name']} {len(steps) + 1}"
                prev, created = self._set(name, ctrl), name
                self.last_auto = (name, t)
        last = steps[-1] if steps else None
        if (
            last
            and last["do"] == "click"
            and last["c"] == name
            and self.last_click
            and t - self.last_click[1] < DOUBLE_S
        ):
            last["n"] = 2
            self.badge(f"Step {len(steps)}: double-click {name.lstrip('~')}")
        else:
            steps.append({"do": "click", "c": name})
            self.history.append(("step", created, prev))
            shown = "a new spot" if name.startswith("~") else f"\u201c{name}\u201d"
            self.badge(f"Step {len(steps)}: click {shown}")
        self.last_click = (name, t)

    def on_key(
        self,
        chord: str | None = None,
        ch: str | None = None,
        secret: bool = False,
        t: float | None = None,
    ) -> None:
        with self.lock:
            if self.paused or self.task is None:
                return
            t = time.monotonic() if t is None else t
            if secret:
                self.task["secret"] = True
                self.text = ""
                self.badge("A password box: I won't keep what you type there")
                return
            if ch == "\b":
                self.text = self.text[:-1]
                return
            if ch:
                self.text += ch
                return
            if chord:
                self._flush(t)
                self.task["steps"].append({"do": "key", "k": chord})
                self.history.append(("step", None, None))
                self.badge(f"Step {len(self.task['steps'])}: {chord}")

    def _flush(self, t: float) -> None:
        if self.task is None or not self.text.strip():
            self.text = ""
            return
        n = sum(1 for s in self.task["steps"] if s["do"] == "type")
        self.task["steps"].append(
            {"do": "type", "slot": f"text{n + 1}", "eg": self.text.strip()[:120]}
        )
        self.history.append(("step", None, None))
        self.badge(
            f"Step {len(self.task['steps'])}: type \u201c{self.text.strip()[:40]}\u201d (filled from your command)"
        )
        self.text = ""

    # -- the voice (or the HUD's name box) ----------------------------------------------
    def on_say(self, said: str) -> str:
        with self.lock:
            if self.paused:
                return "Paused; say resume to carry on."
            text = said.strip(" .!?")
            if not text:
                return ""
            if _END.match(text):
                return (
                    self.end_task()
                    if self.task is not None
                    else "No task is being taught. Say save to keep the map."
                )
            if m := _TASK.match(text):
                return self.start_task(m.group("name") or m.group("name2") or "")
            return self.name_next(text)

    def name_next(self, said: str) -> str:
        with self.lock:
            name = label_of(said)
            if not name:
                return "What is that control called?"
            if name.startswith("~"):
                name = name.lstrip("~")
            now = time.monotonic()
            if (
                self.task is None
                and self.orphan
                and now - self.orphan[1] <= LATE_NAME_S
            ):
                ctrl, _ = self.orphan
                self.orphan = None
                prev = self._set(name, ctrl)
                self.history.append(("control", name, prev))
                self.badge(f"Mapped \u201c{name}\u201d")
                return f"Mapped {name}."
            if (
                self.task is not None
                and self.last_auto
                and now - self.last_auto[1] <= LATE_NAME_S
            ):
                old, _ = self.last_auto
                self.last_auto = None
                ctrl = self.controls.pop(old)
                self._set(name, ctrl)
                for st in self.task["steps"]:
                    if st.get("c") == old:
                        st["c"] = name
                self.history = [
                    (k, name if c == old else c, p) for k, c, p in self.history
                ]
                self.badge(f"Mapped \u201c{name}\u201d")
                return f"Mapped {name}."
            self.pending = name
            self.badge(f"Now click \u201c{name}\u201d in {self.title}")
            return f"Click the {name}."

    def start_task(self, said: str) -> str:
        with self.lock:
            name = task_title(said)
            if not name:
                return "Which task? Say: task, and its name, like task play song."
            if self.task is not None:
                self.end_task()
            self.task = {"name": name, "steps": []}
            self.pending, self.orphan, self.text = None, None, ""
            self.badge(f"Task \u201c{name}\u201d: do it now, then say done")
            return f"Show me how to {name} in {self.title}, then say done."

    def end_task(self) -> str:
        with self.lock:
            task, self.task = self.task, None
            if task is None:
                return "No task is being taught."
            if self.text:
                self._flush_into(task)
            steps = task["steps"]
            if not any(s["do"] in ("click", "type", "key") for s in steps):
                self.history = [h for h in self.history if h[0] != "step"]
                return f"Nothing was shown for {task['name']}, so I didn't keep it."
            ws = task["name"].split()
            verb = ws[0]
            obj = [w for w in ws[1:] if w not in _ARTICLES]
            obj_word = obj[-1] if obj else "text"
            slots = []
            for s in steps:
                if s["do"] == "type":
                    s["slot"] = obj_word if not slots else f"{obj_word}{len(slots) + 1}"
                    slots.append(s["slot"])
            self.tasks[task["name"]] = {
                "name": task["name"],
                "verb": verb,
                "object": obj_word if slots else "",
                "slots": slots,
                "steps": steps,
                "secret": bool(task.get("secret")),
                "ts": int(time.time()),
            }
            # The task's steps are its own now: one undo removes the whole task.
            self.history = [h for h in self.history if h[0] != "step"] + [
                ("task", task["name"], None)
            ]
            self.badge(f"Task \u201c{task['name']}\u201d kept: {len(steps)} steps")
            say = f"Kept {task['name']}: {len(steps)} steps."
            if slots:
                say += f' Say "{verb} <{obj_word}> in {self.title}" to use it.'
            return say

    def _flush_into(self, task: dict[str, Any]) -> None:
        cur, self.task = self.task, task
        try:
            self._flush(time.monotonic())
        finally:
            self.task = cur

    # -- corrections ----------------------------------------------------------------------
    def undo(self) -> str:
        with self.lock:
            if self.task is not None and self.text:
                self.text = ""
                return "Cleared what you typed."
            if not self.history:
                if self.task is not None:
                    name, self.task = self.task["name"], None
                    return f"Dropped the task {name}."
                return "Nothing to undo."
            kind, name, prev = self.history.pop()
            if kind == "step" and self.task is not None and self.task["steps"]:
                st = self.task["steps"].pop()
                if name:
                    self.controls.pop(
                        name, None
                    ) if prev is None else self.controls.__setitem__(name, prev)
                shown = st.get("c", st.get("k", st.get("eg", ""))).lstrip("~")
                self.badge(f"Removed step: {shown}")
                return "Removed the last step."
            if kind == "control":
                self.controls.pop(
                    name, None
                ) if prev is None else self.controls.__setitem__(name, prev)
                self.badge(f"Unmapped \u201c{name}\u201d")
                return f"Unmapped {name}."
            if kind == "task":
                self.tasks.pop(name, None)
                self.badge(f"Removed the task \u201c{name}\u201d")
                return f"Removed the task {name}."
            return "Nothing to undo."

    # -- the result -----------------------------------------------------------------------
    def compile(self) -> dict[str, Any] | None:
        """The app's map with what was taught now merged in, or None if nothing was."""
        with self.lock:
            if self.task is not None:
                self.end_task()
            if not self.app or not (self.controls or self.tasks):
                return None
            m = dict(self.base) if self.base else app_map.empty(self.app, self.title)
            m["controls"] = {**m.get("controls", {}), **self.controls}
            m["tasks"] = {**m.get("tasks", {}), **self.tasks}
            used = {s.get("c") for t in m["tasks"].values() for s in t["steps"]}
            m["controls"] = {
                k: v
                for k, v in m["controls"].items()
                if not k.startswith("~") or k in used
            }
            aliases = set(m.get("aliases", []))
            aliases |= {app_map.norm(self.title), self.app.removesuffix(".exe")}
            m["aliases"] = sorted(a for a in aliases if a)
            m["title"] = (
                self.title if self.title != "the app" else m.get("title", self.app)
            )
            m["used"] = int(time.time())
            return m

    def status(self) -> dict[str, Any]:
        with self.lock:
            return {
                "on": True,
                "mode": "map",
                "task": f"Mapping {self.title}",
                "app": self.title,
                "state": "paused" if self.paused else "rec",
                "controls": self.visible(),
                "tasks": sorted({*self.base.get("tasks", {}), *self.tasks}),
                "pending": self.pending,
                "teaching": self.task["name"] if self.task else None,
                "task_steps": len(self.task["steps"]) if self.task else 0,
                "steps": len(self.controls)
                + len(self.tasks)
                + (len(self.task["steps"]) if self.task else 0),
            }


# -- on the desktop (Windows) ------------------------------------------------------------


class Live:
    """The hooks, the worker that describes each click, and the HUD frame + dock."""

    def __init__(self, s: MapSession) -> None:
        from edith.neural_learner import recorder

        self.s = s
        self.hud_hwnds: set[int] = set()
        self.targets = recorder.Targets(self._ignore)
        self.down: tuple[int, int] | None = None
        import queue

        self.q: queue.Queue = queue.Queue()
        self.hooks = recorder.Hooks(self.q.put)
        self.hud: subprocess.Popen | None = None
        self.stop_evt = threading.Event()
        self.worker = threading.Thread(
            target=self._run, daemon=True, name="edith-map-worker"
        )

    def _ignore(self, hwnd: int) -> bool:
        from edith.server import desktop_control as dc

        return hwnd in self.hud_hwnds or dc._ours(hwnd)

    def start(self) -> None:
        self.hud = subprocess.Popen(
            [
                sys.executable,
                str(Path(__file__).with_name("recorder_hud.py")),
                "--task",
                self.s.status()["task"],
                "--ignore-pid",
                str(os.getpid()),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        threading.Thread(
            target=self._read_hud, daemon=True, name="edith-map-hud"
        ).start()
        self.worker.start()
        self.hooks.start()
        self.send(state="rec", steps=0)

    def send(self, **msg: Any) -> None:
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

    def _run(self) -> None:
        while not self.stop_evt.is_set():
            ev = self.q.get()
            if ev is None:
                break
            try:
                self._handle(ev)
            except Exception:
                log.warning("Mapping: couldn't read one event", exc_info=True)

    def _handle(self, ev: tuple) -> None:
        from edith.neural_learner import recorder

        if ev[0] == "mouse":
            _, kind, btn, x, y, _delta, t = ev
            if btn != "left":
                return
            if kind == "down":
                self.down = (x, y)
            elif kind == "up":
                moved = self.down is not None and math.dist(self.down, (x, y)) > DRAG_PX
                self.down = None
                if not moved and (info := self.describe(x, y, t)):
                    self.s.on_click(info)
            return
        _, vk, scan, mods, caps, t = ev
        if self.s.task is None:
            return
        target = self.targets.focused()
        if target is None:
            return
        chord = recorder.key_name(vk, set(mods))
        if chord:
            self.s.on_key(
                chord=chord, t=t, secret=bool(target.get("secret")) and chord != "enter"
            )
        elif vk == 0x08:
            self.s.on_key(ch="\b", t=t)
        else:
            ch = recorder.char_of(vk, scan, mods, caps)
            if ch and ch.isprintable():
                self.s.on_key(ch=ch, t=t, secret=bool(target.get("secret")))

    def describe(self, x: int, y: int, t: float) -> dict[str, Any] | None:
        import ctypes.wintypes as w

        from edith.server import screen_sight

        target = self.targets.at(x, y)  # None for EDITH's own windows
        if target is None:
            return None
        top = self.targets._top(ctypes.windll.user32.WindowFromPoint(w.POINT(x, y)))
        box = screen_sight.window_rect(top)
        if box is None:
            return None
        try:
            dpi = int(ctypes.windll.user32.GetDpiForWindow(top)) or 96
        except Exception:
            dpi = 96
        return {
            **target,
            **app_map.anchor_of(x, y, box),
            "win": [box[2] - box[0], box[3] - box[1]],
            "dpi": dpi,
            "t": t,
        }

    def stop(self) -> None:
        self.hooks.stop()
        self.stop_evt.set()
        self.q.put(None)
        self.worker.join(3)
        self.send(quit=True)
        if self.hud:
            try:
                self.hud.wait(3)
            except subprocess.TimeoutExpired:
                self.hud.kill()


SESSION: MapSession | None = None
LIVE: Live | None = None
_LOCK = threading.Lock()


def active() -> bool:
    return SESSION is not None


def in_task() -> bool:
    return SESSION is not None and SESSION.task is not None


def _badge(msg: str) -> None:
    if LIVE is not None and SESSION is not None:
        LIVE.send(badge=msg, steps=SESSION.status()["steps"])


def _bring(title: str, launch: bool) -> str:
    """The app forward (opened if asked to); its exe, or "" when it isn't up."""
    from edith.neural_learner import replay
    from edith.server import window_lock

    stem = app_map.norm(title) or title.lower()
    if window_lock.bring_forward(stem) is None:
        if not launch:
            return ""
        try:
            from edith.server import launcher

            launcher.open_anything(stem, f"open {stem}")
        except Exception:
            log.warning("Couldn't open %s to map it", stem, exc_info=True)
    end = time.monotonic() + 10
    while time.monotonic() < end:
        app = replay._front_app()
        if (
            app
            and app not in ("python.exe", "pythonw.exe", "explorer.exe")
            and stem.split()[0][:3] in app
        ):
            return app
        time.sleep(0.25)
    return ""


def start(title: str, launch: bool = True) -> str | None:
    """Start mapping *title*. With launch False, only an app that is already open."""
    global SESSION, LIVE
    from edith.neural_learner import session as recording

    title = re.sub(
        r"\s+(app|application|player)$", "", title.strip(" .!?"), flags=re.I
    ).strip()
    with _LOCK:
        if SESSION is not None:
            return f"I'm already mapping {SESSION.title}. Say save or cancel first."
        if recording.SESSION is not None:
            return (
                f'I\'m recording "{recording.SESSION.task}". Say save or cancel first.'
            )
        if not title:
            return "Which app should I learn? Say: learn the Inzx app."
        exe = ""
        try:
            exe = _bring(title, launch)
        except Exception:
            log.warning("bringing %s forward failed", title, exc_info=True)
        if not exe and not launch:
            return None  # "learn spanish": not an app that is open
        SESSION = MapSession(
            title.title() if title.islower() else title, exe, on_badge=_badge
        )
        LIVE = Live(SESSION)
        LIVE.start()
    known = SESSION.visible()
    first = f" I know {len(known)} of its controls already." if known else ""
    where = "" if exe else f" Open {SESSION.title}, then:"
    return (
        f"Learning {SESSION.title}.{first}{where} Say a control's name, like search bar or next, "
        "and click it. Say task and a name to teach a task, then done. Say save when you're finished."
    )


def narrate(text: str) -> str:
    s = SESSION
    return s.on_say(text) if s is not None else ""


def name_next(label: str) -> str:
    s = SESSION
    return s.name_next(label) if s is not None else "I'm not learning an app right now."


def start_task(name: str) -> str:
    s = SESSION
    return s.start_task(name) if s is not None else "I'm not learning an app right now."


def end_task() -> str:
    s = SESSION
    return s.end_task() if s is not None else "I'm not learning an app right now."


def undo() -> str:
    s = SESSION
    out = s.undo() if s is not None else "I'm not learning an app right now."
    if LIVE is not None and s is not None:
        LIVE.send(steps=s.status()["steps"])
    return out


def pause(on: bool = True) -> str:
    s = SESSION
    if s is None:
        return "I'm not learning an app right now."
    s.paused = on
    if LIVE is not None:
        LIVE.send(state="paused" if on else "rec")
    return "Paused." if on else "Carrying on."


def status() -> dict[str, Any]:
    s = SESSION
    return s.status() if s is not None else {"on": False}


def _close() -> MapSession | None:
    global SESSION, LIVE
    with _LOCK:
        s, live, SESSION, LIVE = SESSION, LIVE, None, None
    if live is not None:
        live.stop()
    return s


def cancel() -> str:
    s = _close()
    if s is None:
        return "I'm not learning an app right now."
    return f"Cancelled. Nothing new was kept for {s.title}."


def save() -> str:
    s = SESSION
    if s is None:
        return "I'm not learning an app right now."
    m = s.compile()
    _close()
    if m is None:
        return f"Nothing new was mapped in {s.title}, so there's nothing to save."
    path = app_map.save(m)
    ctrls = sorted(k for k in m["controls"] if not k.startswith("~"))
    tasks = sorted(m["tasks"])
    log.info(
        "Mapped %s: %d controls, %d tasks -> %s (%d bytes)",
        m["title"],
        len(ctrls),
        len(tasks),
        path.name,
        path.stat().st_size,
    )
    say = f"Saved {m['title']}: {len(ctrls)} control{'s' * (len(ctrls) != 1)}"
    say += f" ({', '.join(ctrls[:8])})" if ctrls else ""
    if tasks:
        say += (
            f" and {len(tasks)} task{'s' * (len(tasks) != 1)} ({', '.join(tasks[:5])})"
        )
    eg = ctrls[0] if ctrls else ""
    return say + (f'. Try: "{eg}".' if eg else ".")
