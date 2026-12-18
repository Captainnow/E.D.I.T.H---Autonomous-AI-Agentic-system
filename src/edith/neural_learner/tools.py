"""The learned skills, as tools for EDITH's brain.

A skill is a *part* of a task: the brain chains run_skill with its other tools
(open the app, type, read the screen...) to do the whole thing. On every command
the brain also gets a one-line hint of the skills that look relevant.
"""

from __future__ import annotations

import re
from typing import Any

from edith.neural_learner import index

# The command names another place to do it: leave it to the brain, not the taught skill.
_ELSEWHERE = {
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
}
_WAKE = re.compile(r"^\W*((hey|hi|ok|okay)\W+)?(edith|eddie|edyth)\b\W*", re.I)
_NOT_A_COMMAND = re.compile(
    r"^\W*(what|why|how|when|where|who|which|can you|could you tell|do you|did you|have you|is|are)\b"
    r"|\b(don'?t|do not|never|forget|stop)\b|\?\s*$",
    re.I,
)
STRONG = 0.4  # index.match score to consider; the word checks below decide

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
        "run_skill",
        "Run a skill the user taught you by demonstration, as ONE step of the task, on the window in front "
        "(open/bring forward the right app first with your other tools). Skills are parts of tasks, not whole "
        "tasks: chain them with other tools. 'texts' replaces the text the user typed while teaching, in order "
        "(e.g. a different file name or number).",
        {"name": _S, "texts": {"type": "array", "items": _S}},
        ["name"],
    ),
    _fn(
        "list_skills",
        "List the skills the user taught you by demonstration, with how reliable each has been.",
    ),
    _fn(
        "forget_skill",
        "Forget a taught skill the user asked you to forget.",
        {"name": _S},
        ["name"],
    ),
]
NAMES = {t["function"]["name"] for t in TOOLS}


def run(name: str, args: dict[str, Any], said: str) -> Any:
    if name == "run_skill":
        from edith.neural_learner import replay

        texts = [str(t) for t in args.get("texts") or []][:20]
        return replay.run(str(args.get("name", "")), texts)
    if name == "list_skills":
        entries = index.load()
        if not entries:
            return "No taught skills yet. Say: learn how to, and then the step."
        return [
            {
                "name": e["name"],
                "app": e.get("app", ""),
                "steps": e.get("steps", 0),
                "reliability": f"{index.weight(e):.0%}",
                "taught_as_correction": bool(e.get("corrective")),
            }
            for e in entries
        ]
    if name == "forget_skill":
        from edith.neural_learner import replay

        e = replay.find_skill(str(args.get("name", "")))
        if e is None:
            return "I don't have a skill by that name."
        index.remove(e["id"])
        return f'Forgot "{e["name"]}".'
    return f"Unknown tool {name}"


def _words(text: str) -> list[str]:
    return re.findall(r"[\w']+", text)


def slot(command: str, entry: dict[str, Any]) -> str:
    """The part of the command that isn't the skill's own words: what to type instead of
    what was typed while teaching. "play rage of raga song in inzx app" with the skill
    "play song in inzx" gives "rage of raga". Small words join a slot but never end it."""
    skill = index.tokens(entry.get("name", "")) | index.tokens(
        entry.get("app", "").removesuffix(".exe")
    )
    skill |= {"app", "application", "edith", "please", "now", "hey"}
    words = _words(_WAKE.sub("", command))
    best: list[str] = []
    run: list[str] = []
    for w in words + [""]:
        lw = w.lower()
        if w and lw not in skill and (lw in index._STOP or len(lw) > 1):
            run.append(w)
            continue
        while run and run[-1].lower() in index._STOP:  # don't end on "in", "of"...
            run.pop()
        while run and run[0].lower() in index._STOP:
            run.pop(0)
        if sum(x.lower() not in index._STOP for x in run) > sum(
            x.lower() not in index._STOP for x in best
        ):
            best = run
        run = []
    return " ".join(best)


def direct(command: str) -> str | None:
    """Run the taught skill this command asks for, without the model choosing it.
    None when no skill clearly is this command (the brain then works as usual)."""
    text = _WAKE.sub("", command or "").strip()
    if not text or _NOT_A_COMMAND.search(text):
        return None
    hits = index.match(text, k=1, floor=STRONG)
    if not hits:
        return None
    _, entry = hits[0]
    said = index.tokens(text)
    name = index.tokens(entry.get("name", ""))
    app = entry.get("app", "").lower().removesuffix(".exe")
    missing = name - said
    if not name or len(missing) > (1 if len(name) >= 3 else 0) or len(name & said) < 2:
        return None  # the command must say (nearly all of) the skill's words
    if (said & _ELSEWHERE) - {app}:
        return None  # "play a song on YouTube" is not the Inzx skill
    from edith.neural_learner import eskill, replay

    try:
        data = eskill.load((index.folder() / entry["file"]).read_bytes())
    except (OSError, ValueError):
        return None
    new = slot(text, entry) if data.get("params") else ""
    if missing and not new:
        return (
            None  # "play inzx": a word short and nothing new to type; let the brain ask
        )
    return replay.run(entry["name"], [new] if new else [])


def hint(command: str) -> str:
    """One line for the brain's context: skills that may be steps of this command."""
    try:
        from edith.neural_learner.recorder import Targets
        from edith.server import desktop_control as dc

        app = Targets.app_of(Targets._top(dc._front()))
    except Exception:
        app = ""
    hits = index.match(command, app)
    if not hits:
        return ""
    parts = [
        f"'{e['name']}' ({e.get('app') or 'any app'}, {e.get('steps', 0)} steps, {index.weight(e):.0%} reliable"
        + (", taught as a correction" if e.get("corrective") else "")
        + ")"
        for _, e in hits
    ]
    return (
        " Skills the user taught you that may be steps of this request. When one fits, call run_skill "
        "for it FIRST (pass the user's new words in 'texts') instead of clicking it out by hand; use "
        "your other tools only for the rest: " + "; ".join(parts) + "."
    )
