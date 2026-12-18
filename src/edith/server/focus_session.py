"""Focus session: the window the user is working in, so every command acts on it.

Open a tab or app ("open YouTube"), or act in one ("click Reels"), and EDITH stays on
that exact window: "play the second one", "full screen", "scroll down", "louder" all
go to it, even if other windows of the same app are open, until the user

- opens or switches to something else ("open Spotify", "go to github.com"),
- lets go ("I'm done with this tab", "new task", "leave it"), or
- closes it (or it has sat unused for IDLE_S).

The pinned window is desktop_control.PIN: every desktop tool resolves to it first.
"""

from __future__ import annotations

import re
import time
from typing import Any

IDLE_S = 20 * 60  # a focus nobody used for this long is dropped

STATE: dict[str, Any] = {
    "app": "",
    "site": "",
    "hwnd": 0,
    "title": "",
    "since": 0.0,
    "last": 0.0,
}

# "open the first video" acts inside the window; "open Spotify" switches away.
_SWITCH = re.compile(
    r"^\W*(?:edith\W+)?(?:please\s+|can you\s+|could you\s+|now\s+)*"
    r"(?:open|launch|start|go to|switch to|bring up|take me to|load|visit)\s+(?:up\s+)?(?P<obj>.+)",
    re.I,
)
_IN_WINDOW = re.compile(
    r"^(the|a|an|this|that|it|its|first|second|third|fourth|fifth|next|previous|last|"
    r"another (video|song|result|one)|more|comments?|settings of|menu|link|\d)\b",
    re.I,
)
_RELEASE = re.compile(
    r"\b(i'?m done with (this|it|the)( (tab|window|app|page|site))?|done with (this|that|the) "
    r"(tab|window|app|page|site)|new task|leave (it|this)( (tab|window|app))?|let go( of (it|this))?|"
    r"stop (working on|using|focusing on) (this|it|the (tab|window|app|page))|exit focus|forget (this|the) "
    r"(tab|window|app|page))\b",
    re.I,
)
_SITE = re.compile(
    r"\b[\w-]+\.(com|org|net|in|io|co|dev|ai|app|me|tv|gov|edu)\b|\bwebsite\b|\bnew tab\b",
    re.I,
)
_SITES = {
    "youtube",
    "google",
    "gmail",
    "github",
    "instagram",
    "facebook",
    "whatsapp",
    "twitter",
    "linkedin",
    "reddit",
    "amazon",
    "flipkart",
    "netflix",
    "hotstar",
    "spotify",
    "chatgpt",
    "claude",
    "gemini",
    "wikipedia",
    "maps",
    "drive",
    "outlook",
    "notion",
    "discord",
    "telegram",
}
_APP_WORDS = {
    "edge",
    "chrome",
    "browser",
    "notepad",
    "calculator",
    "paint",
    "explorer",
    "file explorer",
    "files",
    "settings",
    "task manager",
    "terminal",
    "cmd",
    "command prompt",
    "powershell",
    "vs code",
    "vscode",
    "visual studio code",
    "control panel",
    "word",
    "excel",
    "powerpoint",
    "teams",
    "zoom",
    "vlc",
    "camera",
    "photos",
    "store",
    "calendar",
    "mail",
    "clock",
}
# about the PC or world, not the window: answered normally while the focus stays
_ABOUT_WINDOW = re.compile(
    r"\b(this|that|here|the (video|song|page|tab|site|screen|window|app|result|post|"
    r"comment|channel|playlist|list|button|link)s?)\b",
    re.I,
)
_QUESTION = re.compile(
    r"^\W*(what|who|whom|whose|when|where|why|how|is|are|was|were|do|does|did|can|could|will|"
    r"would|should|tell me)\b",
    re.I,
)
_ACTION = re.compile(
    r"\b(click|tap|press|play|pause|resume|stop|skip|next|previous|scroll|type|search|select|like|"
    r"subscribe|follow|mute|unmute|full ?screen|volume|louder|quieter|zoom|close|go back|forward|"
    r"refresh|reload|open|watch|show|find|read|copy|paste|download|share|save|sort|filter|"
    r"minimi[sz]e|maximi[sz]e|rewind|seek|second|first|third|last|one)\b",
    re.I,
)


def _dc():  # Windows only; tests stub this
    from edith.server import desktop_control

    return desktop_control


