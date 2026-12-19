"""App control maps: each taught app's controls, by name, and the tasks built from them.

Teaching ("Learn the Inzx app", or the HUD's Learn button): EDITH brings the app
forward and you name its controls one at a time: say or type "search bar", click
it; "next", click it; "play", click it... Then teach tasks out of them: "task play
song", click the search bar, type a song, press Enter, click the first result,
"done". See mapper.py.

Commands then go straight to the controls, with no model in the loop:
  "next" / "skip"           -> clicks the control you named next
  "pause" / "resume"        -> play/pause (one toggle button serves both)
  "play Believer in Inzx"   -> the task "play song", typing "Believer" where you typed
  "search Arijit"           -> a task, or the built-in recipe: search bar, type, Enter

A control is found again, fastest first:
  1. the control at its taught place, when UI Automation says it is the same one
  2. its picture near its taught place
  3. its UI Automation identity anywhere in the window (when it has a real one)
  4. its taught place, anchored to the window edge it sits near, so a resize or
     maximise keeps it right. That is what makes apps without UIA names work
     (Inzx is Flutter: every control is an unnamed pane).
A place is stored relative to the app's window, never the screen.
"""

from __future__ import annotations

import logging
import re
import threading
import time
import zlib
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

MAGIC = b"EMP1"
EDGE = 0.3  # within 30% of an edge, a control keeps its distance to that edge
SETTLE_S = 3.0  # longest wait for search results to finish appearing
RECENT_S = 45 * 60  # a running app used this recently answers "next" without its name

# -- words -------------------------------------------------------------------------------

_WAKE = re.compile(r"^\W*((hey|hi|ok|okay)\W+)?(edith|eddie|edyth)\b\W*", re.I)
_NOT_A_COMMAND = re.compile(
    r"^\W*(what|why|how|when|where|who|which|can you tell|do you|did you|have you|is|are)\b"
    r"|\b(don'?t|do not|never|forget|learn|teach|map)\b|\?\s*$",
    re.I,
)
_LAUNCH_WORDS = {
    "open",
    "launch",
    "start",
    "run",
    "switch",
    "go",
    "to",
    "and",
    "then",
    "&",
    "also",
}
FILLER = set(
    "a an the please now just for me my this that it can could would will you kindly "
    "go ahead edith sir song songs track music button btn icon app application player "
    "one current".split()
)
CLICK_VERBS = {"click", "press", "tap", "hit", "select", "push", "use"}
PREP = {"in", "on", "with", "using", "from", "via", "inside", "at"}
# What a control means, so "skip" finds the control you named "next".
SYNONYMS: dict[str, set[str]] = {
    "next": {
        "next",
        "skip",
        "forward",
        "next song",
        "skip song",
        "next track",
        "skip this",
    },
    "previous": {
        "previous",
        "prev",
        "previous song",
        "last song",
        "previous track",
        "play previous",
    },
    # Not "stop", "start", "continue" or "back": those are EDITH's own words, or a page's.
    "play": {"play", "resume", "unpause", "play again", "play pause"},
    "pause": {"pause", "pause music", "stop music", "play pause"},
    "search": {"search", "search bar", "search box", "search field", "find"},
    "result": {
        "first result",
        "top result",
        "result",
        "first song",
        "first item",
        "first",
    },
    "shuffle": {"shuffle", "shuffle on", "shuffle off", "random"},
    "repeat": {"repeat", "loop", "repeat on", "repeat off"},
    "like": {"like", "love", "favourite", "favorite", "heart", "add to favourites"},
    "mute": {"mute", "unmute", "sound off", "sound on"},
    "volume up": {"volume up", "louder", "increase volume", "turn it up"},
    "volume down": {
        "volume down",
        "quieter",
        "softer",
        "decrease volume",
        "turn it down",
    },
    "home": {"home", "go home", "main page"},
    "library": {"library", "my library", "playlists"},
}
# A toggle is one button: a control taught as "play" also pauses, and the other way round.
TOGGLES = ({"play", "pause"},)
# The command names another place to do it: leave it to the brain, not a taught app.
ELSEWHERE = {
    "youtube",
    "spotify",
    "chrome",
    "brave",
    "edge",
    "firefox",
    "browser",
    "google",
    "website",
    "web",
    "online",
    "whatsapp",
    "telegram",
    "gmail",
    "phone",
    "netflix",
}


