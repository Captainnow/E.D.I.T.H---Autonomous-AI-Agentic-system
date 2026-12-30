"""EDITH desktop control: real mouse clicks and key presses in any Windows app.

EDITH finds *where* to click with Windows UI Automation (the accessibility
tree screen readers use: every button's name and on-screen rectangle), then
moves the real mouse there and clicks, like a person would. That also works on
the browser's own prompts (e.g. Edge's "Open DevTools?") and native apps.

Safety (OWASP LLM06): clicking anything that sounds destructive or outbound
(delete, send, buy, install, ...) and risky key combos (Alt+F4, Shift+Delete,
...) are only *prepared* ({"confirm": ...}) and run after the user's "yes".
Password fields (flagged by Windows itself) are never typed into.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import functools
import math
import os
import re
import time
from typing import Any, NamedTuple

import psutil

from edith.server import screen_sight

screen_sight.ensure_dpi_aware()  # before any screen metric: real pixels for everything

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "desktop_elements",
            "description": "List the buttons, links, menus, fields and section headings visible in a desktop app window "
            "(any app, incl. the browser's own prompts), numbered in page order. Use before desktop_click. The numbers are only ids: "
            "'the first result/video' is the first one under the matching heading, not #1.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app": {
                        "type": "string",
                        "description": "App name, e.g. Edge, File Explorer, Settings, Notepad; empty = the active window",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_click",
            "description": "Really click (with the mouse) an item in a desktop app window: its number "
            "from desktop_elements (id, preferred: exact) or its visible name.",
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "name": {"type": "string"},
                    "app": {"type": "string"},
                    "double": {"type": "boolean"},
                    "right": {"type": "boolean"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_point",
            "description": "Last resort, by sight: when what you need isn't in desktop_elements (an icon "
            "without a name, a picture, something only visible) or clicks there do nothing, describe "
            "it and EDITH looks at the window and clicks it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "description": "What it looks like and where, e.g. 'the heart icon under the video'",
                    },
                    "app": {"type": "string"},
                    "double": {"type": "boolean"},
                    "right": {"type": "boolean"},
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_type",
            "description": "Type text with the real keyboard into a field (its number from desktop_elements "
            "as id, or its name) or the focused field of a desktop app.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "id": {"type": "integer"},
                    "field": {"type": "string"},
                    "app": {"type": "string"},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_keys",
            "description": "Press a real key or shortcut in a desktop app, e.g. 'f12', 'ctrl+s', 'ctrl+shift+i', 'enter', 'alt+tab'.",
            "parameters": {
                "type": "object",
                "properties": {"keys": {"type": "string"}, "app": {"type": "string"}},
                "required": ["keys"],
            },
        },
    },
]
NAMES = {t["function"]["name"] for t in TOOLS}

_RISKY = re.compile(
    r"\b(delete|remove|erase|format|uninstall|install|send|post|publish|submit|buy|pay|purchase|order|"
    r"transfer|empty recycle|reset|sign out|log ?out|shut ?down|restart|turn off|allow|grant|accept|agree)\b"
    r"|^close( tab| window)?$",  # the browser's own Close shuts every tab
    re.I,
)
_TEXT_BOXES = {"Edit", "Document", "ComboBox"}
# A window showing a file of secrets (an .env, keys, passwords): never typed or keyed
# into, so a stray command can't edit (or Ctrl+S-save) it. Notepad reopens old tabs.
_SECRET_WINDOW = re.compile(
    r"\.env\b|\.pem\b|\.key\b|\bid_(rsa|ed25519)\b|\b(cloud-keys|credentials?|secrets?|passwords?|"
    r"api[ _-]?keys?|wallet|keepass|bitwarden|1password)\b",
    re.I,
)


def _secret_window(app: str) -> str | None:
    """The title of the target window if it shows a secrets file, else None."""
    try:
        win = _window(app)
    except Exception:
        return None
    name = getattr(win, "Name", "") or ""
    return name if win is not None and _SECRET_WINDOW.search(name) else None


_RISKY_KEYS = {
    "alt+f4",
    "ctrl+w",
    "ctrl+shift+w",
    "shift+delete",
    "delete",
    "ctrl+shift+delete",
    "ctrl+alt+delete",
    "win+l",
}

_VK = {
    "ctrl": 0x11,
    "control": 0x11,
    "shift": 0x10,
    "alt": 0x12,
    "win": 0x5B,
    "enter": 0x0D,
    "return": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "tab": 0x09,
    "space": 0x20,
    "backspace": 0x08,
    "delete": 0x2E,
    "del": 0x2E,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "pageup": 0x21,
    "pagedown": 0x22,
    "home": 0x24,
    "end": 0x23,
    "insert": 0x2D,
    "printscreen": 0x2C,
}
_VK.update({f"f{i}": 0x6F + i for i in range(1, 13)})

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32


# -- real input --------------------------------------------------------------------


def focus(hwnd: int) -> bool:
    """Bring a window to the foreground reliably.

    Windows only lets the app that owns the foreground take focus. Attaching
    our thread's input to the foreground thread for a moment makes us part of
    that owner, so SetForegroundWindow is honoured (no Alt-key trick needed).
    """
    if _user32.IsIconic(hwnd):
        _user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    fg = _user32.GetForegroundWindow()
    if fg == hwnd:
        return True
    me = _kernel32.GetCurrentThreadId()
    fg_thread = _user32.GetWindowThreadProcessId(fg, None)
    target_thread = _user32.GetWindowThreadProcessId(hwnd, None)
    for t in {fg_thread, target_thread} - {me}:
        _user32.AttachThreadInput(me, t, True)
    try:
        _user32.BringWindowToTop(hwnd)
        _user32.SetForegroundWindow(hwnd)
        _user32.SetFocus(hwnd)
    finally:
        for t in {fg_thread, target_thread} - {me}:
            _user32.AttachThreadInput(me, t, False)
    time.sleep(0.15)
    if _user32.GetForegroundWindow() != hwnd:  # last resort: the Alt-tap unlock
        _user32.keybd_event(0x12, 0, 0, 0)
        _user32.keybd_event(0x12, 0, 2, 0)
        _user32.SetForegroundWindow(hwnd)
        time.sleep(0.15)
    return _user32.GetForegroundWindow() == hwnd


def press(combo: str) -> None:
    """Press e.g. 'f12', 'ctrl+shift+i' with real key events."""
    keys = [k.strip().lower() for k in combo.split("+") if k.strip()]
    vks = []
    for k in keys:
        if k in _VK:
            vks.append(_VK[k])
        elif len(k) == 1 and k.isalnum():
            vks.append(ord(k.upper()))
        else:
            raise ValueError(f"Unknown key: {k}")
    for vk in vks:
        _user32.keybd_event(vk, 0, 0, 0)
    for vk in reversed(vks):
        _user32.keybd_event(vk, 0, 2, 0)


GLIDE = (
    False  # Pilot mode: the pointer flies to its target so the user sees where it acts
)


# Pilot's floating cursor (drawn by pilot_cursor): where it is and what it shows.
CURSOR: dict[str, Any] = {
    "x": 0.0,
    "y": 0.0,
    "state": "idle",
    "verb": "",
    "label": "",
    "step": 0,
    "typed": "",
    "target": None,
    "target_t": 0.0,
    "click_t": 0.0,
    "hidden": False,
    "linger": 0.0,
}


def aim(el: Any) -> None:
    """Pilot: lock the cursor's brackets onto a control before acting on it."""
    if GLIDE and el.w and el.h:
        CURSOR.update(
            target=(el.x - el.w / 2, el.y - el.h / 2, el.x + el.w / 2, el.y + el.h / 2),
            target_t=time.time(),
        )


