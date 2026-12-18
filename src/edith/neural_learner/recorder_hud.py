"""The learning HUD: a full-screen, click-through overlay plus a small control dock.

Runs as its own process with only tkinter loaded (no EDITH imports), so it stays
light. The overlay is a transparent topmost window (#010101 is the see-through
colour) with WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE: every click
goes straight through to the app underneath. The dock at the top centre is a
separate window you *can* click (Pause / Play, Save, Cancel); it brightens when
the pointer is over it and never takes the keyboard focus from your app.

Talks to EDITH over stdin/stdout, one JSON object per line.
    in:  {"badge": "[Ribbon: Create > Extrude] • 2x", "steps": 7}  {"state": "rec"|"paused"}
         {"note": "..."}  {"quit": true}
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
WS_EX = {"layered": 0x80000, "transparent": 0x20, "noactivate": 0x08000000, "toolwindow": 0x80, "topmost": 0x8}


def dpi_aware() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # real pixels: 1920x1080 is 1920x1080
    except Exception:
        pass


def load_font() -> str:
    """Chakra Petch from the app's own fonts, for this process only; else Segoe UI."""
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "frontend", "public", "fonts"))
    ok = False
    for f in ("ChakraPetch-Medium.ttf", "ChakraPetch-SemiBold.ttf"):
        p = os.path.join(root, f)
        if os.path.isfile(p):
            ok = ctypes.windll.gdi32.AddFontResourceExW(p, 0x10, 0) > 0 or ok  # FR_PRIVATE
    return "Chakra Petch" if ok else "Segoe UI"


