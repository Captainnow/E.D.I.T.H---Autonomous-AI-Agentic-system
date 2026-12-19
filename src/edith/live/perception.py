"""The window in front, as EDITH perceives it: pruned UI elements with short refs.

Layer B of the live design (structure, on the PC): the interactive controls of the
foreground window from UI Automation (desktop_control's one-call cached read), in
reading order, each with a ref (e1, e2, ...), its type, name, and its box on a
0..1000 grid of the window. Text-only items are dropped unless nothing else is there.

Layer A (pictures) is local-only here: a tiny difference hash of the window, taken to
tell whether an action changed anything. It is compared on the PC and never sent or
kept. No hash is taken while a password box or a secrets window is in front.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

KEEP = {
    "Button",
    "SplitButton",
    "Edit",
    "ComboBox",
    "CheckBox",
    "RadioButton",
    "MenuItem",
    "MenuBarItem",
    "TabItem",
    "ListItem",
    "TreeItem",
    "DataItem",
    "Hyperlink",
    "Slider",
    "Spinner",
    "Document",
    "Heading",
}
LIMIT = 60
SECRET_TITLE = re.compile(
    r"\.env\b|\.pem\b|\.key\b|\bid_(rsa|ed25519)\b|\b(cloud-keys|credentials?|secrets?|passwords?|"
    r"api[ _-]?keys?|wallet|keepass|bitwarden|1password)\b",
    re.I,
)


@dataclass(frozen=True)
class El:
    ref: str
    type: str
    name: str
    box: tuple[int, int, int, int]  # on a 0..1000 grid of the window
    idx: int  # 1-based position in desktop_control's numbered list (desktop_click id)
    password: bool = False

    def line(self) -> str:
        return f"{self.ref} {self.type} {self.name[:70]!r}" + (
            " (password)" if self.password else ""
        )


@dataclass
class View:
    hwnd: int
    app: str
    title: str
    els: list[El] = field(default_factory=list)
    raw: list[Any] = field(
        default_factory=list
    )  # desktop_control _El list, same numbering

    @property
    def private(self) -> bool:
        return any(e.password for e in self.els) or bool(
            SECRET_TITLE.search(self.title)
        )

    @property
    def fingerprint(self) -> str:
        """Changes when the window's controls change (names, types, rough places)."""
        h = hashlib.blake2b(digest_size=12)
        h.update(self.title.encode("utf-8", "ignore"))
        for e in self.els:
            h.update(
                f"{e.type}|{e.name}|{e.box[0] // 25},{e.box[1] // 25};".encode(
                    "utf-8", "ignore"
                )
            )
        return h.hexdigest()

    def lines(self, n: int = 40) -> list[str]:
        return [e.line() for e in self.els[:n]]


def prune(raw: Iterable[Any], win: tuple[int, int, int, int]) -> list[El]:
    """desktop_control _El items (name, type, x, y, password, w, h) -> refs in reading order."""
    left, top, right, bottom = win
    w, h = max(1, right - left), max(1, bottom - top)
    seen: set[tuple[str, str, int, int]] = set()
    picked: list[tuple[int, int, Any, int]] = []
    items = list(raw)
    for i, e in enumerate(items, 1):
        if not (left <= e.x <= right and top <= e.y <= bottom):
            continue  # off this window
        kind = e.type or ""
        name = (e.name or "").strip()
        if kind not in KEEP and not (kind == "Text" and len(items) < 8):
            continue
        if not name and kind not in ("Edit", "ComboBox", "Document"):
            continue  # an unnamed button can't be referred to by voice
        key = (kind, name, e.x // 8, e.y // 8)
        if key in seen:
            continue
        seen.add(key)
        picked.append((e.y // 14, e.x, e, i))  # rows of ~14 px, then left to right
    picked.sort(key=lambda p: (p[0], p[1]))
    out = []
    for n, (_, _, e, i) in enumerate(picked[:LIMIT], 1):
        hw, hh = max(1, getattr(e, "w", 0)) // 2, max(1, getattr(e, "h", 0)) // 2
        box = (
            round((e.x - hw - left) * 1000 / w),
            round((e.y - hh - top) * 1000 / h),
            round((e.x + hw - left) * 1000 / w),
            round((e.y + hh - top) * 1000 / h),
        )
        box = tuple(min(1000, max(0, v)) for v in box)  # type: ignore[assignment]
        out.append(
            El(f"e{n}", e.type or "", (e.name or "").strip(), box, i, bool(e.password))
        )
    return out


def snapshot(fresh: bool = True) -> View | None:
    """The foreground window now (Windows). None when there is no usable window."""
    import uiautomation as auto

    from edith.neural_learner.recorder import Targets
    from edith.server import desktop_control as dc
    from edith.server import screen_sight

    with auto.UIAutomationInitializerInThread():
        win = dc._window("")
        if win is None:
            return None
        hwnd = win.NativeWindowHandle
        box = screen_sight.window_rect(hwnd)
        if box is None:
            return None
        raw = dc._snapshot(win, fresh=fresh)
        try:
            app = Targets.app_of(Targets._top(hwnd))
        except Exception:
            app = ""
        return View(hwnd, app, win.Name or "", prune(raw, box), list(raw))


def picture_hash(hwnd: int) -> int | None:
    """A 64-bit difference hash of the window (local only), or None when it's private."""
    from PIL import ImageGrab

    from edith.neural_learner import signature
    from edith.server import screen_sight

    box = screen_sight.window_rect(hwnd)
    if box is None:
        return None
    try:
        return signature.dhash(
            ImageGrab.grab(bbox=box, all_screens=True).resize((256, 160))
        )
    except Exception:
        return None
