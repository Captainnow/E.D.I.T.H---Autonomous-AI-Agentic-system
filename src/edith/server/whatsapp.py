"""WhatsApp messages, the safe way: typed into the person's chat, read back, retyped
until the user says it's right, and sent only when the user says "send".

  "Edith, send a WhatsApp message to Mohit saying I'll be late"
      -> opens WhatsApp and Mohit's chat (checking the message box is his), types the
         text WITHOUT sending it, and asks: I've typed to Mohit: "...". Is that right?
  "No, it should say I'll be there at 6"  -> clears the box, retypes, asks again
  "Yes" / "correct"                        -> good; it still waits for "send"
  "Send it" / "send the message"           -> checks the chat and the text, then sends
  "Cancel" / "don't send it"               -> clears the box; nothing is sent

This is code, not the model: no step depends on a model deciding to stop before
sending. desktop_control also refuses Enter in a WhatsApp message box (the guard), so
the model can't send a message on its own.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any

log = logging.getLogger(__name__)

TTL_S = 600  # a draft waits this long for "send"
OPEN_S = 15.0  # WhatsApp (Web) can take a while to load
DRAFT: dict[str, Any] = {}

_WA = re.compile(r"\bwhats\s?app\b", re.I)
_WAKE = re.compile(r"^\W*((hey|hi|ok|okay)\W+)?(edith|eddie|edyth)\b\W*", re.I)
_SEP = (
    r"(?:\s*[:,\-\u2013]\s*|\s+(?:saying|that says|which says|telling (?:him|her|them)(?: that)?"
    r"|that|with the (?:message|text)|the (?:message|text)(?: is)?)\s+)"
)
_ON = r"(?:\s+(?:on|in|via|through|using|over)\s+whats\s?app)"
_NAME = r"(?P<to>[\w .'-]{1,40}?)"
_REQ = [
    re.compile(rf"\bto\s+{_NAME}(?:{_ON}{_SEP}?|{_SEP})(?P<text>.+)$", re.I),
    re.compile(rf"\btell\s+{_NAME}(?:{_ON}{_SEP}?|{_SEP})(?P<text>.+)$", re.I),
    re.compile(
        rf"\b(?:whats\s?app|message|text|ping)\s+{_NAME}(?:{_ON}{_SEP}?|{_SEP})(?P<text>.+)$",
        re.I,
    ),
]
_REQ_NO_TEXT = re.compile(
    rf"\b(?:to|whats\s?app|message|text|ping)\s+{_NAME}{_ON}?\W*$", re.I
)
_TO_PREFIX = re.compile(
    r"^(?:(?:a|an|the|my)\s+)?(?:whats\s?app\s+)?(?:message|msg|text)?\s*(?:to\s+)?",
    re.I,
)

_SEND = re.compile(
    r"^(?:(?:yes|yeah|ok|okay|good|perfect|correct)\W+)?(?:please\s+)?(?:now\s+|go ahead and\s+)?"
    r"send(?:\s+(?:it|that|this|the message|the text|the whats\s?app|it to (?:him|her|them)))*"
    r"(?:\s+(?:now|please))*\W*$",
    re.I,
)
_OK = re.compile(
    r"^(?:(?:yes|yeah|yep|yup|correct|right|perfect|good|fine|looks good|exactly"
    r"|that'?s (?:right|correct|it|perfect|fine|good)|it'?s (?:right|correct|fine|good))\W*)+"
    r"(?:sir|edith|thanks?|thank you)?\W*$",
    re.I,
)
_CANCEL = re.compile(
    r"^(?:cancel|stop|don'?t send|do not send|never ?mind|discard|forget it|delete (?:it|that|the message))\b",
    re.I,
)
_FIX = re.compile(
    r"^(?:(?:no|nope|wrong|not quite|not right|actually)\b[\s,.!]*)?"
    r"(?:(?:change|correct|fix|edit)\s+(?:it|that|the message)\s+to|make it(?: say)?|it should (?:say|be|read)"
    r"|(?:please\s+)?(?:type|write|say)|replace (?:it|that) with|instead(?: say)?"
    r"|the message (?:is|should be|should say)|i (?:said|meant|want(?: it)? to say))\s*[:,]?\s*(?P<text>.+)$",
    re.I,
)
_JUST_NO = re.compile(r"^(?:no|nope|wrong|not right|that'?s wrong|incorrect)\W*$", re.I)
_NO_THEN_TEXT = re.compile(
    r"^(?:no|nope|wrong|not quite|actually)\b[\s,.!:-]+(?P<text>\S.+)$", re.I
)


class Problem(Exception):
    """Why the step couldn't be done; nothing was sent."""


