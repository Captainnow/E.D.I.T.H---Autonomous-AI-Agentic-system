"""EDITH knows what was changed in it, and how well it is running.

- upgrades.json (next to this package) lists every change, newest last. Whoever
  changes EDITH adds an entry (self_dev does it itself when a change is applied).
- After a restart with entries it hasn't announced yet, EDITH says what's new once.
- "What's changed in you?" recites them; "How efficient are you?" answers from real
  measurements (time to first word, retries, fallbacks, tasks), not a guess.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

FILE = Path(__file__).resolve().parents[1] / "upgrades.json"
SEEN = Path.home() / ".edith" / "upgrades-seen.txt"
_LOCK = threading.Lock()

# live measurements since this start
M: dict[str, Any] = {
    "first_word_ms": deque(maxlen=30),
    "replies": 0,
    "tools": 0,
    "tasks": 0,
    "stopped": 0,
    "retries": 0,
    "fallbacks": 0,
    "no_brain": 0,
    "started": time.time(),
}


def note(key: str, value: float | None = None) -> None:
    """Count an event, or record a time-to-first-word in ms."""
    with _LOCK:
        if key == "first_word_ms" and value is not None:
            M["first_word_ms"].append(value)
            M["replies"] += 1
        elif key in M:
            M[key] += 1


def entries() -> list[dict[str, str]]:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def record(title: str, what: str, gain: str = "") -> None:
    """Add a change to the list (self_dev calls this when it applies one)."""
    with _LOCK:
        items = entries()
        items.append(
            {
                "date": time.strftime("%Y-%m-%d"),
                "title": title.strip()[:80],
                "what": what.strip()[:400],
                "gain": gain.strip()[:120],
            }
        )
        FILE.write_text(
            json.dumps(items, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
        )


def _seen() -> int:
    try:
        return int(SEEN.read_text().strip() or 0)
    except (OSError, ValueError):
        return 0


def new_entries() -> list[dict[str, str]]:
    return entries()[_seen() :]


def mark_seen() -> None:
    try:
        SEEN.parent.mkdir(exist_ok=True)
        SEEN.write_text(str(len(entries())))
    except OSError:
        pass


def recite(items: list[dict[str, str]] | None = None, limit: int = 12) -> str:
    """What changed, said aloud: titles first, one short clause each."""
    items = entries() if items is None else items
    if not items:
        return "No changes have been recorded for me yet."
    items = items[-limit:]
    lines = [
        f"{e['title']}: {e['gain'] or e['what'].split('.')[0].lower()}" for e in items
    ]
    head = f"Here {'is the change' if len(items) == 1 else f'are the {len(items)} changes'} made to me"
    return f"{head}. " + ". ".join(lines) + "."


def _n(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def efficiency() -> str:
    """How EDITH is running, from what it measured since it started."""
    with _LOCK:
        times = list(M["first_word_ms"])
        m = dict(M)
    up = time.time() - m["started"]
    if up >= 3600:
        up_s = f"{_n(int(up // 3600), 'hour')} {_n(int(up % 3600 // 60), 'minute')}"
    else:
        up_s = _n(int(up // 60), "minute") if up >= 60 else "less than a minute"
    if not times:
        return (
            f"I've been up {up_s} and haven't answered anything since starting, so I have "
            "no timings yet. Ask me something and check again."
        )
    avg = sum(times) / len(times) / 1000
    best = min(times) / 1000
    feel = "sharp" if avg < 2.5 else "steady" if avg < 5 else "a bit slow"
    out = (
        f"I feel {feel}. Over my last {_n(len(times), 'answer')} my first word came in "
        f"{avg:.1f} seconds on average, {best:.1f} at best. In {up_s} I've used "
        f"{_n(m['tools'], 'tool')} and finished {_n(m['tasks'], 'task')}"
    )
    trouble = []
    if m["retries"]:
        trouble.append(f"retried a busy provider {_n(m['retries'], 'time')}")
    if m["fallbacks"]:
        trouble.append(f"switched to my backup brain {_n(m['fallbacks'], 'time')}")
    if m["no_brain"]:
        trouble.append(f"had no brain at all {_n(m['no_brain'], 'time')}")
    out += (
        (", and I " + " and ".join(trouble) + ".")
        if trouble
        else ", with no retries or fallbacks."
    )
    if m["stopped"]:
        out += f" You stopped {_n(m['stopped'], 'task')} with Esc."
    return out


def announce_new(delay_s: float = 40.0) -> None:
    """Once after a restart: say what's new since the last announcement."""

    where = (FILE, SEEN)  # tests swap these: a stale announcement then stays quiet

    def later() -> None:
        time.sleep(delay_s)  # let the desktop app and the window come up first
        if (FILE, SEEN) != where:
            return
        items = new_entries()
        if not items:
            return
        from edith.server import assistant_tools

        assistant_tools.push_event(
            "upgrade", "I've been upgraded. " + recite(items, limit=6).split(". ", 1)[1]
        )
        mark_seen()

    threading.Thread(target=later, daemon=True, name="edith-upgrades").start()


# -- tool + instant answers ------------------------------------------------------

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "edith_upgrades",
            "description": (
                "What has been changed or upgraded in EDITH itself (its change log), and how "
                "efficiently it is running right now (measured: reply speed, retries, fallbacks, "
                "tasks). Use when the user asks what's new in you, what was changed, or how you're "
                "performing."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    }
]
NAMES = {t["function"]["name"] for t in TOOLS}

ASK_CHANGES = re.compile(
    r"\byour (latest |recent |new )?(changes|upgrades|improvements|updates|tweaks|change ?log)\b|"
    r"\b(changes?|upgrades?|improvements?|tweaks?|updates?|new)\b[^.?!]{0,30}\b(to|in|on|for|with) (you|yourself|edith)\b|"
    r"\b(changed|upgraded|improved|updated|tweaked)\b[^.?!]{0,20}\b(you|yourself|edith)\b|"
    r"\b(you|edith) (been|got|have been|has been) (changed|upgraded|improved|updated|tweaked)\b",
    re.I,
)
ASK_EFFICIENCY = re.compile(
    r"\bhow (efficient|efficiently|fast|quick|well)\b[^.?!]{0,30}\b(you|edith)\b(?! (type|run|read|draw|sing|swim)\b)|"
    r"\b(your|edith'?s) (efficiency|performance|speed)\b|\bhow (are|is) (you|edith) (performing|running)\b",
    re.I,
)


def instant(said: str) -> str | None:
    """Answer these straight from the list and the measurements (no model needed)."""
    s = said.strip()
    if ASK_CHANGES.search(s):
        text = recite()
        if ASK_EFFICIENCY.search(s):
            text += " " + efficiency()
        mark_seen()
        return text
    if ASK_EFFICIENCY.search(s):
        return efficiency()
    return None


def run(name: str, args: dict[str, Any], said: str) -> str:
    return recite() + " " + efficiency()
