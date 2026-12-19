"""WhatsApp: type into the person's chat, confirm the exact text, retype until it's
right, and send only when the user says send."""

from __future__ import annotations

import pytest

from edith.server import whatsapp as wa


class FakeWhatsApp:
    """The screen: chats by name, one message box, and what was really sent."""

    def __init__(self, chats=("Mohit -2", "Karthikeyan6912", "Amma")):
        self.chats, self.chat, self.box, self.sent, self.opened = (
            list(chats),
            "",
            "",
            [],
            0,
        )

    def open(self):
        self.opened += 1

    def open_chat(self, to):
        hit = next((c for c in self.chats if wa._person_ok(to, c)), None)
        if hit is None:
            self.chat = self.chats[
                0
            ]  # WhatsApp's first search result: the wrong person
            raise wa.Problem(
                f"the chat that opened is \u201c{self.chat}\u201d, not {to}, so I typed nothing"
            )
        self.chat = hit
        return hit

    def type(self, text):
        self.box = text

    def read(self):
        return self.box

    def chat_name(self):
        return self.chat

    def send(self):
        self.sent.append((self.chat, self.box))
        self.box = ""

    def clear(self):
        self.box = ""


@pytest.fixture
def phone(monkeypatch):
    ui = FakeWhatsApp()
    monkeypatch.setattr(wa, "UI", ui)
    monkeypatch.setattr(wa.time, "sleep", lambda _s: None)
    wa.DRAFT.clear()
    yield ui
    wa.DRAFT.clear()


# -- understanding the request ----------------------------------------------------------


@pytest.mark.parametrize(
    ("said", "to", "text"),
    [
        (
            "Edith, send a WhatsApp message to Mohit saying I'll be late",
            "Mohit",
            "I'll be late",
        ),
        (
            "send a message to mohit on whatsapp that the meeting moved to 5",
            "mohit",
            "the meeting moved to 5",
        ),
        ("hey edith whatsapp Amma: reached home safely", "Amma", "reached home safely"),
        ("tell mohit on whatsapp I am on my way", "mohit", "I am on my way"),
        (
            "message Mohit on WhatsApp saying I need to talk to you, that's all",
            "Mohit",
            "I need to talk to you, that's all",
        ),
        (
            "send whatsapp to mohit 2 - this is the test message by edith",
            "mohit 2",
            "this is the test message by edith",
        ),
        ("send a whatsapp message to karthikeyan6912", "karthikeyan6912", ""),
    ],
)
def test_parse(said, to, text):
    assert wa.parse(said) == (to, text)


@pytest.mark.parametrize(
    "said", ["send a message to mohit saying hi", "open whatsapp", "what's on youtube"]
)
def test_not_a_whatsapp_message(said):
    assert wa.parse(said) is None or wa.parse(said)[0] == ""


# -- the loop the user asked for -------------------------------------------------------------


def test_types_first_and_asks_never_sends_by_itself(phone):
    ask = wa.handle("send a WhatsApp message to Mohit saying I'll be late")
    assert phone.box == "I'll be late" and phone.sent == []
    assert ask.startswith(
        "I've typed to Mohit -2: \u201cI'll be late\u201d. Is that exactly right?"
    )


def test_wrong_text_is_retyped_and_confirmed_again_until_right_then_sent(phone):
    wa.handle("send a WhatsApp message to Mohit saying I'll be late")
    ask = wa.handle("No, it should say I'll be there at 6")
    assert phone.box == "I'll be there at 6" and "Is that exactly right?" in ask
    ask = wa.handle("make it I'll be there at 6:30, sorry")
    assert phone.box == "I'll be there at 6:30, sorry" and phone.sent == []
    assert (
        wa.handle("yes that's right")
        == "Good. Say send it when you want it sent to Mohit -2."
    )
    assert phone.sent == []  # "yes" is not "send"
    assert wa.handle("send the message") == "Sent to Mohit -2."
    assert phone.sent == [("Mohit -2", "I'll be there at 6:30, sorry")]
    assert not wa.pending()


def test_a_plain_no_asks_for_the_right_words(phone):
    wa.handle("send a WhatsApp message to Mohit saying helo")
    assert wa.handle("no") == "What should the message to Mohit -2 say instead?"
    assert wa.handle("send it").startswith(
        "Tell me the right message"
    )  # not the wrong one
    assert phone.sent == []
    assert "\u201chello, call me back\u201d" in wa.handle("hello, call me back")
    assert wa.handle("send it") == "Sent to Mohit -2." and phone.sent == [
        ("Mohit -2", "hello, call me back")
    ]