def words(text: str) -> list[str]:
    return re.findall(r"[\w'&.+-]+", (text or "").replace("/", " "))


def norm(text: str) -> str:
    """'The Next button!' -> 'next': lower case, no filler, single spaces."""
    ws = [w.lower().strip(".'") for w in words(text)]
    return " ".join(w for w in ws if w and w not in FILLER)


def meanings(name: str, loose: bool = True) -> set[str]:
    """What a control means: {'next'} for 'skip', {'play','pause'} for 'play/pause'.
    loose (control names only): "search bar for songs" still means search. A command is
    never loose, or "play Believer" would mean the play button."""
    n = norm(name)
    out = {g for g, phrases in SYNONYMS.items() if n in phrases or n == g}
    if not out and loose:  # "search bar for songs": its first words decide
        toks = n.split()
        if toks and len(toks) <= 3:
            for g, phrases in SYNONYMS.items():
                if any(" ".join(toks[: k + 1]) in phrases for k in range(len(toks))):
                    out.add(g)
    return out


# -- places relative to the window --------------------------------------------------------


def anchor_of(x: float, y: float, box: tuple[int, int, int, int]) -> dict[str, list]:
    """Where a click sits in its window: a distance in px to the edge it is near, or a
    fraction of the window when it is in the middle. A player bar at the bottom keeps
    its distance to the bottom when the window is maximised; a centred list scales."""
    left, top, right, bottom = box
    w, h = max(1, right - left), max(1, bottom - top)
    rx, ry = (x - left) / w, (y - top) / h
    ax = (
        ["l", round(x - left)]
        if rx < EDGE
        else ["r", round(right - x)]
        if rx > 1 - EDGE
        else ["f", round(rx, 4)]
    )
    ay = (
        ["t", round(y - top)]
        if ry < EDGE
        else ["b", round(bottom - y)]
        if ry > 1 - EDGE
        else ["f", round(ry, 4)]
    )
    return {"ax": ax, "ay": ay}


def point_of(
    ctrl: dict[str, Any], box: tuple[int, int, int, int], scale: float = 1.0
) -> tuple[int, int]:
    """The control's taught place in the window as it is now (scale: DPI now / then)."""
    left, top, right, bottom = box

    def axis(a: list, lo: int, hi: int) -> float:
        mode, v = a[0], float(a[1])
        if mode in ("l", "t"):
            return lo + v * scale
        if mode in ("r", "b"):
            return hi - v * scale
        return lo + v * (hi - lo)

    x = axis(ctrl["ax"], left, right)
    y = axis(ctrl["ay"], top, bottom)
    return (
        round(min(max(x, left + 1), right - 2)),
        round(min(max(y, top + 1), bottom - 2)),
    )


def kind_of(uia: dict[str, Any], name: str) -> str:
    ct = (uia or {}).get("ct", "")
    if ct in ("EditControl", "ComboBoxControl", "DocumentControl") or meanings(name) & {
        "search"
    }:
        return "input"
    if ct in ("ListItemControl", "DataItemControl", "TreeItemControl") or meanings(
        name
    ) & {"result"}:
        return "item"
    return "button"


def strong_identity(uia: dict[str, Any]) -> bool:
    """A UIA identity worth searching by: an AutomationId, or a real name (not 'Pane')."""
    name = (uia or {}).get("name", "")
    return bool((uia or {}).get("aid")) or (
        len(name) >= 2
        and name.lower() not in {"pane", "window", "button", "group", "custom"}
    )