def _glide(x: int, y: int) -> None:
    """Fly the pointer and Pilot's cursor to (x, y) on a short arc: 250-450 ms."""
    from edith.cursor_render import flight

    pt = (ctypes.c_long * 2)()
    _user32.GetCursorPos(pt)
    p0 = (pt[0], pt[1])
    ms = 250 + min(200, math.dist(p0, (x, y)) / 5)
    CURSOR["state"] = "flying"
    steps = 30
    for i in range(1, steps + 1):
        px, py = flight(p0, (x, y), i / steps)
        CURSOR.update(x=px, y=py)
        _user32.SetCursorPos(int(px), int(py))
        time.sleep(ms / 1000 / steps)


def click_at(x: int, y: int, *, double: bool = False, right: bool = False) -> None:
    """Move the real mouse to screen point (x, y) and click."""
    down, up = (0x0008, 0x0010) if right else (0x0002, 0x0004)
    if GLIDE:
        _glide(int(x), int(y))
        CURSOR.update(x=x, y=y, state="click", click_t=time.time())
    _user32.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    for _ in range(2 if double else 1):
        _user32.mouse_event(down, 0, 0, 0, 0)
        _user32.mouse_event(up, 0, 0, 0, 0)
        time.sleep(0.05)


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", w.WORD),
        ("wScan", w.WORD),
        ("dwFlags", w.DWORD),
        ("time", w.DWORD),
        ("dwExtraInfo", ctypes.POINTER(w.ULONG)),
    ]


