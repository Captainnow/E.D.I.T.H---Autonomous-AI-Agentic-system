"""Focus session: commands stay on the window the user is working in until they open
something else, say they're done, or close it."""

from __future__ import annotations

import types

import pytest

from edith.server import focus_session as fs

WINDOWS = {
    101: ("Vira Vira song - YouTube - Microsoft Edge", "msedge"),
    202: ("Spotify", "spotify"),
    303: ("Bengaluru - Wikipedia - Microsoft Edge", "msedge"),
    404: ("OpenJarvis EDITH API connection - Claude", "claude"),
}


@pytest.fixture
def dc(monkeypatch):
    alive = set(WINDOWS)
    stub = types.SimpleNamespace(
        PIN={"hwnd": 0},
        LAST={"hwnd": 0},
        _BROWSERS={"msedge", "chrome"},
        _user32=types.SimpleNamespace(IsWindow=lambda h: h in alive),
        focused=[],
        window_info=lambda h: WINDOWS.get(h, ("", "")) if h in alive else ("", ""),
        app_window=lambda app: 202 if "spotify" in app.lower() else None,
        switch_to_tab=lambda site: True,
        _front=lambda: 404,  # the Claude app in front: never "the tab"
        _windows=lambda exes: [303, 101],  # the user's browser windows, newest first
    )
    stub.focus = lambda h: stub.focused.append(h) or True
    stub.alive = alive
    monkeypatch.setattr(fs, "_dc", lambda: stub)
    fs.clear()
    yield stub
    fs.clear()


@pytest.mark.parametrize(
    "said",
    [
        "open the first video",
        "play the second one",
        "full screen",
        "open comments",
        "search vira vira song",
        "pause it",
        "scroll down",
        "go to the next song",
        "like this video",
    ],
)
def test_commands_stay_on_the_window(dc, said):
    fs.set_focus("browser", 101, site="youtube.com", title=WINDOWS[101][0])
    assert fs.intent(said) == "stay"


@pytest.mark.parametrize(
    "said",
    [
        "open Spotify",
        "go to github.com",
        "open calculator",
        "launch notepad",
        "open gmail",
        "switch to file explorer",
        "open a new tab",
    ],
)
def test_opening_something_else_switches(dc, said):
    fs.set_focus("browser", 101, site="youtube.com", title=WINDOWS[101][0])
    assert fs.intent(said) == "switch"


def test_naming_the_focused_site_stays(dc):
    fs.set_focus("browser", 101, site="youtube.com", title=WINDOWS[101][0])
    assert fs.intent("open youtube") == "stay"


@pytest.mark.parametrize(
    "said", ["I'm done with this tab", "new task", "leave it", "let go of it"]
)
def test_release(dc, said):
    assert fs.intent(said) == "release"


def test_acting_in_a_window_focuses_and_pins_it(dc):
    dc.LAST["hwnd"] = 101
    fs.after_tool("desktop_click", {"id": 3}, "Clicked “Reels”; the page changed.")
    assert fs.active() and fs.STATE["hwnd"] == 101
    what = fs.engage("play the second one")
    assert what and "YouTube" in what
    assert dc.PIN["hwnd"] == 101 and dc.focused == [101]


def test_switching_unpins_and_the_new_app_takes_over(dc):
    dc.LAST["hwnd"] = 101
    fs.after_tool("desktop_click", {"id": 3}, "Clicked.")
    fs.engage("pause")
    assert fs.engage("open Spotify") is None and dc.PIN["hwnd"] == 0
    fs.after_tool("open_app", {"name": "Spotify"}, "Opened Spotify.")
    assert fs.engage("play liked songs") and dc.PIN["hwnd"] == 202


def test_opening_a_site_focuses_its_tab(dc):
    fs.after_tool(
        "open_website", {"url_or_search": "youtube.com"}, "Opened youtube.com."
    )
    assert fs.engage("play the first video") and dc.PIN["hwnd"] == 101


def test_failed_tools_do_not_move_the_focus(dc):
    fs.after_tool(
        "open_app", {"name": "Spotify"}, "I couldn't find an app called Spotify."
    )
    assert not fs.active()


def test_closing_the_tab_lets_go(dc):
    dc.LAST["hwnd"] = 101
    fs.after_tool("desktop_click", {"id": 3}, "Clicked.")
    fs.after_tool("desktop_keys", {"keys": "ctrl+w"}, "Pressed ctrl+w.")
    assert not fs.active()


def test_a_closed_window_ends_the_focus(dc):
    dc.LAST["hwnd"] = 101
    fs.after_tool("desktop_click", {"id": 3}, "Clicked.")
    dc.alive.discard(101)
    assert not fs.active() and fs.engage("pause") is None