# -- storage ------------------------------------------------------------------------------

_LOCK = threading.Lock()
_CACHE: dict[Path, tuple[float, dict[str, Any]]] = {}


def folder() -> Path:
    from edith.core.paths import get_config_dir

    return get_config_dir() / "app_maps"


def slug(app: str) -> str:
    return re.sub(r"[^a-z0-9._-]+", "-", app.lower()).strip("-") or "app"


def path_for(app: str) -> Path:
    return folder() / f"{slug(app)}.emap"


def empty(app: str, title: str) -> dict[str, Any]:
    stem = app.lower().removesuffix(".exe")
    return {
        "v": 1,
        "app": app.lower(),
        "title": title or stem.title(),
        "aliases": sorted({stem, norm(title)} - {""}),
        "controls": {},
        "tasks": {},
        "used": 0,
    }


def dumps(m: dict[str, Any]) -> bytes:
    import msgpack

    return MAGIC + zlib.compress(msgpack.packb(m, use_bin_type=True), 6)


def loads(raw: bytes) -> dict[str, Any]:
    import msgpack

    if raw[:4] != MAGIC:
        raise ValueError("not an app map")
    return msgpack.unpackb(zlib.decompress(raw[4:]), raw=False, strict_map_key=False)


def load(app: str) -> dict[str, Any] | None:
    p = path_for(app)
    try:
        mt = p.stat().st_mtime
    except OSError:
        return None
    hit = _CACHE.get(p)
    if hit and hit[0] == mt:
        return hit[1]
    try:
        m = loads(p.read_bytes())
    except (OSError, ValueError, zlib.error):
        log.warning("Couldn't read the app map %s", p, exc_info=True)
        return None
    _CACHE[p] = (mt, m)
    return m


def save(m: dict[str, Any]) -> Path:
    p = path_for(m["app"])
    p.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(dumps(m))
        tmp.replace(p)
        _CACHE.pop(p, None)
    return p


def load_all() -> list[dict[str, Any]]:
    try:
        files = sorted(folder().glob("*.emap"))
    except OSError:
        return []
    out = []
    for f in files:
        m = load(f.stem)
        if m:
            out.append(m)
    return out


def remove(app: str) -> bool:
    p = path_for(app)
    try:
        p.unlink()
    except OSError:
        return False
    _CACHE.pop(p, None)
    return True


def touch(m: dict[str, Any], ok: bool, what: str) -> None:
    """Remember when the app was last used (for "next" without its name) and how runs go."""
    m["used"] = int(time.time())
    runs = m.setdefault("runs", {})
    runs[what] = (runs.get(what, "") + ("1" if ok else "0"))[-25:]
    try:
        save(m)
    except OSError:
        pass


# -- understanding a command --------------------------------------------------------------


def _mentions(m: dict[str, Any], text: str) -> bool:
    low = f" {text.lower()} "
    return any(
        a and len(a) >= 3 and re.search(rf"\b{re.escape(a)}\b", low)
        for a in m.get("aliases", [])
    )


def _strip_app(m: dict[str, Any], ws: list[str]) -> list[str]:
    """The command's words without the app's name and the "in"/"on" before it."""
    names = {a for a in m.get("aliases", []) if a}
    multi = [a.split() for a in names if " " in a]
    out: list[str] = []
    i = 0
    while i < len(ws):
        low = ws[i].lower()
        hit = 0
        if low in names:
            hit = 1
        for parts in multi:
            if [w.lower() for w in ws[i : i + len(parts)]] == parts:
                hit = len(parts)
        if hit:
            while out and out[-1].lower() in PREP:
                out.pop()
            i += hit
            continue
        out.append(ws[i])
        i += 1
    return out


_TAUGHT_AS = re.compile(
    r"^\s*(?:(?:when|whenever|if|once)\s+(?:i|you)\s+(?:say|tell you|ask(?: you)?(?: to)?)|"
    r"(?:it|this)\s+(?:means|is for)|for)\s+",
    re.I,
)


