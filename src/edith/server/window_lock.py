"""Top-window lock: EDITH acts only on the window in front.

GetForegroundWindow() decides (skipping EDITH's own HUD and orb, which take the
focus when you talk to them). A tool may name another app only when the user
named it in this request ("in Chrome, click Sign in", "switch to Notepad and...");
then EDITH brings that window forward (ShowWindow + SetForegroundWindow) and
works there. Anything else is refused, so background apps are never touched.
"""

from __future__ import annotations

import re

_GENERIC = {
    "",
    "active",
    "current",
    "this",
    "it",
    "here",
    "window",
    "this window",
    "the window",
    "the app",
    "this app",
    "front",
    "foreground",
}


def _norm(app: str) -> str:
    return (
        re.sub(
            r"^(the|my)\s+|\s+(browser|app|application|program|window)$",
            "",
            (app or "").lower().strip(),
        )
        .removesuffix(".exe")
        .strip()
    )


def names_for(app: str) -> set[str]:
    """Every name the user might use for *app*: "edge" ~ "microsoft edge" ~ "msedge"."""
    from edith.server import desktop_control as dc

    want = _norm(app)
    exe = dc._APPS.get(want, want)
    out = {want, exe}
    out |= {k for k, v in dc._APPS.items() if v == exe}
    return {n for n in out if n}


def named(app: str, said: str) -> bool:
    """Did the user name this app in what they just said?"""
    s = (said or "").lower()
    return any(
        len(n) >= 3 and re.search(rf"\b{re.escape(n)}\b", s) for n in names_for(app)
    )


def front_matches(app: str, hwnd: int) -> bool:
    from edith.server import desktop_control as dc

    title, exe = dc.window_info(hwnd)
    return any(n and (n in exe or n in title.lower()) for n in names_for(app))


def check(app: str, said: str) -> tuple[str | None, str]:
    """Which window a desktop action may use.

    Returns ("", "") for the window in front, (app, "") when the user named another
    app (the caller brings it forward first), or (None, why) to refuse.
    """
    from edith.server import desktop_control as dc

    if _norm(app) in _GENERIC:
        return "", ""
    front = dc._front()
    if front and front_matches(app, front):
        return "", ""
    if named(app, said):
        return app, ""
    title, exe = dc.window_info(front)
    return None, (
        f"Top-window lock: the window in front is {title or exe or 'another app'}, and the user didn't ask "
        f"to use {app}. Work in the window in front, or ask the user to bring {app} forward or name it."
    )


def bring_forward(app: str) -> int | None:
    """Restore and focus the named app's window; it becomes the window in front."""
    from edith.server import desktop_control as dc

    want = _norm(app)
    hwnd = dc._find_hwnd(want, dc._APPS.get(want, want))
    if hwnd and dc.focus(hwnd):
        return hwnd
    return None
