"""Watches your mouse and keyboard while EDITH learns (Windows low-level hooks).

The hook callbacks only queue the raw event and return at once, so input never
lags. A worker thread turns each event into a *target*: the app, its ergonomic
zone, the control's UIA signature and a 64x64 picture. The pointer position is
used for that and then dropped; it never reaches a step.

Ignored: EDITH's own windows (HUD, recording dock), input other programs inject
(EDITH's own replay included), and anything typed into a password box or a
secrets window (only "a secret was typed here" is kept).
"""

from __future__ import annotations

import ctypes
import logging
import math
import queue
import threading
import time
from ctypes import wintypes as w
from typing import Any, Callable

from edith.neural_learner import signature, zones

log = logging.getLogger(__name__)

WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
WM_QUIT = 0x0012
MOUSE_MSGS = {
    0x0201: ("down", "left"),
    0x0202: ("up", "left"),
    0x0204: ("down", "right"),
    0x0205: ("up", "right"),
    0x0207: ("down", "middle"),
    0x0208: ("up", "middle"),
    0x020A: ("wheel", ""),
}
KEY_DOWN = {0x0100, 0x0104}
DRAG_PX = 12  # moved further than this between press and release: a drag
MODS = {
    0x10: "shift",
    0xA0: "shift",
    0xA1: "shift",
    0x11: "ctrl",
    0xA2: "ctrl",
    0xA3: "ctrl",
    0x12: "alt",
    0xA4: "alt",
    0xA5: "alt",
    0x5B: "win",
    0x5C: "win",
}
NAMED = {
    0x0D: "enter",
    0x09: "tab",
    0x1B: "esc",
    0x2E: "delete",
    0x26: "up",
    0x28: "down",
    0x25: "left",
    0x27: "right",
    0x21: "pageup",
    0x22: "pagedown",
    0x24: "home",
    0x23: "end",
    0x2D: "insert",
    0x20: "space",
    **{0x6F + i: f"f{i}" for i in range(1, 13)},
}


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", w.POINT),
        ("mouseData", w.DWORD),
        ("flags", w.DWORD),
        ("time", w.DWORD),
        ("extra", ctypes.c_size_t),
    ]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vk", w.DWORD),
        ("scan", w.DWORD),
        ("flags", w.DWORD),
        ("time", w.DWORD),
        ("extra", ctypes.c_size_t),
    ]


HOOKPROC = getattr(
    ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE
)(  # Windows; CFUNCTYPE keeps tests importable
    ctypes.c_ssize_t, ctypes.c_int, w.WPARAM, w.LPARAM
)


def key_name(vk: int, mods: set[str]) -> str | None:
    """A chord EDITH can press again ("ctrl+s"), or None for plain typing."""
    if vk in MODS:
        return None
    base = NAMED.get(vk) or (
        chr(vk).lower() if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A else None
    )
    held = [m for m in ("ctrl", "alt", "shift", "win") if m in mods]
    if any(m in mods for m in ("ctrl", "alt", "win")):
        return "+".join(held + [base]) if base else None
    if vk in NAMED and vk != 0x20:  # Enter, Tab, arrows, F-keys...
        return "+".join(held + [NAMED[vk]])
    return None


