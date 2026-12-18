"""Adaptive end-of-turn: commit crisp commands fast, wait out mid-thought pauses."""

from __future__ import annotations

import re

COMMIT_MS = 450  # a finished-sounding command is sent after this much silence
HOLD_MS = 1350  # the longest EDITH waits when the sentence sounds unfinished

# Endings that mean "I'm not done": fillers, joining words, a dangling comma.
_UNFINISHED = re.compile(
    r"(?:\b(?:and|or|but|so|because|then|also|um+|uh+|er+|erm|hmm+|like|the|a|an|to|of|"
    r"with|for|if|when|my|your|is|are|was|in|on|at|that|which|maybe|actually)"
    r"|[,;:]|\.\.\.|…|-)\s*$",
    re.I,
)


def mid_thought(text: str) -> bool:
    """True when the words so far end like the speaker is still going."""
    text = text.strip()
    return not text or bool(_UNFINISHED.search(text))


def decide(text: str, silence_ms: float) -> str:
    """'commit' to end the turn now, or 'wait' for more speech."""
    if silence_ms < COMMIT_MS:
        return "wait"
    if silence_ms >= HOLD_MS:
        return "commit"
    return "wait" if mid_thought(text) else "commit"
