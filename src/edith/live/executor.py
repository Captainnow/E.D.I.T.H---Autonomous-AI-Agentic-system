"""Closed-loop actions: act on an element, wait for the window to settle, report what changed.

Two tools for the brain (they run through its _run_tool, so the owner lock, the kill
switch / interrupt, the action log and "say yes first" for risky clicks all hold):

  ui_look  the front window as refs: e1 Button 'Play', e2 Edit 'Search', ...
  ui_act   click / type (optionally + Enter) / keys / scroll, on a ref, an ordinal
           ("second result"), a name ("the play button") or "that"; then it waits
           until the window has changed and stopped changing (at most 1.5 s), reads it
           again, and answers with what happened and the new refs, so the next step is
           decided on what is really on screen.

The actions themselves are desktop_control's (top-window lock, stale-item refusal,
password fields refused, risky clicks held for a yes): nothing here acts by itself.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable

from edith.live import latency
from edith.live.memory import MEMORY
from edith.live.perception import El, View

log = logging.getLogger(__name__)

SETTLE_S = 1.5
FIRST_LOOK_S = 0.15
STILL_S = 0.6  # nothing changed and nothing moving for this long: done waiting
PIXEL_CHANGE = 5  # difference-hash bits that count as a visible change
_OK = ("Clicked", "Double-clicked", "Right-clicked", "Typed", "Pressed", "Scrolled")

_S = {"type": "string"}


def _fn(
    name: str, desc: str, props: dict | None = None, required: list[str] | None = None
) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {
                "type": "object",
                "properties": props or {},
                "required": required or [],
            },
        },
    }


TOOLS = [
    _fn(
        "ui_look",
        "See the window in front as its controls, each with a ref (e1, e2...): type and name. Read on "
        "the PC (no screenshot). Call it before ui_act when you don't know what's on screen.",
    ),
    _fn(
        "ui_act",
        "Act in the window in front and get back what changed. action: click | type | keys | scroll. "
        "target: a ref from ui_look (e7), an ordinal ('second result', 'last link'), a name ('play "
        "button') or 'that' (the last thing acted on). type: text (+ submit true to press Enter). "
        "keys: e.g. 'ctrl+s'. scroll: direction up/down, amount 1-10. Prefer this over clicking blind: "
        "it waits for the window to settle and returns the new refs.",
        {
            "action": {"type": "string", "enum": ["click", "type", "keys", "scroll"]},
            "target": _S,
            "text": _S,
            "submit": {"type": "boolean"},
            "keys": _S,
            "direction": {"type": "string", "enum": ["up", "down"]},
            "amount": {"type": "integer"},
            "double": {"type": "boolean"},
        },
        ["action"],
    ),
]
NAMES = {t["function"]["name"] for t in TOOLS}


# -- waiting for the window to settle ---------------------------------------------------------


def settle(
    before: View,
    before_px: int | None,
    read: Callable[[], View | None],
    picture: Callable[[int], int | None],
    *,
    limit: float = SETTLE_S,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[View | None, bool, float]:
    """(the view after, did it change, ms waited). Returns as soon as the window has
    changed and two looks agree, or nothing has changed for STILL_S."""
    from edith.neural_learner.signature import hamming

    start = clock()
    sleep(FIRST_LOOK_S)
    last: tuple[str, int | None] | None = None
    still_since = clock()
    view: View | None = None
    changed = False
    while True:
        view = read()
        if view is None:
            break
        px = None if view.private else picture(view.hwnd)
        moved_px = (
            px is not None
            and before_px is not None
            and hamming(px, before_px) > PIXEL_CHANGE
        )
        changed = (
            view.hwnd != before.hwnd
            or view.fingerprint != before.fingerprint
            or moved_px
        )
        sig = (view.fingerprint, px)
        same_as_last = (
            last is not None
            and last[0] == sig[0]
            and (sig[1] is None or last[1] is None or hamming(sig[1], last[1]) <= 2)
        )
        if not same_as_last:
            still_since = clock()
        if changed and same_as_last:
            break
        if not changed and clock() - still_since >= STILL_S:
            break
        if clock() - start >= limit:
            break
        last = sig
        sleep(0.12)
    return view, changed, (clock() - start) * 1000


# -- the tools --------------------------------------------------------------------------------


def _look() -> View | None:
    from edith.live import perception
    from edith.server import desktop_control as dc

    view = perception.snapshot(fresh=True)
    if view is not None:
        MEMORY.saw(view)
        dc._SHOWN[view.hwnd] = view.raw  # ref eN's element is desktop_click id N's
    return view


def _page(view: View, **extra: Any) -> dict[str, Any]:
    page = {"window": view.title, "app": view.app, "elements": view.lines(40), **extra}
    if view.private:
        page["note"] = (
            "A password box or secrets window is in front: no pictures are taken."
        )
    return {"page": page}


def _scroll(el: El | None, view: View, direction: str, amount: int) -> str:
    from edith.neural_learner import replay
    from edith.server import desktop_control as dc
    from edith.server import screen_sight

    if not dc.focus(view.hwnd):
        return f"Windows wouldn't let me focus {view.title}."
    if el is not None and 1 <= el.idx <= len(view.raw):
        x, y = view.raw[el.idx - 1].x, view.raw[el.idx - 1].y
    else:
        box = screen_sight.window_rect(view.hwnd)
        if box is None:
            return "The window isn't visible."
        x, y = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
    n = max(1, min(10, int(amount or 3)))
    replay._wheel(x, y, n if direction == "up" else -n)
    return f"Scrolled {direction} {n}."


def run(name: str, args: dict[str, Any], said: str) -> Any:
    import uiautomation as auto

    from edith.live import perception
    from edith.server import desktop_control as dc

    with auto.UIAutomationInitializerInThread():
        if name == "ui_look":
            view = _look()
            if view is None:
                return "There's no window in front to look at."
            return _page(view)
        if name != "ui_act":
            return f"Unknown tool {name}"
        action = str(args.get("action", "")).lower()
        target = str(args.get("target", "") or "").strip()
        view = MEMORY.view
        win = dc._window("")
        if view is None or win is None or view.hwnd != win.NativeWindowHandle:
            view = _look()  # another window is in front now: read it first
        if view is None:
            return "There's no window in front."
        el = MEMORY.resolve(target) if target else None
        if target and el is None:
            view = _look() or view  # the screen may have changed since the last look
            el = MEMORY.resolve(target)
        if action in ("click",) and el is None:
            return {
                "page": {
                    "error": f"No control like {target!r} in {view.title}."
                    if target
                    else "Say which control to click.",
                    "elements": view.lines(30),
                }
            }
        if action == "type" and el is not None and el.password:
            return "That's a password field, so I won't type into it. Please type it yourself."
        before_px = None if view.private else perception.picture_hash(view.hwnd)
        t0 = time.monotonic()
        if action == "click":
            res = dc.run(
                "desktop_click",
                {"id": el.idx, "double": bool(args.get("double"))},
                said,
            )
        elif action == "type":
            text = str(args.get("text", ""))
            res = dc.run(
                "desktop_type",
                {"id": el.idx, "text": text} if el else {"text": text},
                said,
            )
            if args.get("submit") and isinstance(res, str) and res.startswith("Typed"):
                res = f"{res} {dc.run('desktop_keys', {'keys': 'enter'}, said)}"
        elif action == "keys":
            res = dc.run("desktop_keys", {"keys": str(args.get("keys", ""))}, said)
        elif action == "scroll":
            res = _scroll(
                el,
                view,
                str(args.get("direction", "down")),
                int(args.get("amount") or 3),
            )
        else:
            return "action must be click, type, keys or scroll."
        if isinstance(res, dict) and "confirm" in res:
            MEMORY.did(el, action, "held for a yes")
            return res  # the brain holds it; execute() runs it after the user's yes
        did = res if isinstance(res, str) else str(res)
        if not did.startswith(_OK):
            MEMORY.did(el, action, did)
            return did
        after, changed, settle_ms = settle(
            view, before_px, _look_quiet, perception.picture_hash
        )
        latency.tool(
            f"ui_act:{action}", (time.monotonic() - t0) * 1000, settle_ms, changed
        )
        MEMORY.did(el, action, did)
        if after is None:
            return f"{did} The window closed or lost focus."
        MEMORY.saw(after)
        dc._SHOWN[after.hwnd] = after.raw
        return _page(
            after,
            did=did,
            changed=changed,
            check=(
                "The window changed: verify it shows what was asked before the next step."
                if changed
                else "Nothing on screen changed after this action: it may not have worked."
            ),
        )


def _look_quiet() -> View | None:
    from edith.live import perception

    try:
        return perception.snapshot(fresh=True)
    except Exception:
        return None


def execute(action: str, args: dict[str, Any]) -> str:
    """A risky action the user said yes to (held by the brain)."""
    from edith.server import desktop_control as dc

    return dc.execute(action, args)
