"""One wake word per conversation, and who may interrupt EDITH.

After "Hey Edith" she stays awake: everything you say is for her, with no name in
front, until you send her to sleep ("go to sleep", "that's all") or the room has been
genuinely quiet for the awake period (live.prefs, 10 minutes by default). While awake,
only your voice counts (voice_id) and her own words echoing back are ignored.
"""

from __future__ import annotations

import re

SLEEP = re.compile(
    r"^\W*((ok(ay)?|alright|thanks|thank you|cool)[\s,.!]+)*((hey\s+)?edith[\s,.!]+)?"
    r"(go to sleep|sleep( now)?|go to standby|standby|that'?s all( for now)?|that will be all|"
    r"that'?s it for now|you can (rest|sleep|go)( now)?|stop listening|bye( bye)?|good ?bye|"
    r"good ?night|dismissed|see you( later)?|talk (to you )?later|i'?m done( for now)?)"
    r"([\s,.!]+(edith|sir|now|please|for now|thanks|thank you|bye))*\W*$",
    re.I,
)
# "stop" / "wait": stop talking and stop the task, but stay awake and listen.
STOP = re.compile(
    r"^\W*((hey\s+)?edith[\s,.!]+)?(stop|wait|hold on|enough|quiet|shut up|pause|"
    r"cancel( that)?|never ?mind|ruko|bas|chup)([\s,.!]+(it|that|please|now|edith))*\W*$",
    re.I,
)
GOING_QUIET = "Going quiet, sir. Say Hey Edith when you need me."


def is_sleep(text: str) -> bool:
    from edith.server import kill_switch

    return kill_switch.is_sleep(text)


def is_stop(text: str) -> bool:
    from edith.server import kill_switch

    return kill_switch.is_stop(text)


def interrupts(*, named: bool, awake: bool, voice_interrupt: bool, words: str) -> bool:
    """Should speech heard while EDITH talks (already checked: not her own echo) stop her?

    Her name always does. Otherwise only while awake, with voice interrupt on, and only
    real words (two or more, or a stop word): a cough or "mm" never cuts her off."""
    if named:
        return True
    if not (awake and voice_interrupt):
        return False
    w = re.findall(r"[a-z']+", (words or "").lower())
    return len(w) >= 2 or is_stop(words)