class Hooks:
    """Low-level mouse + keyboard hooks on their own message-loop thread."""

    def __init__(self, on_event: Callable[[tuple], None]) -> None:
        self.on_event = on_event
        self.thread: threading.Thread | None = None
        self.tid = 0
        self.mods: set[str] = set()

    def start(self) -> None:
        ready = threading.Event()
        self.thread = threading.Thread(
            target=self._run, args=(ready,), daemon=True, name="edith-learn-hooks"
        )
        self.thread.start()
        ready.wait(3)

    def stop(self) -> None:
        if self.tid:
            ctypes.windll.user32.PostThreadMessageW(self.tid, WM_QUIT, 0, 0)
        if self.thread:
            self.thread.join(2)

    def _run(self, ready: threading.Event) -> None:
        u32, k32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
        u32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, w.HINSTANCE, w.DWORD]
        u32.SetWindowsHookExW.restype = w.HHOOK
        u32.CallNextHookEx.argtypes = [w.HHOOK, ctypes.c_int, w.WPARAM, w.LPARAM]
        u32.CallNextHookEx.restype = ctypes.c_ssize_t
        self.tid = k32.GetCurrentThreadId()

        def mouse(code, wparam, lparam):
            if code == 0 and wparam in MOUSE_MSGS:
                m = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                if (
                    not m.flags & 0x1
                ):  # LLMHF_INJECTED: not EDITH's (or any program's) own input
                    kind, btn = MOUSE_MSGS[wparam]
                    delta = (
                        ctypes.c_short(m.mouseData >> 16).value
                        if kind == "wheel"
                        else 0
                    )
                    self.on_event(
                        ("mouse", kind, btn, m.pt.x, m.pt.y, delta, time.monotonic())
                    )
            return u32.CallNextHookEx(None, code, wparam, lparam)

        def keyboard(code, wparam, lparam):
            if code == 0:
                k = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if not k.flags & 0x10:  # LLKHF_INJECTED
                    down = wparam in KEY_DOWN
                    if k.vk in MODS:
                        (self.mods.add if down else self.mods.discard)(MODS[k.vk])
                    elif down:
                        caps = bool(u32.GetKeyState(0x14) & 1)
                        self.on_event(
                            (
                                "key",
                                k.vk,
                                k.scan,
                                frozenset(self.mods),
                                caps,
                                time.monotonic(),
                            )
                        )
            return u32.CallNextHookEx(None, code, wparam, lparam)

        self._procs = (HOOKPROC(mouse), HOOKPROC(keyboard))  # keep alive
        hm = u32.SetWindowsHookExW(WH_MOUSE_LL, self._procs[0], None, 0)
        hk = u32.SetWindowsHookExW(WH_KEYBOARD_LL, self._procs[1], None, 0)
        ready.set()
        msg = w.MSG()
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u32.TranslateMessage(ctypes.byref(msg))
            u32.DispatchMessageW(ctypes.byref(msg))
        u32.UnhookWindowsHookEx(hm)
        u32.UnhookWindowsHookEx(hk)


def char_of(vk: int, scan: int, mods: frozenset, caps: bool) -> str:
    """The character a key types in the foreground window's keyboard layout."""
    u32 = ctypes.WinDLL("user32")
    state = (ctypes.c_ubyte * 256)()
    if "shift" in mods:
        state[0x10] = 0x80
    if caps:
        state[0x14] = 0x01
    buf = ctypes.create_unicode_buffer(8)
    tid = u32.GetWindowThreadProcessId(u32.GetForegroundWindow(), None)
    layout = u32.GetKeyboardLayout(tid)
    n = u32.ToUnicodeEx(
        vk, scan, state, buf, 8, 0x4, layout
    )  # 0x4: leave the keyboard state alone
    return buf.value[:n] if n > 0 else ""


class Targets:
    """Describes what is under a point / has focus, without keeping where it is."""

    def __init__(self, ignore: Callable[[int], bool]) -> None:
        self.ignore = ignore
        self._focus_cache: tuple[float, int, dict] | None = None

    @staticmethod
    def _top(hwnd: int) -> int:
        return ctypes.windll.user32.GetAncestor(hwnd, 2)  # GA_ROOT

    @staticmethod
    def window_state(top: int) -> dict[str, Any]:
        u32 = ctypes.windll.user32
        title, cls = ctypes.create_unicode_buffer(120), ctypes.create_unicode_buffer(80)
        u32.GetWindowTextW(top, title, 120)
        u32.GetClassNameW(top, cls, 80)
        style = u32.GetWindowLongW(top, -16)
        popup = (
            bool(style & 0x80000000) and not style & 0x00C00000
        )  # WS_POPUP without a caption
        return {"cls": cls.value, "title": title.value[:60], "popup": popup}

    @staticmethod
    def app_of(top: int) -> str:
        u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
        pid = w.DWORD()
        u32.GetWindowThreadProcessId(top, ctypes.byref(pid))
        h = k32.OpenProcess(
            0x1000, False, pid.value
        )  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf, size = ctypes.create_unicode_buffer(400), w.DWORD(400)
            ok = k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
            return buf.value.rsplit("\\", 1)[-1] if ok else ""
        finally:
            k32.CloseHandle(h)

    def _describe(
        self, top: int, ctrl: Any, rx: float, ry: float, crop
    ) -> dict[str, Any]:
        from edith.server import desktop_control as dc

        state = self.window_state(top)
        ancestors: list[str] = []
        try:
            p = ctrl.GetParentControl()
            for _ in range(6):
                if p is None:
                    break
                ancestors.append(f"{p.ControlTypeName}:{p.Name}"[:60])
                p = p.GetParentControl()
        except Exception:
            pass
        secret = bool(dc._SECRET_WINDOW.search(state["title"]))
        try:
            secret = secret or bool(ctrl.IsPassword)
        except Exception:
            pass
        sig = signature.uia(ctrl, secret=secret)
        zone = zones.classify(
            rx,
            ry,
            control_type=sig.get("ct", ""),
            popup=state["popup"],
            ancestors=tuple(ancestors),
        )
        target = {
            "zone": zone,
            "uia": sig,
            "label": signature.label(sig),
            "app": self.app_of(top),
            "before": state,
        }
        if crop is not None:
            target["vis"] = signature.visual(crop)
        if secret:
            target["secret"] = True
        return target

    def at(self, x: int, y: int) -> dict[str, Any] | None:
        """The target under screen point (x, y), or None for EDITH's own windows."""
        import uiautomation as auto
        from PIL import ImageGrab

        from edith.server import screen_sight

        u32 = ctypes.windll.user32
        top = self._top(u32.WindowFromPoint(w.POINT(x, y)))
        if not top or self.ignore(top):
            return None
        box = screen_sight.window_rect(top) or (x - 1, y - 1, x + 1, y + 1)
        rx = (x - box[0]) / max(1, box[2] - box[0])
        ry = (y - box[1]) / max(1, box[3] - box[1])
        half = signature.CROP // 2
        crop = ImageGrab.grab(
            bbox=(x - half, y - half, x + half, y + half), all_screens=True
        )
        with auto.UIAutomationInitializerInThread():
            ctrl = auto.ControlFromPoint(x, y)
            return self._describe(top, ctrl, rx, ry, crop) if ctrl else None

    def focused(self) -> dict[str, Any] | None:
        """The control keystrokes go to (cached briefly: typing is many events)."""
        import uiautomation as auto

        u32 = ctypes.windll.user32
        top = self._top(u32.GetForegroundWindow())
        if not top or self.ignore(top):
            return None
        now = time.monotonic()
        if (
            self._focus_cache
            and self._focus_cache[1] == top
            and now - self._focus_cache[0] < 1.0
        ):
            return self._focus_cache[2]
        with auto.UIAutomationInitializerInThread():
            ctrl = auto.GetFocusedControl()
            if ctrl is None:
                return None
            target = self._describe(top, ctrl, 0.5, 0.5, None)
        self._focus_cache = (now, top, target)
        return target


