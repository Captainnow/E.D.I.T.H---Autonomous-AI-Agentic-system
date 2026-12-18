"""Plays a learned skill on the window in front: the top-window lock.

Each step's target is found again at run time, never at a stored position:
  1. zone + UIA signature   (the control itself, by AutomationId / name / type)
  2. zone picture           (template match of the 64x64 patch, checked by dhash; then ORB)
  3. zone OCR               (the control's name, read off the screen)
  4. workspace landmark     (the zone's centre, only for scrolls/drags on a canvas)
Clicks never fall back to a guess: if a target can't be found, the skill stops
and says which step. Before each step EDITH waits until the app is in the state
it was in when you did it (same window/dialog), and each run's outcome feeds the
skill's weight over its last 25 runs.
"""

from __future__ import annotations

import ctypes
import io
import logging
import time
from typing import Any

from edith.neural_learner import eskill, index, signature, zones

log = logging.getLogger(__name__)

READY_S = 4.0  # longest wait for a window/dialog to be ready
FIND_S = 5.0  # longest wait for a step's control to appear (search results loading...)
APP_S = 8.0  # longest wait for the skill's app to come to the front
_TASKBAR = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd"}
TEMPLATE_MIN = 0.72
DHASH_MAX = 14


class StepFailed(Exception):
    pass


# -- input (marked as injected, so a recording never captures EDITH's own replay) ------------

_M = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}


def _move(x: int, y: int) -> None:
    ctypes.windll.user32.SetCursorPos(int(x), int(y))


def _btn(btn: str, down: bool) -> None:
    ctypes.windll.user32.mouse_event(_M[btn][0 if down else 1], 0, 0, 0, 0)


def _click(x: int, y: int, btn: str, n: int, hold_ms: int) -> None:
    _move(x, y)
    time.sleep(0.04)
    for i in range(n):
        _btn(btn, True)
        time.sleep(hold_ms / 1000 if hold_ms else 0.03)
        _btn(btn, False)
        if i < n - 1:
            time.sleep(0.06)


def _drag(a: tuple[int, int], b: tuple[int, int], btn: str, hold_ms: int) -> None:
    _move(*a)
    time.sleep(0.05)
    _btn(btn, True)
    time.sleep(max(0.08, min(hold_ms, 1500) / 1000 * 0.3))
    for k in range(1, 13):  # a visible, gentle path: apps ignore a teleporting drag
        _move(a[0] + (b[0] - a[0]) * k / 12, a[1] + (b[1] - a[1]) * k / 12)
        time.sleep(0.02)
    _btn(btn, False)


def _wheel(x: int, y: int, notches: int) -> None:
    _move(x, y)
    time.sleep(0.03)
    step = 1 if notches > 0 else -1
    for _ in range(abs(notches)):
        ctypes.windll.user32.mouse_event(0x0800, 0, 0, 120 * step, 0)
        time.sleep(0.03)


# -- the window in front ---------------------------------------------------------------------


def _front() -> int:
    from edith.server import desktop_control as dc

    return dc._front()


def _state(hwnd: int) -> dict[str, Any]:
    from edith.neural_learner.recorder import Targets

    return Targets.window_state(Targets._top(hwnd))


def wait_ready(want: dict[str, Any] | None, timeout: float = READY_S) -> bool:
    """Until the window in front is the kind of window the step started in."""
    if not want or not want.get("cls"):
        return True
    began = time.time()
    end = time.monotonic() + timeout
    while time.monotonic() < end and not _killed_since(began):
        if _state(_front()).get("cls") == want["cls"]:
            return True
        time.sleep(0.1)
    return False


# -- finding a target ------------------------------------------------------------------------


def find_uia(
    win: Any,
    target: dict[str, Any],
    box: tuple[int, int, int, int],
    limit_s: float = 1.5,
) -> tuple[int, int] | None:
    import uiautomation as auto

    want = target.get("uia") or {}
    if not (want.get("aid") or want.get("name")):
        return None
    best, best_score = None, 0.0
    end = time.monotonic() + limit_s
    for ctrl, _depth in auto.WalkControl(win, includeTop=False, maxDepth=14):
        if time.monotonic() > end:
            break
        try:
            if want.get("ct") and ctrl.ControlTypeName != want["ct"]:
                continue
            quick = {
                "aid": ctrl.AutomationId,
                "name": ctrl.Name,
                "ct": ctrl.ControlTypeName,
            }
            if signature.uia_score(want, quick) < 0.4:
                continue
            r = ctrl.BoundingRectangle
            cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
            if r.width() <= 0 or not (
                box[0] <= cx <= box[2] and box[1] <= cy <= box[3]
            ):
                continue
            score = signature.uia_score(want, signature.uia(ctrl))
        except Exception:
            continue
        if score > best_score:
            best, best_score = (cx, cy), score
    return best if best_score >= 0.55 else None