def _halt_if_killed(began: float) -> None:
    from edith.server import kill_switch

    if kill_switch.fired_since(began):
        raise Problem("you pressed the kill switch")


# -- understanding the request ---------------------------------------------------------


def _clean_text(text: str) -> str:
    text = re.sub(r"\s+", " ", text.replace("\n", " ")).strip()
    text = re.sub(
        r"\s*(?:please)?\s*(?:on|in|via) whats\s?app\W*$", "", text, flags=re.I
    )
    return text.strip(" \"'\u201c\u201d")


def _clean_to(to: str) -> str:
    to = _TO_PREFIX.sub("", to.strip())
    return re.sub(r"\s+", " ", to).strip(" .,'\"")


# What a contact's name can't be: "whatsapp in brave", "whatsapp on my phone", "the web".
_NOT_A_PERSON = re.compile(
    r"^(?:in|on|via|through|using|with|from|at|for|and|then|web)\b|\b(?:brave|chrome|edge|firefox|opera|"
    r"browser|web|desktop|app|application|pc|laptop|computer|phone|tab|window|settings)\b",
    re.I,
)


def parse(said: str) -> tuple[str, str] | None:
    """(who, text) for a WhatsApp message request, text "" if it wasn't said; else None."""
    s = _WAKE.sub("", said or "").strip()
    if not _WA.search(s):
        return None
    best: tuple[int, str, str] | None = None
    for rx in _REQ:  # the contact is named before the message: the earliest match wins
        if (m := rx.search(s)) and (best is None or m.start() < best[0]):
            best = (m.start(), m.group("to"), m.group("text"))
    if best:
        to, text = _clean_to(best[1]), _clean_text(best[2])
        if to and text and not _NOT_A_PERSON.search(to):
            return to, text
    if m := _REQ_NO_TEXT.search(s):
        to = _clean_to(m.group("to"))
        if to and not _NOT_A_PERSON.search(to):
            return to, ""
    return None


def _person_ok(to: str, chat: str) -> bool:
    """Is *chat* (as WhatsApp names it) the person the user asked for?"""
    want = re.findall(r"[a-z0-9]+", to.lower())
    have = re.findall(r"[a-z0-9]+", chat.lower())
    return bool(want) and all(
        any(h.startswith(w) or w.startswith(h) and len(h) >= 3 for h in have)
        for w in want
    )


def _same(a: str, b: str) -> bool:
    norm = lambda t: re.sub(r"\s+", " ", (t or "").strip()).lower()  # noqa: E731
    return norm(a) == norm(b)


# -- the screen: WhatsApp Web in the browser, or the WhatsApp app ---------------------------