def active() -> bool:
    """A focus is set, still recent, and (on Windows) its window still exists."""
    if not STATE["app"] and not STATE["hwnd"]:
        return False
    if time.time() - STATE["last"] > IDLE_S:
        clear()
        return False
    if STATE["hwnd"]:
        try:
            if not _dc()._user32.IsWindow(STATE["hwnd"]):
                clear()
                return False
        except Exception:
            pass
    return True


def describe() -> str:
    """'YouTube in Edge', for the model and the HUD."""
    if not active():
        return ""
    title = (
        STATE["title"]
        .removesuffix(" - Microsoft\u200b Edge")
        .removesuffix(" - Microsoft Edge")
    )
    title = title.removesuffix(" - Google Chrome")
    where = title or STATE["site"] or STATE["app"]
    app = STATE["app"]
    return f"{where} ({app})" if app and app.lower() not in where.lower() else where


def clear() -> None:
    STATE.update(app="", site="", hwnd=0, title="", since=0.0, last=0.0)
    try:
        _dc().PIN["hwnd"] = 0
    except Exception:
        pass


def set_focus(app: str, hwnd: int = 0, site: str = "", title: str = "") -> None:
    now = time.time()
    same = hwnd and hwnd == STATE["hwnd"]
    STATE.update(
        app=app or STATE["app"] if same else app,
        site=site or (STATE["site"] if same else ""),
        hwnd=hwnd,
        title=title,
        since=STATE["since"] if same else now,
        last=now,
    )


def intent(said: str) -> str:
    """'release' (let go of the window), 'switch' (open something else) or 'stay'."""
    text = said.strip()
    if _RELEASE.search(text):
        return "release"
    m = _SWITCH.match(text)
    if not m:
        return "stay"
    obj = m.group("obj").strip(" .!?").lower()
    obj = re.sub(r"^(the|my|a|an)\s+", "", obj)
    here = (STATE["site"] + " " + STATE["app"] + " " + STATE["title"]).lower()
    first = obj.split(" ")[0] if obj else ""
    names_app = any(obj == a or obj.startswith(a + " ") for a in _APP_WORDS)
    names_site = bool(_SITE.search(obj)) or first in _SITES
    if first and len(first) > 2 and first in here and not _SITE.search(obj):
        return "stay"  # "open youtube" while on YouTube: already there
    if names_app or names_site:
        return "switch"
    if _IN_WINDOW.match(m.group("obj").strip()):
        return "stay"
    # "open Spotify", "launch Zoom": a capitalised or one-word name is an app.
    return "switch" if len(obj.split()) <= 2 and not _ACTION.search(obj) else "stay"


def about_window(said: str) -> bool:
    """Is this command for the focused window (vs. a question about something else)?"""
    return not (
        _QUESTION.match(said)
        and not _ABOUT_WINDOW.search(said)
        and not _ACTION.search(said)
    )


def engage(said: str) -> str | None:
    """Pin and bring forward the focused window for this command. Returns its
    description, or None when there is no focus or the user is switching away."""
    if not active():
        return None
    if intent(said) != "stay":
        _dc().PIN["hwnd"] = 0  # the new app/site will take over once it opens
        return None
    if not about_window(said):
        return None
    dc = _dc()
    hwnd = STATE["hwnd"]
    if not hwnd:  # opened just now: find its window
        hwnd = _resolve()
        if not hwnd:
            return None
    dc.PIN["hwnd"] = hwnd
    try:
        dc.focus(hwnd)
    except Exception:
        pass
    title, _exe = dc.window_info(hwnd)
    STATE.update(hwnd=hwnd, title=title or STATE["title"], last=time.time())
    return describe()


_NOT_TARGETS = {"claude", "edith"}  # the assistant apps themselves are never "the tab"


def site_name(host: str) -> str:
    """'en.wikipedia.org' -> 'wikipedia', 'www.bbc.co.uk' -> 'bbc': what a tab title shows."""
    parts = [p for p in host.lower().split(".") if p and p != "www"]
    if len(parts) >= 3 and parts[-2] in {"co", "com", "org", "net", "gov", "ac", "edu"}:
        return parts[-3]
    return parts[-2] if len(parts) >= 2 else (parts[0] if parts else "")