def key(text: str) -> str:
    """A control's name or a command, compared the same way: "when I say close tabs",
    "Close the tabs" and "click close tabs" all give "close tabs"."""
    toks = norm(_TAUGHT_AS.sub("", text or "")).split()
    while toks and (toks[0] in CLICK_VERBS or toks[0] == "on"):
        toks = toks[1:]
    return " ".join(toks)


def control_for(m: dict[str, Any], phrase: str) -> str | None:
    """The control a short command means, by its name or what it means ("skip" -> next)."""
    n = key(phrase)
    toks = n.split()
    if not n or len(toks) > 6:
        return None
    controls = {k: v for k, v in m.get("controls", {}).items() if not k.startswith("~")}
    for name in controls:
        if key(name) == n:
            return name
    want = meanings(n, loose=False)
    if not want:
        return None
    for name in controls:
        if meanings(key(name)) & want:
            return name
    for (
        pair
    ) in TOGGLES:  # "pause" with only a "play" button taught: it is the same button
        if want & pair:
            for name in controls:
                if meanings(key(name)) & pair:
                    return name
    return None


def _slot_words(ws: list[str], drop: set[str]) -> str:
    keep = [w for w in ws if w.lower() not in drop]
    while keep and (keep[0].lower() in FILLER | PREP):
        keep.pop(0)
    while keep and (keep[-1].lower() in FILLER | PREP):
        keep.pop()
    return " ".join(keep).strip(" .,!")


def task_for(m: dict[str, Any], ws: list[str]) -> tuple[str, str] | None:
    """(task name, the value to type) when the command starts with a task's verb:
    "play Believer" with the task "play song" gives ("play song", "Believer")."""
    low = [w.lower() for w in ws]
    for name, task in sorted(m.get("tasks", {}).items(), key=lambda kv: -len(kv[0])):
        verb = task.get("verb", "")
        if not verb or verb not in low[:2]:
            continue
        rest = ws[low.index(verb) + 1 :]
        value = _slot_words(rest, set(norm(name).split()) - set(PREP))
        if task.get("slots"):
            if value:
                return name, value
        elif not value or norm(value) == "":
            return name, ""
    return None


def recipe_for(m: dict[str, Any], ws: list[str]) -> tuple[str, str] | None:
    """The built-in recipe when no task was taught: "play X" / "search X" with a mapped
    search bar types X there and presses Enter (then clicks the first result to play)."""
    low = [w.lower() for w in ws]
    if not low or low[0] not in ("play", "search", "find"):
        return None
    search = next((n for n in m.get("controls", {}) if "search" in meanings(n)), None)
    if not search:
        return None
    rest = ws[1:]
    if rest and rest[0].lower() == "for":
        rest = rest[1:]
    value = _slot_words(rest, set())
    return (f"*{low[0]}", value) if value else None


def recipe_steps(m: dict[str, Any], verb: str) -> list[dict[str, Any]]:
    search = next(n for n in m["controls"] if "search" in meanings(n))
    steps: list[dict[str, Any]] = [
        {"do": "click", "c": search},
        {"do": "type", "slot": "text"},
        {"do": "key", "k": "enter"},
    ]
    result = next((n for n in m["controls"] if "result" in meanings(n)), None)
    if verb == "play" and result:
        steps.append({"do": "click", "c": result})
    return steps