class Desk:
    """Drives WhatsApp through desktop_control (UI Automation). Windows only."""

    SEARCH = re.compile(r"^search\b|search (?:input|or start)", re.I)
    COMPOSER = re.compile(r"^type a message", re.I)

    def __init__(self) -> None:
        self.hwnd = 0

    @staticmethod
    def _dc():
        from edith.server import desktop_control

        return desktop_control

    def _front_is_wa(self) -> bool:
        dc = self._dc()
        return "whatsapp" in dc.window_info(dc._front())[0].lower()

    def _els(self):
        dc = self._dc()
        win = dc._window("")
        if win is None:
            raise Problem("there is no window in front")
        return dc._snapshot(win, fresh=True)

    def _find(self, rx: re.Pattern[str], wait: float = 0.0):
        end, began = time.monotonic() + wait, time.time()
        while True:
            hit = next((e for e in self._els() if rx.search(e.name or "")), None)
            if hit or time.monotonic() >= end:
                return hit
            _halt_if_killed(began)
            time.sleep(0.4)

    def open(self) -> None:
        """WhatsApp in front: an open WhatsApp window or tab, else open it."""
        import uiautomation as auto

        dc = self._dc()
        with auto.UIAutomationInitializerInThread():
            if not self._front_is_wa():
                for hwnd in dc._windows({"whatsapp", *dc._BROWSERS}):
                    if "whatsapp" in dc.window_info(hwnd)[0].lower():
                        dc.focus(hwnd)
                        break
                else:
                    if not dc.switch_to_tab("web.whatsapp.com"):
                        from edith.server import launcher

                        launcher.open_anything("whatsapp", "open whatsapp")
            end, began = time.monotonic() + OPEN_S, time.time()
            while not self._front_is_wa():
                if time.monotonic() > end:
                    raise Problem("WhatsApp didn't open")
                _halt_if_killed(began)
                time.sleep(0.3)
            self.hwnd = dc._front()
            if self._find(self.SEARCH, wait=OPEN_S) is None:
                raise Problem(
                    "WhatsApp opened, but its search box didn't appear (is it signed in?)"
                )

    def open_chat(self, to: str) -> str:
        """Open *to*'s chat; return the chat's name as WhatsApp shows it."""
        import uiautomation as auto

        dc = self._dc()
        with auto.UIAutomationInitializerInThread():
            search = self._find(self.SEARCH)
            if search is None:
                raise Problem("I couldn't find WhatsApp's search box")
            dc.focus(self.hwnd)
            dc.click_at(search.x, search.y)
            time.sleep(0.2)
            dc.press("ctrl+a")
            dc.type_text(to)
            time.sleep(1.5)  # results
            dc.press("enter")
            box = self._find(self.COMPOSER, wait=5.0)
            if box is None:
                raise Problem(f"I couldn't open a chat for {to}")
            chat = re.sub(
                r"^type a message(?: to)?\s*", "", box.name, flags=re.I
            ).strip()
            if (
                not chat
            ):  # the WhatsApp app: its box doesn't name the chat; the header does
                chat = next(
                    (
                        e.name
                        for e in self._els()
                        if e.y < box.y and _person_ok(to, e.name)
                    ),
                    "",
                )
            if not _person_ok(to, chat):
                raise Problem(
                    f"the chat that opened is \u201c{chat or 'unknown'}\u201d, not {to}, so I typed nothing"
                )
            return chat

    def _box(self):
        box = self._find(self.COMPOSER, wait=2.0)
        if box is None:
            raise Problem("the message box isn't there any more")
        return box

    def type(self, text: str) -> None:
        """Replace whatever is in the message box with *text*. Never presses Enter."""
        import uiautomation as auto

        dc = self._dc()
        with auto.UIAutomationInitializerInThread():
            dc.focus(self.hwnd)
            box = self._box()
            dc.click_at(box.x, box.y)
            time.sleep(0.15)
            dc.press("ctrl+a")
            dc.press("delete")
            dc.type_text(text)

    def read(self) -> str | None:
        """What the message box holds now (None if WhatsApp doesn't say)."""
        import uiautomation as auto

        with auto.UIAutomationInitializerInThread():
            box = self._box()
            ctrl = auto.ControlFromPoint(box.x, box.y)
            for get in (
                lambda: ctrl.GetValuePattern().Value,
                lambda: ctrl.GetTextPattern().DocumentRange.GetText(-1),
            ):
                try:
                    if (v := get()) is not None:
                        return str(v).strip()
                except Exception:
                    continue
            return None

    def chat_name(self) -> str:
        import uiautomation as auto

        with auto.UIAutomationInitializerInThread():
            if not self._front_is_wa():
                return ""
            return re.sub(
                r"^type a message(?: to)?\s*", "", self._box().name, flags=re.I
            ).strip()

    def send(self) -> None:
        import uiautomation as auto

        dc = self._dc()
        with auto.UIAutomationInitializerInThread():
            began = time.time()
            dc.focus(self.hwnd)
            box = self._box()
            dc.click_at(box.x, box.y)
            time.sleep(0.15)
            _halt_if_killed(began)  # the last moment it can still be stopped
            dc.press("enter")

    def clear(self) -> None:
        self.type("")


UI: Any = None  # tests put a stand-in here


def _ui() -> Any:
    global UI
    if UI is None:
        UI = Desk()
    return UI


# -- the conversation -----------------------------------------------------------------------


def pending() -> bool:
    return bool(DRAFT) and time.time() - DRAFT.get("at", 0) < TTL_S


def _ask(prefix: str = "I've typed") -> str:
    return (
        f"{prefix} to {DRAFT['chat']}: \u201c{DRAFT['text']}\u201d. Is that exactly right? "
        "Say send it to send, or tell me the right message."
    )