class _U(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("pad", ctypes.c_byte * 32)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", w.DWORD), ("u", _U)]


# Modern apps (Windows 11 Notepad, Terminal, WinUI text boxes) handle typed text on
# their own schedule: flooding them with keys drops some and repeats others
# ("aaaaaaawareness"). So keys go in at a pace they keep up with, each press and
# release as one event, and long text is pasted instead.
TYPE_GAP_S = 0.012
ENTER_GAP_S = 0.06
PASTE_OVER = 40  # characters: longer text is pasted, then the user's clipboard put back


def _key_char(ch: str) -> None:
    """One Unicode character: press and release sent together, so nothing comes between."""
    pair = (_INPUT * 2)(
        _INPUT(
            type=1, u=_U(ki=_KEYBDINPUT(0, ord(ch), 0x0004, 0, None))
        ),  # KEYEVENTF_UNICODE
        _INPUT(
            type=1, u=_U(ki=_KEYBDINPUT(0, ord(ch), 0x0004 | 0x0002, 0, None))
        ),  # + KEYUP
    )
    _user32.SendInput(2, pair, ctypes.sizeof(_INPUT))


def _stopped(since: float) -> bool:
    from edith.server import kill_switch

    return kill_switch.fired_since(since)


def type_text(text: str) -> None:
    """Type any Unicode text into the focused window: pasted when long, keyed when short.

    Stop all (or Interrupt) halts it mid-text."""
    since = time.time()
    if len(text) > PASTE_OVER and not GLIDE and _paste(text):
        return
    for i, ch in enumerate(text):
        if i % 8 == 0 and _stopped(since):
            return
        if GLIDE:  # Pilot's chip shows the text as it goes in
            CURSOR.update(state="typing", typed=CURSOR["typed"] + ch)
        if ch == "\r":
            continue
        if ch == "\n":
            press("enter")
            time.sleep(ENTER_GAP_S)
            continue
        _key_char(ch)
        time.sleep(TYPE_GAP_S)


# -- clipboard (only for pasting EDITH's own long text; the user's text is put back) --
CF_UNICODETEXT = 13
_TEXT_FORMATS = {1, 7, 13, 16}  # CF_TEXT, CF_OEMTEXT, CF_UNICODETEXT, CF_LOCALE


@functools.cache
def _clip_api() -> None:
    """64-bit handles: without these types ctypes would cut them to 32 bits."""
    u, k = _user32, _kernel32
    u.OpenClipboard.argtypes = [w.HWND]
    u.EnumClipboardFormats.argtypes, u.EnumClipboardFormats.restype = [w.UINT], w.UINT
    u.GetClipboardData.argtypes, u.GetClipboardData.restype = [w.UINT], w.HANDLE
    u.SetClipboardData.argtypes, u.SetClipboardData.restype = (
        [w.UINT, w.HANDLE],
        w.HANDLE,
    )
    k.GlobalAlloc.argtypes, k.GlobalAlloc.restype = [w.UINT, ctypes.c_size_t], w.HGLOBAL
    k.GlobalLock.argtypes, k.GlobalLock.restype = [w.HGLOBAL], ctypes.c_void_p
    k.GlobalUnlock.argtypes = [w.HGLOBAL]
    k.GlobalFree.argtypes = [w.HGLOBAL]


def _clip_open() -> bool:
    _clip_api()
    for _ in range(10):  # another app may hold it for a moment
        if _user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def _clip_read() -> tuple[bool, str | None]:
    """(safe to borrow, the user's text). Not safe if it holds pictures, files or more."""
    fmt, other = 0, False
    while fmt := _user32.EnumClipboardFormats(fmt):
        if fmt not in _TEXT_FORMATS:
            other = True
    if other:
        return False, None
    h = _user32.GetClipboardData(CF_UNICODETEXT)
    if not h:
        return True, None
    p = _kernel32.GlobalLock(h)
    try:
        return True, ctypes.wstring_at(p) if p else None
    finally:
        _kernel32.GlobalUnlock(h)


def _clip_write(text: str) -> bool:
    data = ctypes.create_unicode_buffer(text)
    size = ctypes.sizeof(data)
    h = _kernel32.GlobalAlloc(0x0002, size)  # GMEM_MOVEABLE
    if not h:
        return False
    p = _kernel32.GlobalLock(h)
    ctypes.memmove(p, data, size)
    _kernel32.GlobalUnlock(h)
    _user32.EmptyClipboard()
    if not _user32.SetClipboardData(CF_UNICODETEXT, h):
        _kernel32.GlobalFree(h)
        return False
    return True


def _paste(text: str) -> bool:
    """Paste EDITH's text with Ctrl+V and put the user's clipboard text back.

    False (type it instead) if the clipboard is busy or holds something that can't be
    put back exactly, like a picture or copied files."""
    if not _clip_open():
        return False
    try:
        safe, saved = _clip_read()
        if not safe or not _clip_write(
            text.replace("\r\n", "\n").replace("\n", "\r\n")
        ):
            return False
    finally:
        _user32.CloseClipboard()
    press("ctrl+v")
    time.sleep(
        0.25
    )  # the app reads the clipboard after the keys: wait before restoring
    if _clip_open():
        try:
            if saved is None:
                _user32.EmptyClipboard()
            else:
                _clip_write(saved)
        finally:
            _user32.CloseClipboard()
    return True


# -- UI Automation -----------------------------------------------------------------


# The window the user is working in (focus_session pins it): every desktop tool acts
# on this exact window, not just any window of the same app, until it is unpinned.
PIN: dict[str, int] = {"hwnd": 0}
LAST: dict[str, float] = {
    "hwnd": 0,
    "at": 0.0,
}  # the window the last desktop tool acted on
SWITCH_GUARD_S = 90  # within a task: typing never follows the user to another window


def window_info(hwnd: int) -> tuple[str, str]:
    """(title, program name) of a window, or ("", "") if it is gone."""
    if not hwnd or not _user32.IsWindow(hwnd):
        return "", ""
    n = _user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    _user32.GetWindowTextW(hwnd, buf, n + 1)
    pid = w.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        exe = psutil.Process(pid.value).name().lower().removesuffix(".exe")
    except psutil.Error:
        exe = ""
    return buf.value, exe


def close_window(hwnd: int) -> bool:
    """Ask a window to close (WM_CLOSE), as its X button does: the app itself asks
    about unsaved work. Never one of EDITH's own windows."""
    if not hwnd or not _user32.IsWindow(hwnd) or _ours(hwnd):
        return False
    return bool(_user32.PostMessageW(w.HWND(hwnd), 0x0010, 0, 0))


def close_windows(exes: set[str]) -> int:
    """Close the user's top-level windows of these programs (e.g. every Edge window),
    leaving EDITH's own HUD (an Edge app window titled "EDITH") and its own browser."""
    found: list[int] = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def each(hwnd: int, _lp: int) -> bool:
        if _user32.IsWindowVisible(hwnd) and _user32.GetWindowTextLengthW(hwnd):
            pid = w.DWORD()
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            try:
                exe = psutil.Process(pid.value).name().lower().removesuffix(".exe")
            except psutil.Error:
                return True
            if exe in exes and not _ours(hwnd) and not _automated(pid.value):
                found.append(hwnd)
        return True

    _user32.EnumWindows(each, 0)
    return sum(close_window(h) for h in found)


def _pinned(want: str) -> int | None:
    """The pinned window, if there is one and *want* (an app name, or nothing) means it."""
    hwnd = PIN["hwnd"]
    if not hwnd or not _user32.IsWindow(hwnd):
        return None
    if not want or want in {"active", "current", "this"}:
        # top-window lock: the focus pin is used only while it is the window in front
        return hwnd if hwnd == _front() else None
    title, exe = window_info(hwnd)
    alias = _APPS.get(want, want)
    return hwnd if (alias and alias in exe) or want in title.lower() else None


def _window(app: str) -> Any:
    """Top-level window for *app* (process or title match), or the active one;
    the pinned window first, when the user is working in it."""
    import uiautomation as auto

    want = (app or "").lower().strip().removesuffix(".exe")
    hwnd = _pinned(want)
    if hwnd is None:
        if not want or want in {"active", "current", "this"}:
            hwnd = _front()
        else:
            hwnd = _find_hwnd(want, _APPS.get(want, want))
    if not hwnd:
        return None
    LAST["hwnd"], LAST["at"] = hwnd, time.monotonic()
    return auto.ControlFromHandle(hwnd)


def _ours(hwnd: int) -> bool:
    """EDITH's own window: the HUD (titled "EDITH"), or the orb, pill and cursor
    (this process)."""
    pid = w.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    buf = ctypes.create_unicode_buffer(64)
    _user32.GetWindowTextW(hwnd, buf, 64)
    return buf.value == "EDITH" or pid.value == _kernel32.GetCurrentProcessId()


def _front() -> int:
    """The window in front, skipping EDITH's own: the user just typed into the HUD,
    but means the page behind it."""
    fg = _user32.GetForegroundWindow()
    if not _ours(fg):
        return fg
    found: list[int] = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def each(hwnd: int, _lp: int) -> bool:  # top to bottom, in z-order
        if (
            _user32.IsWindowVisible(hwnd)
            and not _user32.IsIconic(hwnd)
            and _user32.GetWindowTextLengthW(hwnd)
            and not _user32.GetWindowLongW(hwnd, -20) & 0x80  # WS_EX_TOOLWINDOW
            and not _ours(hwnd)
        ):
            found.append(hwnd)
            return False
        return True

    _user32.EnumWindows(each, 0)
    return found[0] if found else fg


def _front_title() -> str:
    """Title of the front non-EDITH window (empty string when unavailable)."""
    hwnd = _front()
    if not hwnd:
        return ""
    length = _user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    _user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def _whatsapp_guard(args: dict[str, Any]) -> str | None:
    """Enter in a WhatsApp message box sends it: only the WhatsApp flow may do that,
    after the user confirmed the exact text and said send."""
    import uiautomation as auto

    combo = str(args.get("keys", "")).strip().lower().replace(" ", "")
    if combo not in ("enter", "return", "ctrl+enter", "shift+enter"):
        return None
    if "whatsapp" not in window_info(_front())[0].lower():
        return None
    focused = auto.GetFocusedControl()
    if focused is None or not re.match(r"type a message", focused.Name or "", re.I):
        return None  # e.g. Enter in WhatsApp's search box opens a chat: fine
    return (
        "Refused: Enter would send this WhatsApp message. Use whatsapp_message: it types the "
        "text, has the user confirm it word for word, and sends only when they say send."
    )


def _switched_away() -> str | None:
    """Why typing must not go to the window in front: the user switched to another
    window (a chat, an editor) while EDITH was working in one. Without this a task's
    next keystrokes landed in whatever the user had just clicked."""
    last = int(LAST.get("hwnd") or 0)
    if not last or time.monotonic() - LAST.get("at", 0.0) > SWITCH_GUARD_S:
        return None
    front = _front()
    if not front or front == last:
        return None
    if not _user32.IsWindow(last) or not _user32.IsWindowVisible(last):
        return None  # that window closed: the one in front is the natural next
    now, was = (
        window_info(front)[0] or "another window",
        window_info(last)[0] or "the app",
    )
    return (
        f"Stopped: the window in front is now \u201c{now}\u201d, not \u201c{was}\u201d that I was "
        "working in, so I didn't type there. Tell the user; to go on, bring that window back, "
        "or read this one (desktop_elements) if the user wants it used."
    )


def app_window(app: str) -> int | None:
    """The app's own window if it is already open (never a browser tab that only
    mentions it), so "open Calculator" can reuse it instead of starting another."""
    want = app.lower().strip().removesuffix(".exe")
    return _find_hwnd(want, _APPS.get(want, want), min_rank=2) if want else None


_BROWSERS = {"msedge", "chrome", "firefox", "brave", "opera", "vivaldi"}


def switch_to_tab(site: str) -> bool:
    """Bring forward a browser tab already showing *site* ("github.com" -> a tab named
    "... GitHub"); False if none. ponytail: matches the tab title, not its URL."""
    name = site.lower().removeprefix("www.").split(".")[0]
    if len(name) < 3:
        return False
    import uiautomation as auto

    # Called from worker threads (pc_control, focus_session): UI Automation needs COM
    # set up on *this* thread, or it fails with "CoInitialize has not been called".
    with auto.UIAutomationInitializerInThread():
        for hwnd in _windows(_BROWSERS):
            win = auto.ControlFromHandle(hwnd)
            for e in _snapshot(win, fresh=True):
                if e.type == "TabItem" and name in e.name.lower():
                    focus(hwnd)
                    click_at(e.x, e.y)
                    return True
    return False


_APPS = {
    "edge": "msedge",
    "microsoft edge": "msedge",
    "chrome": "chrome",
    "file explorer": "explorer",
    "explorer": "explorer",
    "settings": "systemsettings",
    "vs code": "code",
    "vscode": "code",
    "calculator": "calculatorapp",
    "notepad": "notepad",
    "terminal": "windowsterminal",
}


# Enumerating windows through UI Automation took ~4 s per call here; the plain
# Win32 window list is milliseconds. Matches remembered per app name.
_HWNDS: dict[str, int] = {}


@functools.lru_cache(maxsize=64)
def _automated(pid: int) -> bool:
    """A browser EDITH drives itself (Playwright starts it with a debugging pipe)."""
    try:
        return "--remote-debugging-pipe" in " ".join(psutil.Process(pid).cmdline())
    except psutil.Error:
        return False


def _windows(exes: set[str]) -> list[int]:
    """The user's visible, not minimised windows of these programs (not EDITH's own)."""
    out: list[int] = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def each(hwnd: int, _lp: int) -> bool:
        if (
            _user32.IsWindowVisible(hwnd)
            and not _user32.IsIconic(hwnd)
            and _user32.GetWindowTextLengthW(hwnd)
        ):
            pid = w.DWORD()
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            try:
                exe = psutil.Process(pid.value).name().lower().removesuffix(".exe")
            except psutil.Error:
                return True
            if exe in exes and not _automated(pid.value):
                out.append(hwnd)
        return True

    _user32.EnumWindows(each, 0)
    return out


def _find_hwnd(want: str, alias: str, min_rank: int = 1) -> int | None:
    cached = _HWNDS.get(want) if min_rank == 1 else None
    if cached and _user32.IsWindow(cached) and _user32.IsWindowVisible(cached):
        return cached
    fg = _user32.GetForegroundWindow()
    exes: dict[int, str] = {}
    best: list[tuple[int, int]] = []  # (rank, hwnd)

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def each(hwnd: int, _lp: int) -> bool:
        n = _user32.GetWindowTextLengthW(hwnd)
        if not n or not _user32.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        _user32.GetWindowTextW(hwnd, buf, n + 1)
        pid = w.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in exes:
            try:
                exes[pid.value] = (
                    psutil.Process(pid.value).name().lower().removesuffix(".exe")
                )
            except psutil.Error:
                exes[pid.value] = ""
        exe = exes[pid.value]
        if buf.value == "EDITH" or _automated(pid.value):
            return True  # EDITH's own HUD window or its own browser, never "the user's Edge"
        # UWP apps (Calculator, Settings) live in an ApplicationFrameHost window
        # titled with the app's name, so the title match covers them.
        # The app itself beats a window that only mentions it in its title (a browser
        # tab "calculator - Search" is not Calculator), and its main window beats its
        # helpers (Calculator's process also owns a "PopupHost" window). The one in
        # front breaks ties. 4: the process and the title, 3: the exact title,
        # 2: the process only, 1: only the title mentions it.
        title = buf.value.lower()
        exe_hit = exe == alias or bool(alias and alias in exe)
        rank = (
            4
            if exe_hit and want in title
            else 3
            if title == want
            else 2
            if exe_hit
            else 1
            if want in title
            else 0
        )
        if rank >= min_rank and (
            not best or rank > best[0][0] or (rank == best[0][0] and hwnd == fg)
        ):
            best[:] = [(rank, hwnd)]
        return True

    _user32.EnumWindows(each, 0)
    if best:
        if min_rank == 1:
            _HWNDS[want] = best[0][1]
        return best[0][1]
    return None


_CLICKABLE = {
    "ButtonControl",
    "HyperlinkControl",
    "MenuItemControl",
    "TabItemControl",
    "ListItemControl",
    "CheckBoxControl",
    "RadioButtonControl",
    "TreeItemControl",
    "SplitButtonControl",
    "EditControl",
    "ComboBoxControl",
    "DocumentControl",
}


class _El(NamedTuple):
    name: str
    type: str
    x: int  # screen point to click (centre of the control)
    y: int
    password: bool
    w: int = 0  # size, for the numbered tag drawn in its corner
    h: int = 0


# A window is read in ONE cached UI Automation call (only the controls a screen
# reader can reach, only what's on screen) instead of one COM call per node:
# 3.3 s -> 0.1 s on a Facebook page. Reused for 15 s.
# ponytail: positions can go stale if the window moves within those 15 s; a name
# that isn't found, or a numbered item that moved, triggers a fresh read.
_CACHE: dict[int, tuple[float, list[_El]]] = {}
_TTL_S = 15
# Name, ControlType, BoundingRectangle, IsOffscreen, IsPassword, LocalizedControlType
_PROPS = (30005, 30003, 30001, 30022, 30019, 30004)


def _snapshot(win: Any, fresh: bool = False, unnamed: bool = False) -> list[_El]:
    """The window's items, page first. *unnamed* also keeps clickable controls with no
    name (icon buttons) for the marks drawn on a screenshot; that read isn't cached."""
    from uiautomation import uiautomation as U

    hwnd, now = win.NativeWindowHandle, time.monotonic()
    hit = _CACHE.get(hwnd)
    if hit and not fresh and not unnamed and now - hit[0] < _TTL_S:
        return hit[1]
    iu = U._AutomationClient.instance().IUIAutomation
    req = iu.CreateCacheRequest()
    for prop in _PROPS:
        req.AddProperty(prop)
    req.TreeScope = 7  # the element and everything under it
    # Raw view: the control view hides Edge's own address bar and Back/Forward.
    req.TreeFilter = iu.CreateAndCondition(
        iu.RawViewCondition, iu.CreatePropertyCondition(30022, False)
    )
    # Edge calls a long page's far-down links "not offscreen": keep what's in the window.
    box = win.BoundingRectangle
    # A browser's page itself isn't a target: clicking its middle hits whatever is
    # there, and as item #1 a small model took it for "the first result".
    browser = win.ClassName == "Chrome_WidgetWin_1"
    els: list[_El] = []
    web: list[_El] = []  # a browser's web page: its links come before tabs and toolbars
    try:  # a window closing mid-read raises a COM error: keep what was read
        stack = [(win.Element.BuildUpdatedCache(req), False)]
        while stack and len(els) + len(web) < 400:
            e, in_page = stack.pop()
            kind = U.ControlTypeNames.get(e.CachedControlType, "")
            r = e.CachedBoundingRectangle
            on_screen = (
                r.right > r.left
                and r.bottom > r.top
                and box.left <= (r.left + r.right) // 2 <= box.right
                and box.top <= (r.top + r.bottom) // 2 <= box.bottom
            )
            in_page = in_page or (kind == "DocumentControl" and on_screen)
            name, local = e.CachedName or "", e.CachedLocalizedControlType or ""
            if (
                not name
                and kind == "GroupControl"
                and re.search(r"video|audio", local, re.I)
            ):
                # A video has no name; clicking it plays or pauses (Facebook, YouTube).
                name = local[:1].upper() + local[1:]
            # Headings mark the page's sections ("Results", "Comments"), so "the first
            # result" means the first link after the Results heading, not above it.
            heading = kind == "TextControl" and local == "heading"
            into = web if in_page else els
            if (
                (name or (unnamed and kind in _CLICKABLE))
                and on_screen
                and (kind in _CLICKABLE or heading or name != e.CachedName)
                and not (browser and kind == "DocumentControl")
            ):
                el = _El(
                    name,
                    "Heading" if heading else kind.removesuffix("Control"),
                    (r.left + r.right) // 2,
                    (r.top + r.bottom) // 2,
                    kind == "EditControl" and bool(e.CachedIsPassword),
                    r.right - r.left,
                    r.bottom - r.top,
                )
                if not name or not (into and into[-1].name == name):
                    into.append(el)
                elif (
                    not heading
                ):  # a list item or heading, then its own link: keep the link
                    into[-1] = el
            kids = e.GetCachedChildren()
            if kids:  # reversed onto the stack, so children come out in page order
                stack += [
                    (kids.GetElement(i), in_page)
                    for i in range(kids.Length - 1, -1, -1)
                ]
    except Exception:  # noqa: BLE001, S110 - partial is better than nothing
        pass
    els = web + els
    if not unnamed:
        _CACHE[hwnd] = (now, els)
    return els


def _texts(win: Any, limit: int = 15) -> list[str]:
    """Short text the window shows (Calculator's "Display is 42", a dialog's message):
    the controls list only has things to click, so results would be invisible."""
    import uiautomation as auto

    if (
        win.ClassName == "Chrome_WidgetWin_1"
    ):  # a browser page: the browser tools read it
        return []
    out: list[str] = []
    # ponytail: an uncached walk, capped at 400 controls; cache it if big windows lag
    for n, (c, _depth) in enumerate(auto.WalkControl(win, maxDepth=15)):
        if n > 400 or len(out) >= limit:
            break
        name = (c.Name or "").strip()
        if (
            c.ControlTypeName == "TextControl"
            and len(name) <= 120
            and any(ch.isalnum() for ch in name)  # not an icon glyph
            and name not in out
        ):
            out.append(name)
    return out


def _elements(win: Any, limit: int = 120) -> list[_El]:
    return _snapshot(win, fresh=True)[:limit]


# What desktop_elements last showed the model per window: "#12" means this list.
_SHOWN: dict[int, list[_El]] = {}


def _numbered(win: Any, n: Any) -> tuple[_El | None, str]:
    """Item #n as last shown, re-read now: refused (stale) if it moved or went away."""
    shown = _SHOWN.get(win.NativeWindowHandle) or []
    if not isinstance(n, int) or not 1 <= n <= len(shown):
        return (
            None,
            f"There is no item #{n}. Call desktop_elements to see the numbered list.",
        )
    was = shown[n - 1]
    now = next(
        (
            e
            for e in _snapshot(win, fresh=True)
            if (e.name, e.type) == (was.name, was.type)
            and abs(e.x - was.x) <= 12
            and abs(e.y - was.y) <= 12
        ),
        None,
    )
    if now is None:
        return None, (
            f"#{n} “{was.name}” is no longer there: the page changed. "
            "Call desktop_elements again and use the new numbers."
        )
    return now, ""


_POINT = (
    "Small numbered red tags mark the clickable things in this screenshot of a window. "
    'Which tag number is on: "{t}"? Reply with only the number, or NONE if it isn\'t there.'
)


def _locate(win: Any, target: str) -> tuple[Any, list[Any]]:
    """Where *target* is in *win*, by sight (screen_sight): on-screen text by OCR first
    (exact pixels, even in apps that hide their controls), then numbered tags, then the
    vision model's own box, each vision answer checked before it counts. Only this
    window's picture is used, never logged. Returns (hit or None, close alternatives)."""
    r = win.BoundingRectangle
    box = screen_sight.clamp(
        (r.left, r.top, r.right, r.bottom), screen_sight.virtual_screen()
    )
    marks = [
        e for e in _snapshot(win, fresh=True, unnamed=True) if e.type != "Heading"
    ][:150]
    focus(
        win.NativeWindowHandle
    )  # the picture is of the screen: another app may cover it
    CURSOR["hidden"] = True  # Pilot's cursor must not be in the picture
    time.sleep(0.3)
    try:
        img, origin = screen_sight.grab(box)
    finally:
        CURSOR["hidden"] = False
    hit, others = screen_sight.locate(
        img, origin, target, marks, where=f" of the window “{win.Name}”"
    )
    if (
        hit is None
        and not others
        and os.environ.get("EDITH_LIVE_SCREEN_STREAM", "1") != "0"
    ):
        # Single static frame missed: spin up a brief change-gated stream in case
        # the window is still animating, loading, or moved.
        hit, others = screen_sight.locate_tracked(
            win.NativeWindowHandle,
            target,
            marks,
            where=f" of the window “{win.Name}”",
            max_duration_s=1.0,
            skip_single_frame_locate=True,
        )
    return hit, others


def _point(win: Any, app: str, args: dict[str, Any]) -> Any:
    """Find a described target by sight and click it, like Open Skydive's point command."""
    target = str(args.get("target", "")).strip()[:200]
    if not target:
        return "Say what to click."
    if any(e.password for e in _snapshot(win, fresh=True)):
        return "A password field is on screen, so I won't send a picture of it. Click it yourself."
    hit, others = _locate(win, target)
    if hit is None:
        return (
            f"I looked carefully but couldn't see “{target}” in {win.Name}. Don't guess: tell the "
            "user it isn't visible, or ask them where it is."
        )
    if others:
        seen = "; ".join(f"“{h.text}”" for h in [hit, *others][:4])
        return (
            f"I can see more than one match for “{target}” in {win.Name}: {seen}. Ask the user which "
            "one (e.g. 'the first' or 'the second'), then call desktop_point with that."
        )
    payload = {
        "name": target,
        "app": app,
        "at": [hit.x, hit.y],
        "double": bool(args.get("double")),
        "right": bool(args.get("right")),
    }
    from edith.live.risk_gate import is_risky as _risk_gate_hit

    if _RISKY.search(target) or _risk_gate_hit(target):
        return {
            "confirm": f"I'm about to click “{target}” in {win.Name}. That may delete, send, buy, "
            "install or change something. Say yes to click it, or cancel.",
            "action": "click",
            "args": payload,
        }
    return execute("click", payload)


def _dialogs(win: Any) -> set[str]:
    """Names of the windows open over *win* (a file picker, a prompt)."""
    try:
        return {
            c.Name for c in win.GetChildren() if c.ControlTypeName == "WindowControl"
        }
    except Exception:  # noqa: BLE001 - the window is closing
        return set()


def shown_name(app: str, n: Any) -> str:
    """The name of item #n as last listed for *app* (for logs and tests)."""
    import uiautomation as auto

    with auto.UIAutomationInitializerInThread():
        win = _window(app)
        shown = _SHOWN.get(win.NativeWindowHandle, []) if win else []
    return shown[n - 1].name if isinstance(n, int) and 1 <= n <= len(shown) else ""


def _find(win: Any, name: str) -> _El | None:
    want = name.lower().strip()
    for fresh in (False, True):
        exact = partial = None
        for el in _snapshot(win, fresh=fresh):
            label = el.name.lower().strip()
            if label == want:
                exact = el
                break
            if want in label and (partial is None or len(label) < len(partial.name)):
                partial = el  # the tightest match: a link, not the list holding it
        # A partial match only from a fresh read: a saved list from before the last
        # click still says "Unmute" when the user now wants "Mute".
        if exact or (partial and fresh):
            return exact or partial
    return None


# -- tools -------------------------------------------------------------------------


def run(name: str, args: dict[str, Any], said: str) -> Any:
    import uiautomation as auto

    with auto.UIAutomationInitializerInThread():
        app = str(args.get("app", "") or "")
        # Top-window lock: only the window in front, unless the user named another app.
        from edith.server import window_lock

        use, refusal = window_lock.check(app, said)
        if use is None:
            return refusal
        if use:
            if window_lock.bring_forward(use) is None:
                return f"I can't see a window for {use}. Is it open? (open_anything can open it.)"
            LAST["hwnd"] = 0  # the user named this app: switching to it is intended
        app = ""  # from here on: the window in front
        args = {**args, "app": ""}
        if name in ("desktop_type", "desktop_keys") and (secret := _secret_window(app)):
            return (
                f"Refused: “{secret}” shows a file with keys or passwords, so I won't type or "
                "press keys in it. Tell the user, and suggest a new, empty window for this."
            )
        if name in ("desktop_type", "desktop_keys") and (moved := _switched_away()):
            return moved
        if name in ("desktop_type", "desktop_keys"):
            win = _window("")
            front = win.Name if win is not None else ""
            from edith.server.typing_gate import unasked

            if why := unasked(name, args, said, front):
                return why
        if name == "desktop_keys" and (held := _whatsapp_guard(args)):
            return held
        if name == "desktop_keys":
            combo = str(args.get("keys", "")).strip().lower().replace(" ", "")
            if combo in _RISKY_KEYS:
                return {
                    "confirm": f"I'm about to press {combo} in {app or 'the active window'}. That can close or delete "
                    "things. Say yes to press it, or cancel.",
                    "action": "keys",
                    "args": {"keys": combo, "app": app},
                }
            return execute("keys", {"keys": combo, "app": app})

        win = _window(app)
        if win is None:
            return f"I can't see a window for {app}. Is it open?"

        if name == "desktop_elements":
            shown = _SHOWN[win.NativeWindowHandle] = _elements(win)
            items = [f"#{i} {e.type} {e.name[:60]}" for i, e in enumerate(shown, 1)]
            page = {"window": win.Name, "elements": items}
            if texts := _texts(win):
                page["text"] = texts
            return {"page": page}  # untrusted, like a web page

        if name == "desktop_click":
            if args.get("id") is not None:
                ctrl, why = _numbered(win, args["id"])
                if ctrl is None:
                    return why
                target = ctrl.name
            else:
                target = str(args.get("name", "")).strip()[:100]
                ctrl = _find(win, target) if target else None
            if ctrl is None:
                return (
                    f"I couldn't find “{target}” in {win.Name}. Try desktop_elements to see "
                    "what's there, or desktop_point to find it by sight."
                )
            payload = {
                "name": ctrl.name,
                "app": app,
                "double": bool(args.get("double")),
                "right": bool(args.get("right")),
            }
            from edith.live.risk_gate import is_risky as _risk_gate_hit

            # A text box named "Post body" only takes typing; buttons and links act.
            if ctrl.type not in _TEXT_BOXES and (
                _RISKY.search(ctrl.name or target)
                or _risk_gate_hit(ctrl.name or target)
            ):
                return {
                    "confirm": f"I'm about to click “{ctrl.name}” in {win.Name}. That may delete, send, buy, install "
                    "or change something. Say yes to click it, or cancel.",
                    "action": "click",
                    "args": payload,
                }
            aim(ctrl)
            return execute("click", {**payload, "at": [ctrl.x, ctrl.y]})  # this one

        if name == "desktop_point":
            return _point(win, app, args)

        if name == "desktop_type":
            text, field = (
                str(args.get("text", ""))[:2000],
                str(args.get("field", "") or "").strip(),
            )
            if re.search(r"pass(word|code)|\bpin\b|otp|cvv|card number", field, re.I):
                return "I don't type passwords, PINs, codes or card numbers. Please type that yourself."
            if args.get("id") is not None:
                ctrl, why = _numbered(win, args["id"])
                if ctrl is None:
                    return why
                field = ctrl.name
            elif field:
                ctrl = _find(win, field)
            if field:
                if ctrl is None:
                    return f"I couldn't find a field called {field} in {win.Name}."
                if ctrl.password:
                    return "That's a password field, so I won't type into it. Please type it yourself."
                focus(win.NativeWindowHandle)
                aim(ctrl)
                click_at(ctrl.x, ctrl.y)
            elif not focus(win.NativeWindowHandle):
                return f"Windows wouldn't let me focus {win.Name}."
            focused = auto.GetFocusedControl()
            if focused is not None and getattr(focused, "IsPassword", False):
                return "The focused field is a password field, so I won't type into it."
            if GLIDE and not field and focused is not None:  # Pilot: fly to the field
                r = focused.BoundingRectangle
                if r.right > r.left:
                    el = _El(
                        "",
                        "",
                        (r.left + r.right) // 2,
                        (r.top + r.bottom) // 2,
                        False,
                        r.right - r.left,
                        r.bottom - r.top,
                    )
                    aim(el)
                    _glide(el.x, el.y)
            type_text(text)
            return f"Typed into {field or win.Name}."

    return f"Unknown desktop tool {name}"


def execute(action: str, args: dict[str, Any]) -> str:
    import uiautomation as auto

    with auto.UIAutomationInitializerInThread():
        win = _window(args.get("app", ""))
        if action == "keys":
            if win is not None and not focus(win.NativeWindowHandle):
                return f"Windows wouldn't let me focus {win.Name}."
            press(args["keys"])
            return f"Pressed {args['keys']}" + (
                f" in {win.Name}." if win is not None else "."
            )
        if action == "click":
            if win is None:
                return "That window is gone."
            if args.get("at"):  # just checked: the very item asked for, not a namesake
                ctrl = _El(args["name"], "", *args["at"], False)
            else:  # after a "yes": find it again, it may have moved
                ctrl = _find(win, args["name"])
            if ctrl is None:
                return f"“{args['name']}” is no longer there."
            # Pilot mode (GLIDE) reads the screen again itself: no checking here,
            # which took ~0.8 s a click.
            before = [] if GLIDE else [e.name for e in _snapshot(win)]
            dialogs = _dialogs(win)
            focus(win.NativeWindowHandle)
            click_at(
                ctrl.x,
                ctrl.y,
                double=args.get("double", False),
                right=args.get("right", False),
            )
            # Say whether it worked, so the brain doesn't report "done" on a click
            # that did nothing. Look a few times: GitHub swaps pages after ~1-2 s.
            # ponytail: a page slower than 2.5 s reads as unchanged.
            changed = False
            for _ in range(0 if GLIDE else 5):
                time.sleep(0.5)
                changed = [e.name for e in _snapshot(win, fresh=True)] != before
                if changed:
                    break
            new = _dialogs(win) - dialogs
            if new:  # e.g. Facebook's "Reel" opens Windows' file picker over the page
                return (
                    f"Clicked “{ctrl.name}”; a window “{sorted(new)[0]}” opened over the page. If "
                    "the user didn't ask for that, close it with desktop_keys esc."
                )
            if GLIDE:
                return f"Clicked “{ctrl.name}” in {win.Name}."
            return f"Clicked “{ctrl.name}” in {win.Name}" + (
                "; the page changed. If that was all the user asked, stop and say so."
                if changed
                else ", but nothing on the page changed."
            )
    return f"Unknown desktop action {action}"


if __name__ == "__main__":  # read-only self-check: what's in the active window?
    import uiautomation as auto

    with auto.UIAutomationInitializerInThread():
        win = _window("")
        print("active window:", win.Name if win else None)
        print([e.name for e in _elements(win, 15)] if win else [])
        print(
            "press parse:",
            [k for k in ("f12", "ctrl+shift+i", "alt+f4")],
            "risky alt+f4:",
            "alt+f4" in _RISKY_KEYS,
        )