def resolve(
    command: str,
    maps: list[dict[str, Any]] | None = None,
    front_app: str = "",
    running: set[str] | None = None,
) -> dict[str, Any] | None:
    """What a command asks of a taught app, or None (then the brain handles it).

    {"map": m, "control": name} | {"map": m, "task": name, "value": text}.
    The app: the one named in the command; else the one in front; else one that is
    running and was used recently (a control); else the only one that can do it (a task).
    """
    text = _WAKE.sub("", command or "").strip(" .!")
    if not text or _NOT_A_COMMAND.search(text):
        return None
    maps = load_all() if maps is None else maps
    if not maps:
        return None
    running = running or set()
    named = [m for m in maps if _mentions(m, text)]
    low_words = {w.lower() for w in words(text)}
    if not named and low_words & ELSEWHERE:
        return None  # "play Believer on YouTube" is not the Inzx map

    def attempt(m: dict[str, Any], strict_running: bool) -> dict[str, Any] | None:
        ws = _strip_app(m, words(text))
        if (low_words & ELSEWHERE) - set(m.get("aliases", [])):
            return None
        if _mentions(m, text):
            # "open inzx and play X": opening it is the first step of the task, not a word of it
            while ws and ws[0].lower() in _LAUNCH_WORDS:
                ws = ws[1:]
            if all(w.lower() in FILLER for w in ws):
                return {
                    "map": m,
                    "open": True,
                }  # just "open inzx" / "open the inzx app"
        if c := control_for(m, " ".join(ws)):
            if strict_running and m["app"] not in running:
                return None  # "pause" while the app isn't open: the system media keys
            return {"map": m, "control": c}
        if t := task_for(m, ws):
            return {"map": m, "task": t[0], "value": t[1]}
        if r := recipe_for(m, ws):
            return {"map": m, "task": r[0], "value": r[1]}
        return None

    if named:
        for m in named:
            if hit := attempt(m, strict_running=False):
                return hit
        return None
    front = [m for m in maps if m["app"] == (front_app or "").lower()]
    for m in front:
        if hit := attempt(m, strict_running=False):
            return hit
    now = time.time()
    recent = sorted(
        (
            m
            for m in maps
            if m not in front
            and m["app"] in running
            and now - m.get("used", 0) < RECENT_S
        ),
        key=lambda m: -m.get("used", 0),
    )
    for m in recent:
        if hit := attempt(m, strict_running=True):
            return hit
    # A task ("play Believer") with no app named: only when exactly one app can do it.
    able = []
    for m in maps:
        if m in front:
            continue
        ws = _strip_app(m, words(text))
        if t := task_for(m, ws) or recipe_for(m, ws):
            if t[1]:
                able.append({"map": m, "task": t[0], "value": t[1]})
    return able[0] if len(able) == 1 else None


# -- running (Windows) --------------------------------------------------------------------


class Failed(Exception):
    pass


def _dpi(hwnd: int) -> int:
    try:
        import ctypes

        return int(ctypes.windll.user32.GetDpiForWindow(hwnd)) or 96
    except Exception:
        return 96


def _front() -> int:
    from edith.server import desktop_control as dc

    return dc._front()


def _killed(since: float) -> bool:
    from edith.server import kill_switch

    return kill_switch.fired_since(since)


def locate(ctrl: dict[str, Any], hwnd: int) -> tuple[tuple[int, int], str]:
    """Where the control is now, and how it was found (see the module notes)."""
    import uiautomation as auto

    from edith.neural_learner import replay, signature, zones
    from edith.server import screen_sight

    box = screen_sight.window_rect(hwnd)
    if box is None:
        raise Failed("the app's window isn't visible")
    scale = _dpi(hwnd) / max(1, int(ctrl.get("dpi", 96)))
    p = point_of(ctrl, box, scale)
    uia = ctrl.get("uia") or {}
    strong = strong_identity(uia)
    kind = ctrl.get("kind", "button")
    with auto.UIAutomationInitializerInThread():
        if kind == "item" and uia.get("ct"):
            win = auto.ControlFromHandle(hwnd)
            area = zones.zone_box(ctrl.get("zone", ""), box)
            if win is not None and (
                pt := replay.find_first_of_kind(win, {"uia": uia}, area, 0.6)
            ):
                return pt, "first of its kind"
        if strong:
            c = auto.ControlFromPoint(*p)
            for _ in range(3):
                if c is None:
                    break
                try:
                    if signature.uia_score(uia, signature.uia(c)) >= 0.55:
                        return p, "its place"
                    c = c.GetParentControl()
                except Exception:
                    break
    if ctrl.get("vis") and kind != "item":  # a result's picture is the old song's
        w, h = box[2] - box[0], box[3] - box[1]
        half_w, half_h = max(110, int(w * 0.12)), max(90, int(h * 0.1))
        near = (
            max(box[0], p[0] - half_w),
            max(box[1], p[1] - half_h),
            min(box[2], p[0] + half_w),
            min(box[3], p[1] + half_h),
        )
        try:
            if pt := replay.find_visual(ctrl, near):
                return pt, "its picture"
        except Exception:
            log.debug("picture search failed", exc_info=True)
    if strong:
        with auto.UIAutomationInitializerInThread():
            win = auto.ControlFromHandle(hwnd)
            if win is not None and (pt := replay.find_uia(win, {"uia": uia}, box, 0.8)):
                return pt, "its name"
    return p, "its taught place"


