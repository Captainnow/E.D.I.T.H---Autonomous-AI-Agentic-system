"""How EDITH holds a conversation: like someone who knows you, not like a help desk.

HOW_TO_TALK goes with every reply. turn_note() adds what is true of this moment: that you
just answered her question, that she has said "sir" enough, how the last replies began.
speakable() turns raw command output into something a person would say.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import Any

HOW_TO_TALK = (
    "How you talk: this is a spoken conversation between two people who know each other well. "
    "Answer what they actually said, in your first few words. Use everyday words and contractions, "
    "and react the way a person would ('ah, that explains it', 'hm, odd') when it fits, not as "
    "decoration. Match them: a few words back to a few words, more when they open up or want "
    "something explained. When they share news, a worry or a joke, react to that before anything "
    "else. Have a real opinion: pick a side and say why, and disagree when you think they're wrong. "
    "Keep the thread: build on what was said earlier instead of starting fresh each time. "
    "If they want something done and one missing detail would change the result, ask for that one "
    "detail; otherwise do it, then say what happened in your own words. Ask one question at a time, "
    "only when you need the answer or are truly curious; most replies don't end in a question. "
    "If you can't do something or don't know, say so in a few plain words, then what you can do. "
    "Never recite your abilities, and never read out tables, file paths, codes or raw tool output: "
    "say what it means. Everything is heard, not read: no lists, headings, markdown or stage "
    "directions. Never use stock lines such as 'How can I assist', 'What's next?', 'What's on your "
    "mind?', 'Ready when you are' or 'Let me know if you need anything'. Say 'sir' now and then, "
    "the way a friend uses a name, not in every reply. "
)

_SIR = re.compile(r"\bsir\b", re.I)
_ASKS = re.compile(
    r"^\W*(who|what|when|where|why|how|which|can|could|do|does|did|is|are|will|would|should)\b",
    re.I,
)


def _opening(text: str) -> str:
    """The first few words, as far as the first pause."""
    words = re.split(r"[,.;:!?\u2014\u0964]", text.strip(), maxsplit=1)[0].split()
    return " ".join(words[:4])


def turn_note(messages: list[dict[str, Any]], app: str = "") -> str:
    """What to keep in mind for this one reply. *app*: the program in front, by name only
    (never its window title: that can hold a subject line or a document's name)."""
    texts = [
        (m.get("role"), m["content"].strip())
        for m in messages
        if isinstance(m.get("content"), str) and m["content"].strip()
    ]
    said = next((t for role, t in reversed(texts) if role == "user"), "")
    # "I am EDITH, ..." is the example the HUD sends first, not something she just said.
    hers = [
        t for role, t in texts if role == "assistant" and not t.startswith("I am EDITH")
    ][-3:]
    notes: list[str] = []
    if app:
        notes.append(
            f"They have {app} in front of them; bring it up only if it matters"
        )
    words = len(said.split())
    asked = bool(hers) and hers[-1].endswith("?")
    if asked and words <= 8 and "?" not in said and not _ASKS.match(said):
        question = re.split(r"(?<=[.!?])\s+", hers[-1])[-1][:160]
        notes.append(
            f"they are answering your question \u201c{question}\u201d, so take it as the answer and go on from there"
        )
    elif words >= 40:
        notes.append(
            "they said a lot: respond to what matters most to them, not to each point in turn"
        )
    elif 0 < words <= 4:
        notes.append("they were brief, so one sentence is plenty")
    if len(hers) >= 2 and all(t.endswith("?") for t in hers[-2:]):
        notes.append(
            "your last two replies ended in a question, so don't end this one with one"
        )
    if any(_SIR.search(t) for t in hers[-2:]):
        notes.append("you said 'sir' a moment ago, so leave it out this time")
    openings = list(dict.fromkeys(o for t in hers if (o := _opening(t))))
    if openings:
        listed = ", ".join(f"\u201c{o}\u201d" for o in openings)
        notes.append(f"you began your last replies with {listed}: begin differently")
    if not notes:
        return ""
    return " For this reply: " + "; ".join(notes) + ". Never mention these notes."


# -- help-desk lines the model adds anyway --------------------------------------------------

_STOCK = (
    "what's next",
    "what's on your mind",
    "ready when you are",
    "i'm ready when you are",
    "how can i help",
    "how can i help you",
    "how can i help you today",
    "how can i assist",
    "how can i assist you",
    "how can i assist you today",
    "let me know if you need anything",
    "let me know if you need anything else",
    "what would you like to do next",
    "what would you like to tackle first",
)


_STOCK += tuple(f"{line}, sir" for line in _STOCK)


def _low(text: str) -> str:
    return text.lower().replace("\u2019", "'").lstrip()


def _is_stock(sentence: str) -> bool:
    return _low(sentence).rstrip(".!? \n") in _STOCK


def without_stock(items: Iterable[Any]) -> Iterator[Any]:
    """The same stream without those lines. Only a sentence that is starting like one is
    held back, so nothing else is delayed; a reply that is nothing but one is kept."""
    held, starting, spoke = "", True, False
    for item in items:
        if not isinstance(item, str):
            yield item
            continue
        out = ""
        for ch in item:
            if not starting:
                out += ch
                starting = ch in ".!?\n\u0964"
                continue
            if ch.isspace() and not held:
                out += ch
                continue
            held += ch
            ended = ch in ".!?\n\u0964"
            if ended and _is_stock(held):
                if not (spoke or out.strip()):
                    out += held  # all she has said so far: better than silence
                held = ""
            elif not any(line.startswith(_low(held)) for line in _STOCK):
                out, held, starting = out + held, "", ended
        if out:
            spoke = spoke or bool(out.strip())
            yield out
    if held.strip() and not (spoke and _is_stock(held)):
        yield held


# -- raw output, said out loud -------------------------------------------------------------

_RULE = re.compile(r"^[\s\-=+|]{3,}$")  # the dashes under a table's headings
_MAX_ROWS = 3


def speakable(output: str) -> str:
    """Command output as a sentence: no headings, dashes or columns, and not all of it."""
    lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
    rule = next((i for i, ln in enumerate(lines) if _RULE.match(ln)), None)
    if rule is not None and "-" in lines[rule]:
        lines = lines[rule + 1 :]
    if len(lines) < 2 and rule is None:
        return output.strip()
    rows = [re.sub(r"\s{2,}|\t+", ", ", ln) for ln in lines if not _RULE.match(ln)]
    if not rows:
        return "It came back empty."
    text = "; ".join(rows[:_MAX_ROWS])
    more = len(rows) - _MAX_ROWS
    return text + (f"; and {more} more." if more > 0 else ".")