def _resolve() -> int:
    """Find the window of a focus set by name (an app or site opened a moment ago):
    only among the user's browser windows, never just whatever is in front."""
    dc = _dc()
    if STATE["site"]:
        name = site_name(STATE["site"])
        try:
            dc.switch_to_tab(name + ".com")  # brings that tab forward in its window
        except Exception:
            pass
        try:
            browsers = list(dc._windows(dc._BROWSERS))
        except Exception:
            browsers = []
        for hwnd in browsers:
            if name and name in dc.window_info(hwnd)[0].lower():
                return hwnd
        # just opened, title not loaded yet: the newest browser window
        if browsers and time.time() - STATE["since"] < 60:
            return browsers[0]
        return 0
    try:
        return dc.app_window(STATE["app"]) or 0
    except Exception:
        return 0


_FAILED = re.compile(
    r"^(Tool failed|Unknown|I can't|I couldn't|Couldn't|Not available|Refused|Skipped|Stopped|Owner lock)",
    re.I,
)


def after_tool(name: str, args: dict[str, Any], result: Any) -> None:
    """Follow what EDITH just did: opening something focuses it; acting in a window
    keeps (or moves) the focus there; closing it lets go."""
    text = result if isinstance(result, str) else ""
    if _FAILED.match(text) or "NOT done" in text or "NOT sent" in text:
        return
    try:
        if name == "open_website":
            raw = str(args.get("url_or_search") or "").strip().lower()
            looks_url = bool(raw) and "." in raw.split()[0] and " " not in raw
            host = (
                re.sub(r"^https?://", "", raw).split("/")[0].removeprefix("www.")
                if looks_url
                else "google"
            )
            set_focus(
                "browser", 0, site=host
            )  # its window is found when the next command comes
        elif name == "open_app":
            set_focus(str(args.get("name", "")).strip(), 0)
        elif name in ("close_app",):
            clear()
        elif name.startswith("desktop_"):
            dc = _dc()
            hwnd = dc.LAST["hwnd"]
            if name == "desktop_keys" and str(args.get("keys", "")).lower() in (
                "ctrl+w",
                "alt+f4",
                "ctrl+shift+w",
            ):
                clear()
                return
            if hwnd:
                title, exe = dc.window_info(hwnd)
                if not title or exe in _NOT_TARGETS:
                    return
                keep = hwnd == STATE["hwnd"]
                if STATE["hwnd"] and not keep and not args.get("app"):
                    return  # an unnamed window by accident: the focus stays where it is
                if STATE["site"] and not STATE["hwnd"] and exe in dc._BROWSERS:
                    keep = True  # the tab opened a moment ago, found
                app = STATE["app"] if keep else (str(args.get("app") or "") or exe)
                set_focus(app, hwnd, site=STATE["site"] if keep else "", title=title)
    except Exception:  # focus is a convenience; never break a tool over it
        pass


# "close it", "close this tab", "close the video": the focused tab or window itself.
_CLOSE_THIS = re.compile(
    r"^\W*(?:edith\W+)?(?:please\s+|now\s+|okay\s+|ok\s+)*(?:close|shut)\s+"
    r"(?:it|this|that|the|this one|that one)?\s*(?:tab|window|page|video|song|app|one)?"
    r"(?:\s+(?:please|now|edith))*[\s.!]*$",
    re.I,
)


def is_close_this(said: str) -> bool:
    return bool(_CLOSE_THIS.match(said.strip())) and active()


def close_focused() -> str:
    """Close the focused browser tab (Ctrl+W in that window) or app window (like its X
    button, so the app itself asks about unsaved work), then let go of it."""
    dc = _dc()
    hwnd = STATE["hwnd"] or _resolve()
    what = describe() or "it"
    if not hwnd:
        clear()
        return "I can't find that window any more."
    _title, exe = dc.window_info(hwnd)
    try:
        if exe in dc._BROWSERS:
            dc.PIN["hwnd"] = hwnd
            dc.execute("keys", {"keys": "ctrl+w", "app": ""})
            said = f"Closed the {what} tab."
        else:
            dc.close_window(hwnd)
            said = f"Closed {what}."
    finally:
        clear()
    return said


def release() -> str:
    what = describe()
    clear()
    return f"Okay, I've let go of {what}." if what else "Okay."


def note(what: str) -> str:
    """The system note that keeps the model on the focused window."""
    return (
        f"FOCUS: the user is working in {what}, and it is in front now. Their command is about "
        "this window unless they name another app or site: act on it with desktop_elements, "
        "desktop_click, desktop_type, desktop_keys or desktop_point and leave 'app' empty (it is "
        "pinned to this window). Use its own controls, search box and keyboard shortcuts "
        "(e.g. 'f' for full screen and 'k' to pause on YouTube); don't open a new app, site or "
        "tab for it."
    )
