"""The learned skills, as tools for EDITH's brain.

A skill is a *part* of a task: the brain chains run_skill with its other tools
(open the app, type, read the screen...) to do the whole thing. On every command
the brain also gets a one-line hint of the skills that look relevant.
"""

from __future__ import annotations

from typing import Any

from edith.neural_learner import index

_S = {"type": "string"}


def _fn(name: str, desc: str, props: dict | None = None, required: list[str] | None = None) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {"type": "object", "properties": props or {}, "required": required or []},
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
    _fn("list_skills", "List the skills the user taught you by demonstration, with how reliable each has been."),
    _fn("forget_skill", "Forget a taught skill the user asked you to forget.", {"name": _S}, ["name"]),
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
            {"name": e["name"], "app": e.get("app", ""), "steps": e.get("steps", 0),
             "reliability": f"{index.weight(e):.0%}", "taught_as_correction": bool(e.get("corrective"))}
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
        + (", taught as a correction" if e.get("corrective") else "") + ")"
        for _, e in hits
    ]
    return (
        " Skills the user taught you that may be steps of this request (use run_skill for those steps, "
        "with your other tools for the rest): " + "; ".join(parts) + "."
    )