def find_first_of_kind(
    win: Any,
    target: dict[str, Any],
    box: tuple[int, int, int, int],
    limit_s: float = 1.5,
) -> tuple[int, int] | None:
    """The first control of the step's type in its zone, in reading order. For a result
    picked after a search: with a new search the item has a new name and picture, but
    "the top result" is still the first one of its kind where the results are."""
    import uiautomation as auto

    ct = (target.get("uia") or {}).get("ct")
    if not ct:
        return None
    found: list[tuple[int, int, int]] = []
    end = time.monotonic() + limit_s
    for ctrl, _depth in auto.WalkControl(win, includeTop=False, maxDepth=14):
        if time.monotonic() > end:
            break
        try:
            if ctrl.ControlTypeName != ct:
                continue
            r = ctrl.BoundingRectangle
            cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
            if r.width() > 4 and box[0] <= cx <= box[2] and box[1] <= cy <= box[3]:
                found.append((cy // 24, cx, cy))  # rows of ~24 px, then left to right
        except Exception:
            continue
    if not found:
        return None
    _, cx, cy = min(found)
    return cx, cy


def find_visual(
    target: dict[str, Any], box: tuple[int, int, int, int]
) -> tuple[int, int] | None:
    vis = target.get("vis")
    if not vis:
        return None
    import cv2
    import numpy as np
    from PIL import Image, ImageGrab

    shot = ImageGrab.grab(bbox=box, all_screens=True)
    area = np.asarray(shot.convert("L"))
    patch = (
        Image.open(io.BytesIO(vis["p"]))
        .convert("L")
        .resize((signature.CROP, signature.CROP))
    )
    tpl = np.asarray(patch)
    best = (0.0, None, 0, 1.0)

    def try_scale(scale: float) -> None:
        nonlocal best
        t = cv2.resize(tpl, None, fx=scale, fy=scale) if scale != 1.0 else tpl
        if (
            t.shape[0] >= area.shape[0]
            or t.shape[1] >= area.shape[1]
            or t.shape[0] < 16
        ):
            return
        res = cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED)
        _, val, _, loc = cv2.minMaxLoc(res)
        if val > best[0]:
            best = (val, loc, t.shape[0], scale)

    for scale in (1.0, 0.9, 1.1, 0.8, 1.25, 0.7, 1.4):  # other DPI / zoom levels
        try_scale(scale)
    for d in (-0.04, -0.02, 0.02, 0.04):  # then refine around the best
        try_scale(best[3] + d)
    best = best[:3]
    val, loc, side = best
    if loc is not None and val >= TEMPLATE_MIN:
        found = shot.crop((loc[0], loc[1], loc[0] + side, loc[1] + side))
        if signature.hamming(signature.dhash(found), vis["h"]) <= DHASH_MAX:
            return box[0] + loc[0] + side // 2, box[1] + loc[1] + side // 2
    if vis.get("o"):  # ORB: robust to scaling and small redraws
        des = np.frombuffer(vis["o"], np.uint8).reshape(-1, 32)
        det = signature.orb_detector(1500)
        kps, des2 = det.detectAndCompute(area, None)
        if des2 is not None and len(des) >= 6:
            pairs = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(des, des2)
            good = [m for m in pairs if m.distance < 48]
            if len(good) >= 8:
                xs = sorted(kps[m.trainIdx].pt[0] for m in good)
                ys = sorted(kps[m.trainIdx].pt[1] for m in good)
                return box[0] + int(xs[len(xs) // 2]), box[1] + int(ys[len(ys) // 2])
    return None


def find_ocr(
    target: dict[str, Any], box: tuple[int, int, int, int]
) -> tuple[int, int] | None:
    name = (target.get("uia") or {}).get("name", "")
    if not name or len(name) > 60:
        return None
    from edith.server import screen_sight

    img, origin = screen_sight.grab(box)
    hits = screen_sight.find_text(screen_sight.ocr(img), name, origin)
    return (hits[0].x, hits[0].y) if hits else None


def locate(
    target: dict[str, Any], *, landmark: bool = False, first_of_kind: bool = False
) -> tuple[tuple[int, int], str]:
    import uiautomation as auto

    from edith.server import screen_sight

    hwnd = _front()
    win_box = screen_sight.window_rect(hwnd)
    if win_box is None:
        raise StepFailed("there is no window in front")
    box = zones.zone_box(target.get("zone", ""), win_box)
    with auto.UIAutomationInitializerInThread():
        win = auto.ControlFromHandle(hwnd)
        if (
            win is not None
            and first_of_kind
            and (pt := find_first_of_kind(win, target, box))
        ):
            return pt, "first result"
        if win is not None and (pt := find_uia(win, target, box)):
            return pt, "uia"
    if pt := find_visual(target, box):
        return pt, "picture"
    if pt := find_ocr(target, box):
        return pt, "ocr"
    if landmark:
        return ((box[0] + box[2]) // 2, (box[1] + box[3]) // 2), "landmark"
    raise StepFailed(
        f"I couldn't find {target.get('label') or 'the control'} in the {zones.SHORT.get(target.get('zone', ''), 'window')}"
    )


# -- running ---------------------------------------------------------------------------------


def locate_wait(
    target: dict[str, Any],
    *,
    landmark: bool = False,
    first_of_kind: bool = False,
    timeout: float = FIND_S,
) -> tuple[tuple[int, int], str]:
    """locate(), retried until the control appears: after typing a search the results
    take a moment, and clicking at once found nothing (or the old results). A drag or
    scroll falls back to the zone's landmark only once the wait is over."""
    end, began = time.monotonic() + timeout, time.time()
    while True:
        try:
            return locate(target, first_of_kind=first_of_kind)
        except StepFailed:
            if _killed_since(began):
                raise _UserStop(_kill_why()) from None
            if time.monotonic() >= end:
                if landmark:
                    return locate(target, landmark=True, first_of_kind=first_of_kind)
                raise
            time.sleep(0.3)


def _killed_since(t: float) -> bool:
    from edith.server import kill_switch

    return kill_switch.fired_since(t)


def _kill_why() -> str:
    from edith.server import kill_switch

    return kill_switch.WHY


def _front_app() -> str:
    from edith.neural_learner.recorder import Targets

    return Targets.app_of(Targets._top(_front())).lower()


def ensure_app(app: str) -> bool:
    """Bring the skill's app to the front, opening it if it isn't running."""
    want = app.lower()
    if not want or _front_app() == want:
        return True
    stem = want.removesuffix(".exe")
    from edith.server import window_lock

    if window_lock.bring_forward(stem) is None:
        try:
            from edith.server import launcher

            launcher.open_anything(stem, f"open {stem}")
        except Exception:
            log.warning("Couldn't open %s for a skill", stem, exc_info=True)
    end, began = time.monotonic() + APP_S, time.time()
    while time.monotonic() < end and not _killed_since(began):
        if _front_app() == want:
            time.sleep(0.4)  # let it finish drawing
            return True
        time.sleep(0.2)
    return False


def _launches_app(st: dict[str, Any]) -> bool:
    """A step that only opened the app from the taskbar (needless once it's in front)."""
    t = st.get("t") or {}
    return st["g"] == "click" and (t.get("before") or {}).get("cls") in _TASKBAR


def _words(text: str) -> set[str]:
    import re

    return {
        w[:4] for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) >= 3
    }


def plan(
    steps: list[dict[str, Any]], texts: list[str]
) -> list[tuple[dict[str, Any], str | None, bool]]:
    """Each step with the text it types (the user's new words, in order) and whether it
    is a result to pick by position: the first click after a changed text, or any click
    on something named like the old text."""
    overrides = list(texts)
    out: list[tuple[dict[str, Any], str | None, bool]] = []
    changed: set[str] = set()  # words of texts typed while teaching that now differ
    pick_next = False
    for st in steps:
        g = st["g"]
        if g == "text":
            old = st.get("text", "")
            new = overrides.pop(0) if overrides else old
            if new.strip().lower() != old.strip().lower():
                changed |= _words(old)
                pick_next = True
            out.append((st, new, False))
            continue
        result = False
        if g == "click" and changed:
            name = (st.get("t") or {}).get("label", "")
            result = pick_next or bool(_words(name) & changed)
            pick_next = False
        out.append((st, None, result))
    return out


def find_skill(name: str) -> dict[str, Any] | None:
    entries = index.load()
    for e in entries:
        if name.lower() in (e.get("id", "").lower(), e.get("name", "").lower()):
            return e
    hits = index.match(name, k=1, floor=0.5)
    return hits[0][1] if hits else None


class _UserStop(StepFailed):
    """Esc twice or the kill switch: not the skill's fault."""


def _watcher():
    """Esc twice (and the kill switch) stop a replay between steps, as they stop tasks."""
    import sys

    if sys.platform != "win32":
        return None
    try:
        from edith.server.pilot_mode import _Stop

        return _Stop()
    except Exception:
        log.warning("Esc watcher unavailable for a skill", exc_info=True)
        return None


def _check_stop(stop, since: float) -> None:  # noqa: ANN001
    from edith.server import kill_switch

    if stop is not None and stop.why:
        raise _UserStop(stop.why)
    if kill_switch.fired_since(since):
        raise _UserStop(kill_switch.WHY)


def run(name: str, texts: list[str] | None = None) -> str:
    from edith.server import desktop_control as dc

    entry = find_skill(name)
    if entry is None:
        return f'I haven\'t learned "{name}". Say: learn how to {name}.'
    data = eskill.load((index.folder() / entry["file"]).read_bytes())
    steps = data["steps"]
    began = time.time()
    if data.get("app"):
        if not ensure_app(data["app"]):
            if _killed_since(began):
                return f'"{entry["name"]}" didn\'t start: {_kill_why()}'
            return f'"{entry["name"]}" was learned in {data["app"]}, and I couldn\'t bring it to the front.'
        while steps and _launches_app(
            steps[0]
        ):  # it's open now: skip the taskbar click
            steps = steps[1:]
    ok, done, how, user_stop = True, 0, [], False
    total = sum(1 for st in steps if st["g"] != "say")
    stop, since = _watcher(), began  # a press while the app came forward counts too
    try:
        for i, (st, typed, result) in enumerate(plan(steps, list(texts or []))):
            _check_stop(stop, since)
            start = st.get("t") or st.get("from") or {}
            if not wait_ready(start.get("before")):
                _check_stop(
                    stop, since
                )  # a stop during the wait is the user's, not the skill's
                raise StepFailed(
                    f"step {i + 1} needs the {start['before'].get('title') or 'same'} window, which didn't appear"
                )
            g = st["g"]
            if st.get("secret"):
                raise StepFailed(
                    f"step {i + 1} types a password; type it yourself, then ask me to carry on"
                )
            if g == "click":
                pt, via = locate_wait(st["t"], first_of_kind=result)
                _click(
                    *pt,
                    st.get("btn", "left"),
                    int(st.get("n", 1)),
                    int(st.get("hold", 0)),
                )
            elif g == "drag":
                a, via = locate_wait(st["from"], landmark=True)
                b, _ = locate_wait(st["to"], landmark=True)
                _drag(a, b, st.get("btn", "left"), int(st.get("hold", 0)))
            elif g == "wheel":
                pt, via = locate_wait(st["t"], landmark=True)
                _wheel(*pt, int(st["notches"]))
            elif g == "keys":
                dc.press(st["k"])
                via = "keys"
            elif g == "text":
                dc.type_text(typed or "")
                via = "keys"
            else:
                continue
            how.append(via)
            done += 1
            wait_ready(st.get("after"), timeout=2.5)
            time.sleep(0.12)
    except StepFailed as exc:
        ok, user_stop = False, isinstance(exc, _UserStop)
        msg = f'"{entry["name"]}" stopped at step {done + 1} of {total}: {str(exc).rstrip(".")}.'
    finally:
        if stop is not None:
            stop.close()
    if not user_stop:  # a run the user stopped says nothing about the skill
        index.record_run(entry["id"], ok)
    if ok:
        return f'Done: "{entry["name"]}", {done} steps.'
    return msg
