"""skills_index.json: every learned skill in a few hundred bytes, read on every command.

Kept under 10 KB so looking it up costs nothing. Each entry carries its last 25
run outcomes as a string of 0/1; the weight is their success rate, and skills
you taught as a correction ("No, learn how to do this") rank higher.
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any

MAX_BYTES = 10_000
WINDOW = 25
_STOP = set(
    "a an the to how do does this that it in on of for my me please learn lets let's let us can you and with by".split()
)
_LOCK = threading.Lock()


def folder() -> Path:
    from edith.core.paths import get_config_dir

    return get_config_dir() / "neural_skills"


def path() -> Path:
    return folder() / "skills_index.json"


def tokens(text: str) -> set[str]:
    return {
        w
        for w in re.findall(r"[a-z0-9]+", text.lower())
        if w not in _STOP and len(w) > 1
    }


def load() -> list[dict[str, Any]]:
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save(entries: list[dict[str, Any]]) -> None:
    # Over the budget: drop the oldest, least reliable skills from the index (their files stay).
    while True:
        raw = json.dumps(entries, separators=(",", ":"), ensure_ascii=False)
        if len(raw.encode()) <= MAX_BYTES or len(entries) <= 1:
            break
        entries.sort(key=lambda e: (weight(e), e.get("ts", 0)))
        entries.pop(0)
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(raw, encoding="utf-8")
    tmp.replace(p)


def add(entry: dict[str, Any]) -> None:
    with _LOCK:
        entries = [e for e in load() if e.get("id") != entry["id"]]
        entries.append(entry)
        _save(entries)


def remove(skill_id: str) -> bool:
    with _LOCK:
        entries = load()
        keep = [e for e in entries if e.get("id") != skill_id]
        if len(keep) == len(entries):
            return False
        _save(keep)
        return True


def weight(e: dict[str, Any]) -> float:
    runs = e.get("runs", "")
    base = runs.count("1") / len(runs) if runs else 0.6
    return min(1.0, base + (0.25 if e.get("corrective") else 0.0))


def record_run(skill_id: str, ok: bool) -> None:
    with _LOCK:
        entries = load()
        for e in entries:
            if e.get("id") == skill_id:
                e["runs"] = (e.get("runs", "") + ("1" if ok else "0"))[-WINDOW:]
                e["last"] = int(time.time())
        _save(entries)


def match(
    command: str, app: str = "", k: int = 3, floor: float = 0.34
) -> list[tuple[float, dict[str, Any]]]:
    """Skills that may be a step of *command*, best first."""
    want = tokens(command)
    if not want:
        return []
    out = []
    for e in load():
        have = tokens(e.get("name", ""))
        if not have:
            continue
        common = want & have
        if not common:
            continue
        score = 0.7 * len(common) / len(have) + 0.3 * len(common) / len(want | have)
        if app and e.get("app", "").lower() == app.lower():
            score += 0.15
        if e.get("corrective") and e.get("for") and tokens(e["for"]) & want:
            score += 0.2
        if (
            said := tokens(e.get("said", "")) & want - common
        ):  # words narrated while teaching
            score += min(0.15, 0.05 * len(said))
        score *= 0.5 + 0.5 * weight(e)
        if score >= floor:
            out.append((round(score, 3), e))
    out.sort(key=lambda x: -x[0])
    return out[:k]
