"""The learning HUD: a click-through frame that hugs the app you are teaching, plus
a small control dock.

The frame follows the app in front (never EDITH's own windows, the desktop or the
taskbar): it is sized to the window's exact visible edges (DWM extended frame
bounds, without the invisible resize border; the same edges the recorder measures
zones against) and re-fitted every 50 ms, so moving, maximising, snapping or
resizing the app is followed live, and a minimised app hides it.

Runs as its own process with only tkinter loaded (no EDITH imports), so it stays
light. The frame is a transparent topmost window (#010101 is the see-through
colour) with WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE: every click
goes straight through to the app underneath. The dock is a separate window you
*can* click (Pause / Play, Save, Cancel); it sits just above the app (inside its
top edge only when there's no room, as with a maximised window), brightens under
the pointer and never takes the keyboard focus from your app.

Talks to EDITH over stdin/stdout, one JSON object per line.
    in:  {"badge": "[Ribbon: Create > Extrude] • 2x", "steps": 7}  {"voice": true}
         {"state": "rec"|"paused"}  {"note": "..."}  {"quit": true}
    out: {"hwnds": [overlay, dock]}  {"cmd": "pause"|"play"|"save"|"cancel"}
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import queue
import sys
import threading
import tkinter as tk
from ctypes import wintypes as w

KEY = "#010101"  # see-through colour
INK, CYAN, AMBER, MUTED, GLASS = "#eaf4ff", "#5ee7ff", "#ffb547", "#93a8bd", "#0a121b"
GWL_EXSTYLE = -20
WS_EX = {
    "layered": 0x80000,
    "transparent": 0x20,
    "noactivate": 0x08000000,
    "toolwindow": 0x80,
    "topmost": 0x8,
}


def dpi_aware() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(
            2
        )  # real pixels: 1920x1080 is 1920x1080
    except Exception:
        pass


def load_font() -> str:
    """Chakra Petch from the app's own fonts, for this process only; else Segoe UI."""
    root = os.path.abspath(
        os.path.join(
            os.path.dirname(__file__), "..", "..", "..", "frontend", "public", "fonts"
        )
    )
    ok = False
    for f in ("ChakraPetch-Medium.ttf", "ChakraPetch-SemiBold.ttf"):
        p = os.path.join(root, f)
        if os.path.isfile(p):
            ok = (
                ctypes.windll.gdi32.AddFontResourceExW(p, 0x10, 0) > 0 or ok
            )  # FR_PRIVATE
    return "Chakra Petch" if ok else "Segoe UI"


def monitor() -> tuple[int, int, int, int]:
    """The monitor of the window you are working in (left, top, right, bottom)."""

    class MI(ctypes.Structure):
        _fields_ = [
            ("cb", w.DWORD),
            ("mon", w.RECT),
            ("work", w.RECT),
            ("flags", w.DWORD),
        ]

    u = ctypes.windll.user32
    u.MonitorFromWindow.restype = w.HMONITOR
    u.MonitorFromWindow.argtypes = [w.HWND, w.DWORD]
    u.GetMonitorInfoW.argtypes = [w.HMONITOR, ctypes.POINTER(MI)]
    mi = MI(cb=ctypes.sizeof(MI))
    if u.GetMonitorInfoW(
        u.MonitorFromWindow(u.GetForegroundWindow(), 2), ctypes.byref(mi)
    ):
        r = mi.mon
        return r.left, r.top, r.right, r.bottom
    return 0, 0, u.GetSystemMetrics(0), u.GetSystemMetrics(1)


_SHELL = {
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "NotifyIconOverflowWindow",
}
MARGIN = 6  # the frame sits just outside the app's edges, never over its pixels
DOCK_W, DOCK_H, DOCK_GAP = 644, 46, 8