class Worker:
    """Feeds hook events through Targets into a gestures.Builder."""

    def __init__(
        self, builder, targets: Targets, on_step: Callable[[dict], None]
    ) -> None:
        self.q: queue.Queue = queue.Queue()
        self.builder = builder
        self.targets = targets
        self.on_step = on_step
        self.paused = threading.Event()
        self._down_at: tuple[int, int] | None = None
        self._thread = threading.Thread(
            target=self._run, daemon=True, name="edith-learn-worker"
        )
        self._stop = threading.Event()

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.q.put(None)
        self._thread.join(3)

    def push(self, ev: tuple) -> None:
        if not self.paused.is_set():
            self.q.put(ev)

    def _run(self) -> None:
        while not self._stop.is_set():
            ev = self.q.get()
            if ev is None:
                break
            try:
                self._handle(ev)
            except Exception:
                log.warning("Learning: could not read one event", exc_info=True)

    def _handle(self, ev: tuple) -> None:
        if ev[0] == "undo":
            self.on_step({"g": "undo", "removed": self.builder.undo()})
            return
        if ev[0] == "say":  # narration, queued in order with the hand input
            if step := self.builder.say(ev[1], ev[2]):
                self.on_step(step)
            return
        if ev[0] == "mouse":
            _, kind, btn, x, y, delta, t = ev
            target = self.targets.at(x, y)
            if target is None:
                if kind == "down":
                    self._down_at = None
                return
            if kind == "down":
                self._down_at = (x, y)
                self.builder.mouse_down(btn, t, target)
            elif kind == "up":
                moved = (
                    self._down_at is not None
                    and math.dist(self._down_at, (x, y)) > DRAG_PX
                )
                self._down_at = None
                step = self.builder.mouse_up(btn, t, target, moved)
                if step:
                    self.on_step(step)
            else:
                self.builder.wheel(
                    int(round(delta / 120)) or (1 if delta > 0 else -1), t, target
                )
        else:
            _, vk, scan, mods, caps, t = ev
            target = self.targets.focused()
            if target is None:
                return
            chord = key_name(vk, set(mods))
            if chord:
                self.builder.keys(chord, t, target)
                self.on_step(self.builder.out[-1])
            elif vk == 0x08:
                self.builder.char("\b", t, target, secret=target.get("secret", False))
            else:
                ch = char_of(vk, scan, mods, caps)
                if ch and ch.isprintable():
                    self.builder.char(ch, t, target, secret=target.get("secret", False))
