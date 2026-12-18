"""Text for the voice: strip markdown, and cut a token stream into speakable pieces."""

from __future__ import annotations

import re

_MD = [
    (re.compile(r"```[\s\S]*?(```|$)"), " "),  # code blocks are not read aloud
    (re.compile(r"`([^`]*)`"), r"\1"),
    (re.compile(r"!\[([^\]]*)\]\([^)]*\)"), r"\1"),
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),
    (re.compile(r"^\s{0,3}#{1,6}\s*", re.M), ""),
    (re.compile(r"^\s*[-*+]\s+", re.M), ""),
    (re.compile(r"^\s*\d+[.)]\s+", re.M), ""),
    (re.compile(r"^\s*>\s?", re.M), ""),
    (re.compile(r"(\*\*|__|\*|_|~~)(?=\S)(.+?)(?<=\S)\1"), r"\2"),
    (re.compile(r"<think>[\s\S]*?(</think>|$)"), " "),
    (re.compile(r"[*#>~|]"), " "),
    (re.compile(r"\s+"), " "),
]


def strip_markdown(text: str) -> str:
    for rx, rep in _MD:
        text = rx.sub(rep, text)
    return text.strip()


# A sentence ends at . ! ? … or the Hindi danda, followed by space.
_SENTENCE = re.compile(r"^([\s\S]*?[.!?…।])(\s+)")
# The very first piece may end at a clause, so the first word is heard sooner.
_CLAUSE = re.compile(r"^([\s\S]{28,}?[,;:—])(\s+)")


class SentenceStream:
    """feed() LLM deltas, get back pieces ready to speak, in order."""

    def __init__(self) -> None:
        self.pending = ""
        self.first = True

    def feed(self, delta: str) -> list[str]:
        self.pending += delta
        out: list[str] = []
        while True:
            m = _SENTENCE.match(self.pending)
            if not m and self.first:
                m = _CLAUSE.match(self.pending)
            if not m:
                return out
            piece = strip_markdown(m.group(1))
            self.pending = self.pending[m.end() :]
            if piece:
                out.append(piece)
                self.first = False

    def flush(self) -> str:
        rest, self.pending = strip_markdown(self.pending), ""
        return rest