def frame_of(hwnd: int) -> tuple[int, int, int, int] | None:
    """The window's exact visible edges (left, top, right, bottom) in real pixels."""
    r = w.RECT()
    try:  # DWMWA_EXTENDED_FRAME_BOUNDS: without the invisible resize border
        if (
            ctypes.windll.dwmapi.DwmGetWindowAttribute(
                w.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)
            )
            == 0
        ):
            return r.left, r.top, r.right, r.bottom
    except Exception:
        pass
    if ctypes.windll.user32.GetWindowRect(w.HWND(hwnd), ctypes.byref(r)):
        return r.left, r.top, r.right, r.bottom
    return None


def _pid(hwnd: int) -> int:
    pid = w.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(w.HWND(hwnd), ctypes.byref(pid))
    return pid.value


def teachable(hwnd: int, ignore_hwnds: set[int], ignore_pids: set[int]) -> bool:
    """A real app window the user can be teaching (not EDITH, the shell, or hidden)."""
    u = ctypes.windll.user32
    if (
        not hwnd
        or hwnd in ignore_hwnds
        or not u.IsWindowVisible(hwnd)
        or u.IsIconic(hwnd)
    ):
        return False
    if u.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX["toolwindow"]:
        return False
    title, cls = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(64)
    u.GetWindowTextW(hwnd, title, 64)
    u.GetClassNameW(hwnd, cls, 64)
    if not title.value or title.value == "EDITH" or cls.value in _SHELL:
        return False
    cloaked = w.DWORD()
    try:  # DWMWA_CLOAKED: suspended Store apps are "visible" but not on screen
        ctypes.windll.dwmapi.DwmGetWindowAttribute(
            w.HWND(hwnd), 14, ctypes.byref(cloaked), 4
        )
    except Exception:
        pass
    return not cloaked.value and _pid(hwnd) not in ignore_pids


def app_in_front(ignore_hwnds: set[int], ignore_pids: set[int]) -> int:
    """The window being taught: the one in front, or, while EDITH's own window has the
    focus (the Learn button was just clicked), the first real app behind it."""
    u = ctypes.windll.user32
    fg = u.GetAncestor(u.GetForegroundWindow(), 2)  # GA_ROOT
    if teachable(fg, ignore_hwnds, ignore_pids):
        return fg
    found: list[int] = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def each(hwnd, _lp):  # top to bottom, in z-order
        if teachable(hwnd, ignore_hwnds, ignore_pids):
            found.append(hwnd)
            return False
        return True

    u.EnumWindows(each, 0)
    return found[0] if found else 0