def _grab(pt: tuple[int, int], hwnd: int):
    from PIL import ImageGrab

    return ImageGrab.grab(
        bbox=(pt[0] - 90, pt[1] - 30, pt[0] + 90, pt[1] + 30), all_screens=True
    )


def settle(
    pt: tuple[int, int], hwnd: int, before, since: float, limit: float = SETTLE_S
) -> None:
    """After typing a search, until the place of the next click has changed and stopped
    changing (the results are in): at most *limit* seconds, and 1.5 s if it never
    changes (the same results as before)."""
    from edith.neural_learner import signature

    start = time.monotonic()
    first = signature.dhash(before) if before is not None else None
    last, still_since = None, start
    while time.monotonic() - start < limit and not _killed(since):
        time.sleep(0.15)
        try:
            h = signature.dhash(_grab(pt, hwnd))
        except Exception:
            return
        changed = first is None or signature.hamming(h, first) > 4
        stable = last is not None and signature.hamming(h, last) <= 2
        if changed and stable:
            return
        if not stable:
            still_since = time.monotonic()
        elif not changed and time.monotonic() - still_since >= 1.5:
            return
        last = h


def ensure(m: dict[str, Any]) -> int:
    """The app's window in front (opening the app if needed); its handle."""
    from edith.neural_learner import replay

    if not replay.ensure_app(m["app"]):
        raise Failed(f"I couldn't bring {m['title']} to the front")
    return _front()


def _click(pt: tuple[int, int], n: int = 1) -> None:
    from edith.neural_learner import replay

    replay._click(pt[0], pt[1], "left", max(1, n), 0)


def _place(ctrl: dict[str, Any], hwnd: int) -> tuple[int, int] | None:
    from edith.server import screen_sight

    box = screen_sight.window_rect(hwnd)
    return (
        point_of(ctrl, box, _dpi(hwnd) / max(1, int(ctrl.get("dpi", 96))))
        if box
        else None
    )


