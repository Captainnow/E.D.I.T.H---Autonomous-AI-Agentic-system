"""EDITH's side of the conversation: varied, brief when you are, and never a raw table."""

from __future__ import annotations

from edith.server import talk


def chat(*turns):
    roles = ("user", "assistant")
    return [{"role": roles[i % 2], "content": t} for i, t in enumerate(turns)]


def test_a_first_message_needs_no_notes():
    assert (
        talk.turn_note(chat("tell me how the trip planning should work this week"))
        == ""
    )


def test_a_short_reply_to_her_question_is_the_answer():
    note = talk.turn_note(
        chat("book a table", "Sure. For how many people?", "four, at eight")
    )
    assert "answering your question \u201cFor how many people?\u201d" in note
    note = talk.turn_note(chat("book a table", "For how many?", "what places are open"))
    assert "answering your question" not in note  # they asked something else instead


def test_sir_is_not_in_every_reply():
    assert "leave it out" in talk.turn_note(
        chat("hi", "Evening, sir.", "how was the match")
    )
    assert "leave it out" not in talk.turn_note(
        chat(
            "hi",
            "Evening, sir.",
            "a",
            "Close one.",
            "b",
            "They won.",
            "who scored first",
        )
    )


def test_replies_begin_differently_and_do_not_all_ask():
    note = talk.turn_note(
        chat(
            "a",
            "Got it, saved. Anything else?",
            "b",
            "Got it. What's next?",
            "tell me about the arm project now",
        )
    )
    assert note.count("\u201cGot it\u201d") == 1 and "begin differently" in note
    assert "don't end this one with one" in note


def test_length_follows_theirs():
    assert "one sentence is plenty" in talk.turn_note(chat("close vlc"))
    assert "said a lot" in talk.turn_note(
        chat("so today " + "this happened and then " * 12)
    )


def test_she_knows_which_app_is_open_but_not_its_title():
    note = talk.turn_note(chat("what do you think about this part"), app="VLC")
    assert "They have VLC in front of them" in note


def test_tables_are_not_read_aloud():
    table = (
        "ProcessName MainWindowTitle\n----------- ---------------\n"
        "brave       (55) WhatsApp - Brave\nvlc         BX19RevEfilm.mp4 - VLC media player\n"
    )
    said = talk.speakable(table)
    assert (
        said
        == "brave, (55) WhatsApp - Brave; vlc, BX19RevEfilm.mp4 - VLC media player."
    )
    assert talk.speakable("42") == "42"
    assert talk.speakable("\n".join("abcdefg")) == "a; b; c; and 4 more."
    assert talk.speakable("Name Size\n---- ----\n") == "It came back empty."


def test_the_brain_gets_both(monkeypatch):
    from edith.server import app_tracker, assistant_tools, edith_brain

    asked = []

    def model(convo, *_a, **_k):
        asked.extend(convo)
        yield "Four it is."
        return {"content": "Four it is."}

    monkeypatch.setattr(edith_brain, "_chat_stream", model)
    monkeypatch.setattr(edith_brain, "_instant", lambda *a, **k: None)
    monkeypatch.setattr(edith_brain, "_prefetch", lambda *a, **k: None)
    monkeypatch.setattr(assistant_tools, "memory_facts", lambda: [])
    monkeypatch.setattr(app_tracker, "_current", "Word")
    turns = chat("plan my dinner", "Lovely, sir. For how many?", "four, at eight")
    said = "".join(edith_brain.reply_stream("talk-test", turns))
    assert said == "Four it is."
    guide = asked[0]["content"]
    assert talk.HOW_TO_TALK in guide
    assert "They have Word in front of them" in guide
    assert "answering your question \u201cFor how many?\u201d" in guide
    assert "leave it out this time" in guide


def test_her_voice_follows_the_words(monkeypatch):
    from edith import edith_voice as v

    monkeypatch.setattr(v, "RATE", "+4%")
    monkeypatch.setattr(v, "PITCH", "+0Hz")
    assert v.delivery("The file is saved.") == ("+4%", "+0Hz")
    assert v.delivery("Did it work?") == ("+4%", "+6Hz")
    fast, _ = v.delivery("You nailed it!")
    slow, low = v.delivery("Sorry, that sounds rough.")
    assert int(fast[:-1]) > 4 > int(slow[:-1]) and low == "-4Hz"
    monkeypatch.setenv("EDITH_EXPRESSIVE", "0")
    assert v.delivery("Did it work?") == ("+4%", "+0Hz")


def spoken(*pieces):
    return "".join(talk.without_stock(pieces)).strip()


def test_help_desk_lines_are_dropped_wherever_the_stream_splits_them():
    text = "Glad it helped. What\u2019s next, sir?"
    assert spoken(text) == "Glad it helped."
    assert spoken(*text) == "Glad it helped."  # one letter at a time
    assert spoken(
        "Saved. ", "Let me know if you need any", "thing else! ", "Rain later."
    ) == ("Saved.  Rain later.")


def test_real_sentences_that_start_the_same_are_kept():
    for text in (
        "What's next on your list is the report.",
        "Done. How can I help Asha with the slides?",
        "Ready when you are is a nice song.",
        "3.5 GB is free",
    ):
        assert spoken(*text) == text
    assert spoken("What's next?") == "What's next?"  # never silence


def test_status_frames_pass_through():
    frame = {"type": "effort", "level": "easy"}
    assert list(talk.without_stock([frame, "Hi. ", "What's next?"])) == [frame, "Hi. "]