def place(
    frame: tuple[int, int, int, int], mon: tuple[int, int, int, int]
) -> tuple[tuple[int, int, int, int], tuple[int, int]]:
    """Where the frame window and the dock go for an app at *frame* on monitor *mon*.
    Returns ((x, y, width, height) of the frame window, (x, y) of the dock)."""
    l, t, r, b = frame
    ml, mt, mr, mb = mon
    fl, ft, fr, fb = (
        max(ml, l - MARGIN),
        max(mt, t - MARGIN),
        min(mr, r + MARGIN),
        min(mb, b + MARGIN),
    )
    dx = min(max(ml + 4, (l + r - DOCK_W) // 2), mr - DOCK_W - 4)
    above = t - DOCK_H - DOCK_GAP - MARGIN
    dy = (
        above if above >= mt + 2 else max(mt, t) + DOCK_GAP
    )  # no room above: just inside the top
    return (fl, ft, max(1, fr - fl), max(1, fb - ft)), (dx, dy)


def monitor_of(hwnd: int) -> tuple[int, int, int, int]:
    class MI(ctypes.Structure):
        _fields_ = [
            ("cb", w.DWORD),
            ("mon", w.RECT),
            ("work", w.RECT),
            ("flags", w.DWORD),
        ]

    u = ctypes.windll.user32
    u.MonitorFromWindow.restype = w.HMONITOR
    u.MonitorFromWindow.argtypes = [w.HWND, w.DWORD]
    u.GetMonitorInfoW.argtypes = [w.HMONITOR, ctypes.POINTER(MI)]
    mi = MI(cb=ctypes.sizeof(MI))
    if u.GetMonitorInfoW(u.MonitorFromWindow(hwnd, 2), ctypes.byref(mi)):
        r = mi.work  # the work area: the dock never lands under the taskbar
        return r.left, r.top, r.right, r.bottom
    return 0, 0, u.GetSystemMetrics(0), u.GetSystemMetrics(1)


def top_hwnd(win: tk.Misc) -> int:
    return ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()


def add_style(hwnd: int, *names: str) -> None:
    u = ctypes.windll.user32
    u.GetWindowLongW.restype = ctypes.c_long
    style = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
    for n in names:
        style |= WS_EX[n]
    u.SetWindowLongW(hwnd, GWL_EXSTYLE, style)


def emit(**msg) -> None:
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


class HUD:
    def __init__(self, task: str, ignore_pids: set[int] | None = None) -> None:
        dpi_aware()
        self.font = load_font()
        self.task = task
        self.state = "rec"
        self.steps = 0
        self.recent: list[str] = []
        self.inbox: queue.Queue = queue.Queue()
        self.ignore_pids = {os.getpid(), *(ignore_pids or ())}
        self.target, self.frame, self.shown = 0, None, True
        self.voice_until = 0
        l, t, r, b = monitor()
        self.W, self.H = r - l, b - t

        # -- overlay: see-through, click-through, never focused
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.geometry(f"{self.W}x{self.H}+{l}+{t}")
        self.root.configure(bg=KEY)
        self.root.attributes("-transparentcolor", KEY, "-topmost", True)
        self.cv = tk.Canvas(
            self.root, width=self.W, height=self.H, bg=KEY, highlightthickness=0
        )
        self.cv.pack()

        # -- dock: the only part you can click
        self.dock = tk.Toplevel(self.root)
        self.dock.overrideredirect(True)
        dw, dh = DOCK_W, DOCK_H
        self.dock.geometry(f"{dw}x{dh}+{l + (self.W - dw) // 2}+{t + 14}")
        self.dock.configure(bg=GLASS)
        self.dock.attributes("-topmost", True, "-alpha", 0.72)
        self.dc = tk.Canvas(
            self.dock,
            width=dw,
            height=dh,
            bg=GLASS,
            highlightthickness=1,
            highlightbackground="#2a3846",
        )
        self.dc.pack()
        self.dock.bind("<Enter>", lambda _e: self.dock.attributes("-alpha", 1.0))
        self.dock.bind("<Leave>", lambda _e: self.dock.attributes("-alpha", 0.72))
        self._buttons()

        self.root.update_idletasks()
        self.ov_hwnd, self.dock_hwnd = top_hwnd(self.root), top_hwnd(self.dock)
        add_style(self.ov_hwnd, "layered", "transparent", "noactivate", "toolwindow")
        add_style(self.dock_hwnd, "noactivate", "toolwindow")
        emit(hwnds=[self.ov_hwnd, self.dock_hwnd])
        self.ours = {self.ov_hwnd, self.dock_hwnd}
        threading.Thread(target=self._stdin, daemon=True).start()
        self.badge_until = 0
        self.badge = ""
        self.note = ""
        self._track()
        self.draw()
        self.root.after(50, self._poll)

    # -- following the app -----------------------------------------------------------
    def _track(self) -> bool:
        """Fit the frame to the app in front; True if anything moved."""
        hwnd = app_in_front(self.ours, self.ignore_pids)
        frame = frame_of(hwnd) if hwnd else None
        if frame is None or frame[2] - frame[0] < 40 or frame[3] - frame[1] < 40:
            if (
                self.shown
            ):  # minimised, closed or nothing to teach: fade out, keep the dock
                self.root.attributes("-alpha", 0.0)
                self.shown = False
                self.note = self.note or "Bring the app you want to teach to the front."
                return True
            return False
        if hwnd == self.target and frame == self.frame and self.shown:
            return False
        self.target, self.frame = hwnd, frame
        (x, y, fw, fh), (dx, dy) = place(frame, monitor_of(hwnd))
        self.W, self.H = fw, fh
        self.root.geometry(f"{fw}x{fh}+{x}+{y}")
        self.cv.config(width=fw, height=fh)
        self.dock.geometry(f"{DOCK_W}x{DOCK_H}+{dx}+{dy}")
        # where the app's own edges fall inside the frame window
        self.edges = (frame[0] - x, frame[1] - y, frame[2] - x, frame[3] - y)
        if not self.shown:
            self.root.attributes("-alpha", 1.0)
            self.shown = True
            if self.note.startswith("Bring the app"):
                self.note = ""
        return True

    # -- dock buttons (drawn shapes, one stroke weight) ------------------------------
    def _buttons(self) -> None:
        c, f = self.dc, (self.font, 10, "bold")
        c.create_oval(14, 18, 24, 28, fill=CYAN, outline="", tags="dot")
        c.create_text(
            32, 23, anchor="w", text="LEARNING", fill=INK, font=f, tags="label"
        )
        c.create_text(
            116, 23, anchor="w", text="", fill=MUTED, font=(self.font, 10), tags="meta"
        )
        specs = [("undo", 310), ("pause", 394), ("save", 478), ("cancel", 562)]
        for name, x in specs:
            c.create_rectangle(
                x - 8,
                8,
                x + 72,
                38,
                outline="#2a3846",
                fill="",
                tags=(name, f"{name}-box"),
            )
            c.create_text(
                x + 24,
                23,
                anchor="w",
                text="",
                fill=INK,
                font=f,
                tags=(name, f"{name}-text"),
            )
            c.tag_bind(name, "<Button-1>", lambda _e, n=name: self._press(n))
            c.tag_bind(
                name,
                "<Enter>",
                lambda _e, n=name: c.itemconfig(f"{n}-box", outline=INK),
            )
            c.tag_bind(
                name,
                "<Leave>",
                lambda _e, n=name: c.itemconfig(f"{n}-box", outline="#2a3846"),
            )
        self._icons()

    def _icons(self) -> None:
        c = self.dc
        c.delete("icon")
        x = 310  # undo: a hooked arrow
        c.create_line(
            x + 14, 28, x + 14, 20, x + 4, 20, fill=INK, width=2, tags=("icon", "undo")
        )
        c.create_line(x + 4, 20, x + 8, 16, fill=INK, width=2, tags=("icon", "undo"))
        c.create_line(x + 4, 20, x + 8, 24, fill=INK, width=2, tags=("icon", "undo"))
        c.itemconfig("undo-text", text="Undo")
        x = 394
        if self.state == "rec":  # pause: two bars
            c.create_rectangle(
                x + 2, 16, x + 6, 30, fill=INK, outline="", tags=("icon", "pause")
            )
            c.create_rectangle(
                x + 10, 16, x + 14, 30, fill=INK, outline="", tags=("icon", "pause")
            )
            c.itemconfig("pause-text", text="Pause")
        else:  # play: triangle
            c.create_polygon(
                x + 3,
                15,
                x + 3,
                31,
                x + 15,
                23,
                fill=CYAN,
                outline="",
                tags=("icon", "pause"),
            )
            c.itemconfig("pause-text", text="Play")
        x = 478  # save: a tick
        c.create_line(
            x + 2, 23, x + 7, 28, x + 15, 17, fill=CYAN, width=2, tags=("icon", "save")
        )
        c.itemconfig("save-text", text="Save")
        x = 562  # cancel: a cross
        c.create_line(x + 3, 17, x + 13, 29, fill=INK, width=2, tags=("icon", "cancel"))
        c.create_line(x + 13, 17, x + 3, 29, fill=INK, width=2, tags=("icon", "cancel"))
        c.itemconfig("cancel-text", text="Cancel")
        for n in ("undo", "pause", "save", "cancel"):
            c.tag_bind(n, "<Button-1>", lambda _e, n=n: self._press(n))

    def _press(self, name: str) -> None:
        if name == "pause":
            emit(cmd="pause" if self.state == "rec" else "play")
        else:
            emit(cmd=name)

    # -- overlay drawing -------------------------------------------------------------
    def draw(self) -> None:
        c = self.cv
        c.delete("all")
        col = CYAN if self.state == "rec" else AMBER
        l, t, r, b = getattr(
            self, "edges", (MARGIN, MARGIN, self.W - MARGIN, self.H - MARGIN)
        )
        # the app's exact edges, traced just outside them: "this window is being learned".
        # A maximised app's edges are the screen's: then the trace stays just inside.
        ol, ot, orr, ob = (
            max(1, l - 2),
            max(1, t - 2),
            min(self.W - 2, r + 1),
            min(self.H - 2, b + 1),
        )
        c.create_rectangle(ol, ot, orr, ob, outline=col, width=2)
        L = min(26, (r - l) // 4, (b - t) // 4)
        cl, ct, cr, cb = (
            max(2, l - 5),
            max(2, t - 5),
            min(self.W - 3, r + 4),
            min(self.H - 3, b + 4),
        )
        for x, y, dx, dy in (
            (cl, ct, 1, 1),
            (cr, ct, -1, 1),
            (cl, cb, 1, -1),
            (cr, cb, -1, -1),
        ):
            c.create_line(x, y, x + dx * L, y, fill=INK, width=2)
            c.create_line(x, y, x, y + dy * L, fill=INK, width=2)
        # the step just captured: a transient tag along the top edge, over click-through glass
        if self.badge:
            voice = self.root.tk.call("clock", "milliseconds") < self.voice_until
            text = ("\u25cf " if voice else "") + self.badge
            bw = min(r - l - 24, 16 + 8 * len(text))
            x0 = l + (r - l - bw) // 2
            c.create_rectangle(
                x0, t + 10, x0 + bw, t + 40, fill=GLASS, outline=AMBER if voice else col
            )
            c.create_text(
                x0 + bw // 2,
                t + 25,
                text=text,
                fill=INK,
                font=(self.font, 11, "bold"),
                width=bw - 12,
            )
        if self.note:
            c.create_rectangle(
                l + 12, b - 46, r - 12, b - 14, fill=GLASS, outline="#2a3846"
            )
            c.create_text(
                (l + r) // 2,
                b - 30,
                text=self.note,
                fill=AMBER,
                font=(self.font, 11, "bold"),
            )
        task = self.task if len(self.task) <= 22 else self.task[:21] + "\u2026"
        steps = f"{self.steps} step{'s' if self.steps != 1 else ''}"
        self.dc.itemconfig("dot", fill=col)
        self.dc.itemconfig(
            "label", text="LEARNING" if self.state == "rec" else "PAUSED"
        )
        self.dc.itemconfig("meta", text=f"{steps} \u00b7 {task}")

    # -- messages ----------------------------------------------------------------------
    def _stdin(self) -> None:
        for line in sys.stdin:
            try:
                self.inbox.put(json.loads(line))
            except ValueError:
                continue
        self.inbox.put({"quit": True})  # EDITH went away: close

    def _poll(self) -> None:
        changed = False
        while not self.inbox.empty():
            msg = self.inbox.get()
            if msg.get("quit"):
                self.root.destroy()
                return
            if "badge" in msg:
                self.badge = msg["badge"]
                self.recent.append(msg["badge"])
                self.recent = self.recent[-4:]
                self.badge_until = self.root.tk.call("clock", "milliseconds") + 2500
            if msg.get("voice"):
                self.voice_until = self.root.tk.call("clock", "milliseconds") + 2500
            if "steps" in msg:
                self.steps = msg["steps"]
            if "state" in msg and msg["state"] != self.state:
                self.state = msg["state"]
                self._icons()
            if "note" in msg:
                self.note = msg["note"]
            changed = True
        if self.badge and self.root.tk.call("clock", "milliseconds") > self.badge_until:
            self.badge, changed = "", True
        if self._track():
            changed = True
        if changed:
            self.draw()
        self.root.after(50, self._poll)

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", default="a new skill")
    ap.add_argument(
        "--ignore-pid",
        type=int,
        action="append",
        default=[],
        help="EDITH's processes: their windows are never the app being taught",
    )
    a = ap.parse_args()
    HUD(a.task[:80], set(a.ignore_pid)).run()


if __name__ == "__main__":
    main()