def monitor() -> tuple[int, int, int, int]:
    """The monitor of the window you are working in (left, top, right, bottom)."""

    class MI(ctypes.Structure):
        _fields_ = [("cb", w.DWORD), ("mon", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]

    u = ctypes.windll.user32
    u.MonitorFromWindow.restype = w.HMONITOR
    u.MonitorFromWindow.argtypes = [w.HWND, w.DWORD]
    u.GetMonitorInfoW.argtypes = [w.HMONITOR, ctypes.POINTER(MI)]
    mi = MI(cb=ctypes.sizeof(MI))
    if u.GetMonitorInfoW(u.MonitorFromWindow(u.GetForegroundWindow(), 2), ctypes.byref(mi)):
        r = mi.mon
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
    def __init__(self, task: str) -> None:
        dpi_aware()
        self.font = load_font()
        self.task = task
        self.state = "rec"
        self.steps = 0
        self.recent: list[str] = []
        self.inbox: queue.Queue = queue.Queue()
        l, t, r, b = monitor()
        self.W, self.H = r - l, b - t

        # -- overlay: see-through, click-through, never focused
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.geometry(f"{self.W}x{self.H}+{l}+{t}")
        self.root.configure(bg=KEY)
        self.root.attributes("-transparentcolor", KEY, "-topmost", True)
        self.cv = tk.Canvas(self.root, width=self.W, height=self.H, bg=KEY, highlightthickness=0)
        self.cv.pack()

        # -- dock: the only part you can click
        self.dock = tk.Toplevel(self.root)
        self.dock.overrideredirect(True)
        dw, dh = 420, 46
        self.dock.geometry(f"{dw}x{dh}+{l + (self.W - dw) // 2}+{t + 14}")
        self.dock.configure(bg=GLASS)
        self.dock.attributes("-topmost", True, "-alpha", 0.72)
        self.dc = tk.Canvas(self.dock, width=dw, height=dh, bg=GLASS, highlightthickness=1, highlightbackground="#2a3846")
        self.dc.pack()
        self.dock.bind("<Enter>", lambda _e: self.dock.attributes("-alpha", 1.0))
        self.dock.bind("<Leave>", lambda _e: self.dock.attributes("-alpha", 0.72))
        self._buttons()

        self.root.update_idletasks()
        self.ov_hwnd, self.dock_hwnd = top_hwnd(self.root), top_hwnd(self.dock)
        add_style(self.ov_hwnd, "layered", "transparent", "noactivate", "toolwindow")
        add_style(self.dock_hwnd, "noactivate", "toolwindow")
        emit(hwnds=[self.ov_hwnd, self.dock_hwnd])
        threading.Thread(target=self._stdin, daemon=True).start()
        self.badge_until = 0
        self.badge = ""
        self.note = ""
        self.draw()
        self.root.after(50, self._poll)

    # -- dock buttons (drawn shapes, one stroke weight) ------------------------------
    def _buttons(self) -> None:
        c, f = self.dc, (self.font, 10, "bold")
        c.create_oval(14, 18, 24, 28, fill=CYAN, outline="", tags="dot")
        c.create_text(32, 23, anchor="w", text="LEARNING", fill=INK, font=f, tags="label")
        specs = [("pause", 170), ("save", 262), ("cancel", 344)]
        for name, x in specs:
            c.create_rectangle(x - 8, 8, x + 74, 38, outline="#2a3846", fill="", tags=(name, f"{name}-box"))
            c.create_text(x + 24, 23, anchor="w", text="", fill=INK, font=f, tags=(name, f"{name}-text"))
            c.tag_bind(name, "<Button-1>", lambda _e, n=name: self._press(n))
            c.tag_bind(name, "<Enter>", lambda _e, n=name: c.itemconfig(f"{n}-box", outline=INK))
            c.tag_bind(name, "<Leave>", lambda _e, n=name: c.itemconfig(f"{n}-box", outline="#2a3846"))
        self._icons()

    def _icons(self) -> None:
        c = self.dc
        c.delete("icon")
        x = 170
        if self.state == "rec":  # pause: two bars
            c.create_rectangle(x + 2, 16, x + 6, 30, fill=INK, outline="", tags=("icon", "pause"))
            c.create_rectangle(x + 10, 16, x + 14, 30, fill=INK, outline="", tags=("icon", "pause"))
            c.itemconfig("pause-text", text="Pause")
        else:  # play: triangle
            c.create_polygon(x + 3, 15, x + 3, 31, x + 15, 23, fill=CYAN, outline="", tags=("icon", "pause"))
            c.itemconfig("pause-text", text="Play")
        x = 262  # save: a tick
        c.create_line(x + 2, 23, x + 7, 28, x + 15, 17, fill=CYAN, width=2, tags=("icon", "save"))
        c.itemconfig("save-text", text="Save")
        x = 344  # cancel: a cross
        c.create_line(x + 3, 17, x + 13, 29, fill=INK, width=2, tags=("icon", "cancel"))
        c.create_line(x + 13, 17, x + 3, 29, fill=INK, width=2, tags=("icon", "cancel"))
        c.itemconfig("cancel-text", text="Cancel")
        for n in ("pause", "save", "cancel"):
            c.tag_bind(n, "<Button-1>", lambda _e, n=n: self._press(n))

    def _press(self, name: str) -> None:
        if name == "pause":
            emit(cmd="pause" if self.state == "rec" else "play")
        else:
            emit(cmd=name)

    # -- overlay drawing -------------------------------------------------------------
    def draw(self) -> None:
        c, W, H = self.cv, self.W, self.H
        c.delete("all")
        col = CYAN if self.state == "rec" else AMBER
        c.create_rectangle(1, 1, W - 2, H - 2, outline=col, width=2)  # "this screen is being learned"
        L = 26
        for x, y, dx, dy in ((8, 8, 1, 1), (W - 9, 8, -1, 1), (8, H - 9, 1, -1), (W - 9, H - 9, -1, -1)):
            c.create_line(x, y, x + dx * L, y, fill=INK, width=2)
            c.create_line(x, y, x, y + dy * L, fill=INK, width=2)
        state = "RECORDING" if self.state == "rec" else "PAUSED"
        title = f"{state}  ·  {self.task}"
        # a glass plate under the text: it sits over whatever app is behind it
        c.create_rectangle(16, 18, 40 + 9 * len(title), 78, fill=GLASS, outline="#2a3846")
        c.create_text(28, 28, anchor="nw", text=title, fill=INK, font=(self.font, 12, "bold"))
        c.create_text(28, 52, anchor="nw", text=f"{self.steps} step{'s' if self.steps != 1 else ''}", fill=col, font=("Cascadia Mono", 11))
        y = 76
        if self.badge:
            bw = 14 + 8 * len(self.badge)
            x0 = (W - bw) // 2
            c.create_rectangle(x0, y, x0 + bw, y + 32, fill=GLASS, outline=col)
            c.create_text(W // 2, y + 16, text=self.badge, fill=INK, font=(self.font, 11, "bold"))
            y += 42
        for line in self.recent[-3:][::-1][1:]:
            c.create_text(W // 2, y + 8, text=line, fill=MUTED, font=(self.font, 10))
            y += 22
        if self.note:
            c.create_text(W // 2, H - 40, text=self.note, fill=AMBER, font=(self.font, 12, "bold"))
        self.dc.itemconfig("dot", fill=col)
        self.dc.itemconfig("label", text="LEARNING" if self.state == "rec" else "PAUSED")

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
        if changed:
            self.draw()
        self.root.after(50, self._poll)

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", default="a new skill")
    HUD(ap.parse_args().task[:80]).run()


if __name__ == "__main__":
    main()