def execute(
    m: dict[str, Any], steps: list[dict[str, Any]], values: list[str]
) -> list[str]:
    """Run steps on the app; how each control was found. Raises Failed."""
    from edith.server import desktop_control as dc

    began = time.time()
    hwnd = ensure(m)
    found: list[str] = []
    vals = list(values)
    last_kind = ""
    before: dict[
        int, Any
    ] = {}  # click step -> its place, photographed before the typing
    for i, st in enumerate(steps):
        if _killed(began):
            from edith.server import kill_switch

            raise Failed(f"stopped: {kill_switch.WHY}")
        do = st.get("do")
        typing = do in ("type", "key")
        if typing and (i == 0 or steps[i - 1].get("do") not in ("type", "key")):
            # The click after this typing waits for what it changes (results loading).
            j = next(
                (k for k in range(i + 1, len(steps)) if steps[k].get("do") == "click"),
                None,
            )
            ctrl = m["controls"].get(steps[j]["c"]) if j is not None else None
            if ctrl is not None:
                try:
                    p = _place(ctrl, hwnd)
                    before[j] = _grab(p, hwnd) if p else None
                except Exception:
                    before[j] = None
        if do == "click":
            ctrl = m["controls"].get(st["c"])
            if ctrl is None:
                raise Failed(f"I don't have the control '{st['c']}' mapped any more")
            if i in before and (p := _place(ctrl, hwnd)):
                settle(p, hwnd, before[i], began)
            pt, how = locate(ctrl, hwnd)
            _click(pt, int(st.get("n", 1)))
            found.append(f"{st['c']} by {how}")
            last_kind = ctrl.get("kind", "button")
            time.sleep(0.12)
        elif do == "type":
            value = vals.pop(0) if vals else st.get("eg", "")
            if not value:
                raise Failed(f"step {i + 1} types something, and you didn't say what")
            if last_kind == "input":
                dc.press("ctrl+a")  # replace the last search, don't add to it
                time.sleep(0.05)
            dc.type_text(value)
            last_kind = ""
            time.sleep(0.08)
        elif do == "key":
            dc.press(st["k"])
            time.sleep(0.08)
    return found


def perform(hit: dict[str, Any]) -> str:
    """Do what resolve() found. A sentence for the user."""
    m = hit["map"]
    try:
        if hit.get("open"):
            ensure(m)
            touch(m, True, "open")
            return f"Opened {m['title']}."
        if "control" in hit:
            name = hit["control"]
            execute(m, [{"do": "click", "c": name}], [])
            touch(m, True, name)
            return f"{name.capitalize()} in {m['title']}."
        name, value = hit["task"], hit.get("value", "")
        if name.startswith("*"):
            steps = recipe_steps(m, name[1:])
            label = f"{name[1:]} {value}"
        else:
            steps = m["tasks"][name]["steps"]
            label = f"{name}: {value}" if value else name
        execute(m, steps, [value] if value else [])
        touch(m, True, name)
        if name == "*play" and not any(
            s["do"] == "click" and "result" in meanings(s["c"]) for s in steps
        ):
            return f"Searched {m['title']} for {value}. Map its first result and I'll play it too."
        return f"Done: {label} in {m['title']}."
    except Failed as exc:
        touch(m, False, hit.get("control") or hit.get("task", ""))
        return f"{m['title']}: {str(exc).rstrip('.')}."
    except Exception as exc:
        log.exception("app map step failed")
        return f"{m['title']}: something went wrong ({exc})."


def _running_apps() -> set[str]:
    import ctypes
    import ctypes.wintypes as w

    import psutil

    u32 = ctypes.windll.user32
    pids: set[int] = set()

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def each(hwnd: int, _lp: int) -> bool:
        if u32.IsWindowVisible(hwnd) and u32.GetWindowTextLengthW(hwnd):
            pid = w.DWORD()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            pids.add(pid.value)
        return True

    u32.EnumWindows(each, 0)
    out = set()
    for pid in pids:
        try:
            out.add(psutil.Process(pid).name().lower())
        except psutil.Error:
            pass
    return out


def _front_app() -> str:
    from edith.neural_learner.recorder import Targets

    try:
        return Targets.app_of(Targets._top(_front())).lower()
    except Exception:
        return ""


def direct(command: str) -> str | None:
    """Do the command on a taught app straight away, or None to leave it to the brain."""
    maps = load_all()
    if not maps:
        return None
    try:
        running = _running_apps()
    except Exception:
        running = set()
    hit = resolve(command, maps, _front_app(), running)
    if hit is None:
        return None
    log.warning(
        "app map: %r -> %s", command[:80], {k: v for k, v in hit.items() if k != "map"}
    )
    return perform(hit)


