"""The keyboard is only for what the user asked.

"Good Edith, nice work" once ended up typed into the window in front, and sent. Now
typing and key presses need a request, and Enter in a chat needs the word "send".
"""

from __future__ import annotations

import re
from typing import Any

_WANTS_KEYS = re.compile(
    r"\b(type|write|enter|fill|put|paste|copy|cut|insert|search|find|look (?:for|up)|google|"
    r"reply|respond|send|message|msg|post|submit|comment|note|draft|add|edit|change|rename|"
    r"save|create|make|book|calculate|click|tap|press|hit|open|close|go (?:to|back|forward)|"
    r"scroll|play|pause|stop|resume|continue|start|run|skip|next|previous|mute|unmute|undo|"
    r"redo|refresh|reload|zoom|full ?screen|switch|select|sort|new|minimi[sz]e|maximi[sz]e|"
    r"(?:tell|ask) (?!me\b|us\b)\w+|yes|yeah|yep|ok|okay|sure|go ahead|do (?:it|that)|haan)\b"
    r"|लिख|टाइप|भेज|खोज|खोल|चला|हाँ|हां",
    re.I,
)
_WANTS_SEND = re.compile(
    r"\b(send|post|submit|reply|respond|search|find|look (?:for|up)|(?:press|hit) enter)\b|भेज|खोज",
    re.I,
)
_CHAT_WINDOW = re.compile(
    r"\b(claude|chatgpt|gemini|copilot|whatsapp|telegram|discord|slack|teams|messenger|"
    r"instagram|signal|linkedin|gmail|outlook)\b",
    re.I,
)


def unasked(name: str, args: dict[str, Any], said: str, front: str) -> str:
    """Why this typing or key press isn't something the user asked for ("" if it is)."""
    if not _WANTS_KEYS.search(said or ""):
        return (
            "Not done: the user didn't ask you to type or press anything. They are talking "
            "to you, so just answer them."
        )
    combo = str(args.get("keys", "")).lower().replace(" ", "")
    sends = name == "desktop_keys" and combo in ("enter", "return", "ctrl+enter")
    if sends and _CHAT_WINDOW.search(front) and not _WANTS_SEND.search(said):
        return (
            f"Not sent: {front[:60]} is a chat, and messages only go out when the user says "
            "'send'. Tell them what is typed and ask."
        )
    return ""