def test_no_text_yet_asks_what_to_say(phone):
    assert (
        wa.handle("send a whatsapp message to Amma")
        == "Amma's chat is open. What should the message say?"
    )
    assert "\u201creached home\u201d" in wa.handle("reached home")
    assert wa.handle("send") == "Sent to Amma."


def test_cancel_clears_the_box_and_sends_nothing(phone):
    wa.handle("send a WhatsApp message to Mohit saying I'll be late")
    assert wa.handle("cancel") == "Cancelled. Nothing was sent to Mohit -2."
    assert phone.box == "" and phone.sent == [] and not wa.pending()


def test_wrong_person_types_nothing(phone):
    out = wa.handle("send a WhatsApp message to Rahul saying hi")
    assert "not Rahul" in out and "Nothing was typed or sent" in out
    assert phone.box == "" and not wa.pending()


def test_chat_switched_before_send_is_not_sent(phone):
    wa.handle("send a WhatsApp message to Mohit saying I'll be late")
    phone.chat = "Amma"  # the user clicked another chat
    assert "didn't send" in wa.handle("send it") and phone.sent == []


def test_text_edited_in_the_box_is_read_back_before_sending(phone):
    wa.handle("send a WhatsApp message to Mohit saying I'll be late")
    phone.box = "I'll be late lol"  # changed by hand
    out = wa.handle("send it")
    assert (
        "\u201cI'll be late lol\u201d" in out
        and "not sent yet" in out
        and phone.sent == []
    )
    assert wa.handle("send it") == "Sent to Mohit -2."


def test_other_commands_pass_through_while_a_draft_waits(phone):
    wa.handle("send a WhatsApp message to Mohit saying I'll be late")
    assert wa.handle("what's the weather in Chennai") is None
    assert wa.pending()  # the draft still waits for send


def test_drafts_expire(phone, monkeypatch):
    wa.handle("send a WhatsApp message to Mohit saying I'll be late")
    wa.DRAFT["at"] -= wa.TTL_S + 1
    assert wa.handle("send it") is None and phone.sent == []


def test_model_tool_types_but_never_sends(phone):
    out = wa.run("whatsapp_message", {"to": "Mohit", "text": "on my way"}, "")
    assert "Is that exactly right?" in out and phone.sent == []


# -- the brain and the voice ------------------------------------------------------------------


def test_brain_routes_whatsapp_before_the_model(phone, monkeypatch):
    pytest.importorskip("fastapi")
    from edith.server import edith_brain

    monkeypatch.setattr(edith_brain, "desktop_control_enabled", lambda: True)
    monkeypatch.setattr(
        edith_brain,
        "_chat_stream",
        lambda *a, **k: pytest.fail("the model must not run"),
    )

    def say(t):
        out = edith_brain.reply_events("w", [{"role": "user", "content": t}])
        return "".join(x for x in out if isinstance(x, str))

    assert "Is that exactly right?" in say(
        "Edith send a WhatsApp message to Mohit saying hi"
    )
    assert say("send it") == "Sent to Mohit -2." and phone.sent == [("Mohit -2", "hi")]


def test_a_question_from_edith_takes_the_answer_without_her_name(monkeypatch):
    from tests.test_wake_word_only import Stream, frames, make_ears

    ears, app, asked, said, stt = make_ears(
        monkeypatch, "Edith send a whatsapp message to mohit saying hi"
    )
    app.brain.ask = lambda text: (
        asked.append(text)
        or "I've typed to Mohit: \u201chi\u201d. Is that exactly right?"
    )
    ears._hear(Stream(), stt, frames(), 300.0, wake_word=True)
    assert app.arm_after_speech is True  # "send it" needs no "Edith"


def test_open_whatsapp_in_a_browser_is_not_a_message():
    for said in (
        "open whatsapp in brave",
        "Edith open WhatsApp on chrome",
        "open whatsapp web",
        "whatsapp on my laptop",
    ):
        assert wa.parse(said) is None, said
    assert wa.parse("whatsapp Mohit saying I'm on my way") == ("Mohit", "I'm on my way")
    assert wa.parse("message my mom on whatsapp") == ("mom", "")