# -- for the brain ------------------------------------------------------------------------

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
        "app_control",
        "Click a control the user mapped in one of their apps (see 'Mapped apps' in your context), "
        "e.g. app 'inzx', control 'next'. Fast and exact; prefer it over clicking by hand.",
        {"app": _S, "control": _S},
        ["app", "control"],
    ),
    _fn(
        "app_task",
        "Run a task the user taught in one of their mapped apps, e.g. app 'inzx', task 'play song', "
        "value 'Believer' (what to type where they typed while teaching).",
        {"app": _S, "task": _S, "value": _S},
        ["app", "task"],
    ),
    _fn(
        "list_app_maps", "List the apps the user mapped, with their controls and tasks."
    ),
    _fn(
        "forget_app_control",
        "Forget a mapped control or task in an app (or the whole app's map when 'name' is empty).",
        {"app": _S, "name": _S},
        ["app"],
    ),
]
NAMES = {t["function"]["name"] for t in TOOLS}


def _find_map(app: str) -> dict[str, Any] | None:
    a = norm(app).removesuffix(".exe")
    for m in load_all():
        if a and (
            a in m.get("aliases", [])
            or a == m["app"].removesuffix(".exe")
            or a in norm(m["title"])
        ):
            return m
    return None


def run(name: str, args: dict[str, Any], said: str) -> Any:
    """The brain's tools."""
    if name == "list_app_maps":
        maps = load_all()
        if not maps:
            return "No apps mapped yet. Say: learn the Inzx app (any app), then name its controls."
        return [
            {
                "app": m["title"],
                "controls": sorted(k for k in m["controls"] if not k.startswith("~")),
                "tasks": sorted(m["tasks"]),
            }
            for m in maps
        ]
    m = _find_map(str(args.get("app", "")))
    if m is None:
        return f"I haven't mapped an app called {args.get('app')!r}."
    if name == "app_control":
        c = control_for(m, str(args.get("control", "")))
        if c is None:
            return f"{m['title']} has no control like {args.get('control')!r}. Mapped: {', '.join(sorted(k for k in m['controls'] if not k.startswith('~')))}."
        return perform({"map": m, "control": c})
    if name == "app_task":
        task = norm(str(args.get("task", "")))
        names = {norm(k): k for k in m["tasks"]}
        if task in names:
            return perform(
                {"map": m, "task": names[task], "value": str(args.get("value", ""))}
            )
        verb = task.split()[0] if task else ""
        if verb in ("play", "search", "find") and any(
            "search" in meanings(c) for c in m["controls"]
        ):
            return perform(
                {"map": m, "task": f"*{verb}", "value": str(args.get("value", ""))}
            )
        return f"{m['title']} has no task {args.get('task')!r}. Taught: {', '.join(sorted(m['tasks'])) or 'none'}."
    if name == "forget_app_control":
        what = norm(str(args.get("name", "")))
        if not what:
            remove(m["app"])
            return f"Forgot everything I mapped in {m['title']}."
        for bucket in ("controls", "tasks"):
            for k in list(m[bucket]):
                if norm(k) == what:
                    del m[bucket][k]
                    save(m)
                    return f"Forgot {k} in {m['title']}."
        return f"{m['title']} has nothing mapped as {args.get('name')!r}."
    return f"Unknown tool {name}"


def hint(command: str) -> str:
    """One line for the brain: the mapped apps, their controls and tasks."""
    maps = load_all()
    if not maps:
        return ""
    parts = []
    for m in maps[:6]:
        ctrls = ", ".join(
            sorted(k for k in m["controls"] if not k.startswith("~"))[:14]
        )
        tasks = ", ".join(sorted(m["tasks"])[:8])
        parts.append(
            f"{m['title']} [controls: {ctrls or 'none'}"
            + (f"; tasks: {tasks}" if tasks else "")
            + "]"
        )
    return (
        " Mapped apps (the user taught these controls by hand; use app_control / app_task for them, "
        "they are exact): " + "; ".join(parts) + "."
    )