def _type(text: str) -> str:
    """Type *text* into the open chat and read it back; returns the question to ask."""
    ui = _ui()
    ui.type(text)
    time.sleep(0.3)
    got = ui.read()
    if got is not None and got and not _same(got, text):
        ui.type(text)  # a dropped key: once more
        time.sleep(0.3)
        got = ui.read()
        if got is not None and got and not _same(got, text):
            DRAFT.update(text=got, at=time.time(), await_fix=False)
            return _ask("The box shows something different from what you said. It has")
    DRAFT.update(text=text, at=time.time(), await_fix=False)
    return _ask()


def start(to: str, text: str) -> str:
    """Open *to*'s chat and type *text* (not sent). Returns the question for the user."""
    if DRAFT:
        try:  # a new message: the old draft is taken out of its box
            _ui().clear()
        except Exception:
            pass
        DRAFT.clear()
    ui = _ui()
    try:
        ui.open()
        chat = ui.open_chat(to)
    except Problem as exc:
        return f"I couldn't get to {to}'s chat: {exc}. Nothing was typed or sent."
    DRAFT.update(to=to, chat=chat, text="", at=time.time())
    if not text:
        return f"{chat}'s chat is open. What should the message say?"
    try:
        return _type(text)
    except Problem as exc:
        DRAFT.clear()
        return f"I couldn't type the message: {exc}. Nothing was sent."


def _send() -> str:
    ui = _ui()
    text, chat = DRAFT.get("text", ""), DRAFT.get("chat", "")
    if not text or DRAFT.get("await_fix"):
        return f"Tell me the right message for {chat} first, then say send it."
    try:
        now_chat = ui.chat_name()
        if now_chat and not _same(now_chat, chat):
            return f"WhatsApp now shows {now_chat}'s chat, not {chat}'s, so I didn't send. Say send it once {chat}'s chat is back."
        got = ui.read()
        if got is not None and got and not _same(got, text):
            DRAFT["text"] = got
            return _ask("The box was changed. It now has") + " (not sent yet)"
        ui.send()
    except Problem as exc:
        return f"I didn't send it: {exc}."
    DRAFT.clear()
    return f"Sent to {chat}."


def handle(said: str) -> str | None:
    """EDITH's answer if this is about a WhatsApp message (a new one, or the draft); else None."""
    s = _WAKE.sub("", said or "").strip()
    if DRAFT and not pending():
        DRAFT.clear()  # stale: the box keeps the text, but EDITH won't send it now
    if pending():
        if _SEND.match(s):
            return _send()
        if _CANCEL.match(s):
            try:
                _ui().clear()
            except Exception:
                pass
            chat = DRAFT.get("chat", "them")
            DRAFT.clear()
            return f"Cancelled. Nothing was sent to {chat}."
        if _JUST_NO.match(s):
            DRAFT.update(await_fix=True, at=time.time())
            return f"What should the message to {DRAFT['chat']} say instead?"
        if (not DRAFT.get("text") or DRAFT.get("await_fix")) and s and not parse(s):
            # she asked what it should say: these words are the message
            try:
                return _type(_clean_text(s))
            except Problem as exc:
                return f"I couldn't type it: {exc}. Nothing was sent."
        if _OK.match(s):
            return f"Good. Say send it when you want it sent to {DRAFT['chat']}."
        if m := (_FIX.match(s) or _NO_THEN_TEXT.match(s)):
            try:
                return _type(_clean_text(m.group("text")))
            except Problem as exc:
                return f"I couldn't retype it: {exc}. Nothing was sent."
    if req := parse(s):
        return start(*req)
    return None


# -- for the brain's model ------------------------------------------------------------------

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "whatsapp_message",
            "description": (
                "Type a WhatsApp message into a person's chat WITHOUT sending it, then ask the user "
                "to confirm the exact text. Always use this for WhatsApp messages; it is sent only "
                "when the user says send. Never press Enter or click Send in WhatsApp yourself."
            ),
            "parameters": {
                "type": "object",
                "properties": {"to": {"type": "string"}, "text": {"type": "string"}},
                "required": ["to"],
            },
        },
    }
]
NAMES = {"whatsapp_message"}


def run(name: str, args: dict[str, Any], said: str) -> Any:
    if name == "whatsapp_message":
        return start(
            str(args.get("to", "")).strip(), _clean_text(str(args.get("text", "")))
        )
    return f"Unknown tool {name}"