def test_idle_focus_expires(dc, monkeypatch):
    dc.LAST["hwnd"] = 101
    fs.after_tool("desktop_click", {"id": 3}, "Clicked.")
    fs.STATE["last"] -= fs.IDLE_S + 1
    assert not fs.active()


def test_unrelated_questions_are_answered_normally(dc):
    dc.LAST["hwnd"] = 101
    fs.after_tool("desktop_click", {"id": 3}, "Clicked.")
    assert fs.engage("what's the weather in Pune?") is None
    assert fs.engage("what is this video about?")
    assert fs.active()  # the focus stays for the next command


def test_release_message(dc):
    dc.LAST["hwnd"] = 101
    fs.after_tool("desktop_click", {"id": 3}, "Clicked.")
    assert "let go of" in fs.release() and not fs.active()


def test_brain_uses_the_focus(dc, monkeypatch):
    """End to end in the brain: the focused window's controls are read and the model is
    told to stay on it; 'I'm done with this tab' lets go without calling the model."""
    from edith.server import assistant_tools
    from edith.server import edith_brain as b

    monkeypatch.setattr(b, "desktop_control_enabled", lambda: True)
    monkeypatch.setattr(b, "_instant", lambda *a, **k: None)
    monkeypatch.setattr(assistant_tools, "memory_facts", lambda: [])
    monkeypatch.setattr(assistant_tools, "is_own_echo", lambda t: False)
    ran: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        b,
        "_run_tool",
        lambda conv, name, args, said="": (
            ran.append((name, args)) or '"#1 Button Play"'
        ),
    )
    seen: list[list[dict]] = []

    def fake_stream(convo, *a, **k):
        seen.append(list(convo))
        yield "Done."
        return {"role": "assistant", "content": "Done."}

    monkeypatch.setattr(b, "_chat_stream", fake_stream)
    dc.LAST["hwnd"] = 101
    fs.after_tool("desktop_click", {"id": 3}, "Clicked.")
    out = [
        x
        for x in b.reply_events("t", [{"role": "user", "content": "the second one"}])
        if isinstance(x, str)
    ]
    assert ("desktop_elements", {"app": ""}) in ran
    notes = " ".join(m["content"] for m in seen[0] if m["role"] == "system")
    assert "FOCUS" in notes and "YouTube" in notes and dc.PIN["hwnd"] == 101
    seen.clear()
    out = [
        x
        for x in b.reply_events(
            "t", [{"role": "user", "content": "I'm done with this tab"}]
        )
        if isinstance(x, str)
    ]
    assert "let go" in "".join(out) and not seen and not fs.active()


def test_site_names():
    assert fs.site_name("en.wikipedia.org") == "wikipedia"
    assert fs.site_name("www.bbc.co.uk") == "bbc"
    assert fs.site_name("youtube.com") == "youtube"


def test_subdomain_site_finds_its_tab_not_the_front_window(dc):
    fs.after_tool(
        "open_website",
        {"url_or_search": "en.wikipedia.org/wiki/Bengaluru"},
        "Opened en.wikipedia.org.",
    )
    assert fs.engage("what is this page about?") and dc.PIN["hwnd"] == 303


def test_the_assistant_app_never_becomes_the_focus(dc):
    dc.LAST["hwnd"] = 404
    fs.after_tool("desktop_elements", {"app": ""}, "page")
    assert not fs.active()


def test_a_stray_window_does_not_steal_the_focus(dc):
    dc.LAST["hwnd"] = 101
    fs.after_tool("desktop_click", {"id": 3}, "Clicked.")
    dc.LAST["hwnd"] = 202
    fs.after_tool("desktop_elements", {"app": ""}, "page")  # unnamed: by accident
    assert fs.STATE["hwnd"] == 101
    fs.after_tool("desktop_elements", {"app": "Spotify"}, "page")  # named: a real move
    assert fs.STATE["hwnd"] == 202


def test_instant_shortcuts_hit_the_focused_window(dc, monkeypatch):
    """'scroll down' is an instant shortcut: the window must be pinned before it runs."""
    from edith.server import assistant_tools
    from edith.server import edith_brain as b

    monkeypatch.setattr(b, "desktop_control_enabled", lambda: True)
    monkeypatch.setattr(assistant_tools, "is_own_echo", lambda t: False)
    pinned_when_run = []
    monkeypatch.setattr(
        b,
        "_instant",
        lambda conv, said: pinned_when_run.append(dc.PIN["hwnd"]) or "Done.",
    )
    dc.LAST["hwnd"] = 303
    fs.after_tool("desktop_click", {"id": 3}, "Clicked.")
    out = [
        x
        for x in b.reply_events("t", [{"role": "user", "content": "scroll down"}])
        if isinstance(x, str)
    ]
    assert out == ["Done."] and pinned_when_run == [303]
