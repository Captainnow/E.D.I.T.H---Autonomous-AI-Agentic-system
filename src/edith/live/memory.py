"""What EDITH just saw and did, so short references resolve.

  "click the second one"   -> the 2nd element of the last look (or of the last list
                              the user heard about, e.g. search results)
  "open that" / "close it" -> the element acted on last
  "the play button"        -> by name (and type word), best match first
  "e7" / "number 7"        -> by ref / position

Bounded: the last view, the last 20 actions and the last 12 turns; nothing on disk.
"""

from __future__ import annotations

import collections
import re
import threading
import time
from typing import Any

from edith.live.perception import El, View

ORDINALS = {
    "first": 1,
    "1st": 1,
    "second": 2,
    "2nd": 2,
    "third": 3,
    "3rd": 3,
    "fourth": 4,
    "4th": 4,
    "fifth": 5,
    "5th": 5,
    "sixth": 6,
    "6th": 6,
    "seventh": 7,
    "7th": 7,
    "eighth": 8,
    "8th": 8,
    "ninth": 9,
    "9th": 9,
    "tenth": 10,
    "10th": 10,
}
TYPE_WORDS = {
    "button": {"Button", "SplitButton"},
    "link": {"Hyperlink"},
    "tab": {"TabItem"},
    "field": {"Edit", "ComboBox", "Document"},
    "box": {"Edit", "ComboBox", "Document", "CheckBox"},
    "checkbox": {"CheckBox"},
    "menu": {"MenuItem", "MenuBarItem"},
    "item": {"ListItem", "TreeItem", "DataItem"},
    "result": {"ListItem", "TreeItem", "DataItem", "Hyperlink"},
    "option": {"RadioButton", "MenuItem", "ListItem"},
}
_THAT = {"that", "it", "this", "there", "same", "again"}
_FILL = {
    "the",
    "a",
    "an",
    "one",
    "on",
    "click",
    "press",
    "open",
    "select",
    "tap",
    "please",
    "item",
    "number",
    "no",
}


class Memory:
    def __init__(self) -> None:
        self.view: View | None = None
        self.last: El | None = None
        self.actions: collections.deque[dict[str, Any]] = collections.deque(maxlen=20)
        self.turns: collections.deque[tuple[str, str]] = collections.deque(maxlen=12)
        self.lock = threading.Lock()

    def saw(self, view: View) -> None:
        with self.lock:
            self.view = view

    def did(self, el: El | None, action: str, result: str) -> None:
        with self.lock:
            if el is not None:
                self.last = el
            self.actions.append(
                {
                    "t": time.time(),
                    "action": action,
                    "ref": el.ref if el else "",
                    "name": el.name if el else "",
                    "result": result[:160],
                }
            )

    def said(self, who: str, text: str) -> None:
        with self.lock:
            self.turns.append((who, text[:300]))

    def resolve(self, spec: str) -> El | None:
        """The element *spec* means in the last view, or None."""
        view = self.view
        if view is None or not view.els:
            return None
        s = (spec or "").strip().lower().strip(".!?\"'")
        if not s:
            return None
        if m := re.fullmatch(r"#?e?(\d{1,3})", s):  # "e7", "7", "#7"
            n = int(m.group(1))
            return next((e for e in view.els if e.ref == f"e{n}"), None)
        words = re.findall(r"[a-z0-9']+", s)
        if words and set(words) <= _THAT | _FILL and self.last is not None:
            return self._still(self.last)
        kinds: set[str] = set()
        for w in words:
            kinds |= TYPE_WORDS.get(w.rstrip("s"), set())
        pool = [e for e in view.els if not kinds or e.type in kinds] or view.els
        for w in words:  # "the second one", "third result", "last link"
            if w in ORDINALS or w == "last":
                n = len(pool) if w == "last" else ORDINALS[w]
                rest = [
                    x
                    for x in words
                    if x not in ORDINALS
                    and x != "last"
                    and x not in _FILL
                    and x.rstrip("s") not in TYPE_WORDS
                ]
                if rest:  # "the second play button": among those named like it
                    named = [e for e in pool if all(r in e.name.lower() for r in rest)]
                    pool = named or pool
                return pool[n - 1] if 1 <= n <= len(pool) else None
        name = " ".join(
            w for w in words if w not in _FILL and w.rstrip("s") not in TYPE_WORDS
        )
        if not name:
            return pool[0] if kinds and len(pool) == 1 else None
        exact = [e for e in pool if e.name.lower() == name]
        if exact:
            return exact[0]
        starts = [e for e in pool if e.name.lower().startswith(name)]
        if starts:
            return starts[0]
        has = [e for e in pool if name in e.name.lower()]
        if has:
            return has[0]
        toks = name.split()
        allw = [e for e in pool if all(t in e.name.lower() for t in toks)]
        return allw[0] if allw else None

    def _still(self, el: El) -> El | None:
        """The same control in the current view (refs are renumbered after each look)."""
        view = self.view
        if view is None:
            return None
        same = [e for e in view.els if e.type == el.type and e.name == el.name]
        if not same:
            return None
        return min(
            same, key=lambda e: abs(e.box[0] - el.box[0]) + abs(e.box[1] - el.box[1])
        )


MEMORY = Memory()
