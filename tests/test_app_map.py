"""App control maps: places, storage, commands, and teaching (mapper.MapSession)."""

from __future__ import annotations

import time

import pytest

pytest.importorskip("msgpack")

from edith.neural_learner import app_map, mapper  # noqa: E402

WIN = (100, 50, 1100, 750)  # a 1000 x 700 window


def ctrl_at(x: int, y: int, box=WIN, **extra) -> dict:
    return {
        **app_map.anchor_of(x, y, box),
        "win": [box[2] - box[0], box[3] - box[1]],
        "dpi": 96,
        "uia": extra.pop("uia", {"ct": "PaneControl"}),
        **extra,
    }


def inzx(tasks: bool = True) -> dict:
    m = app_map.empty("Inzx.exe", "Inzx")
    m["controls"] = {
        "search bar": {**ctrl_at(600, 80), "kind": "input"},
        "first result": {**ctrl_at(600, 200), "kind": "item"},
        "previous": {**ctrl_at(560, 720), "kind": "button"},
        "play": {**ctrl_at(600, 720), "kind": "button"},
        "next": {**ctrl_at(640, 720), "kind": "button"},
    }
    if tasks:
        m["tasks"] = {
            "play song": {
                "name": "play song",
                "verb": "play",
                "object": "song",
                "slots": ["song"],
                "steps": [
                    {"do": "click", "c": "search bar"},
                    {"do": "type", "slot": "song", "eg": "rage of raga"},
                    {"do": "key", "k": "enter"},
                    {"do": "click", "c": "first result"},
                ],
            }
        }
    return m


# -- places ------------------------------------------------------------------------------


def test_edge_controls_keep_their_distance_to_the_edge():
    c = ctrl_at(640, 720)  # the player bar, 30 px above the bottom, in the middle
    assert c["ay"] == ["b", 30]
    assert c["ax"][0] == "f"
    maximised = (0, 0, 1920, 1040)
    x, y = app_map.point_of(c, maximised)
    assert y == 1010  # still 30 px from the bottom
    assert x == round(0.54 * 1920)


def test_corner_controls_and_dpi_scale():
    c = ctrl_at(130, 70)  # near the top-left corner
    assert c["ax"] == ["l", 30] and c["ay"] == ["t", 20]
    assert app_map.point_of(c, (0, 0, 800, 600)) == (30, 20)
    assert app_map.point_of(c, (0, 0, 800, 600), scale=1.5) == (45, 30)
    r = ctrl_at(1080, 100)  # near the right edge
    assert r["ax"] == ["r", 20]
    assert app_map.point_of(r, (0, 0, 1500, 900))[0] == 1480


def test_point_stays_inside_the_window():
    c = {"ax": ["r", 5000], "ay": ["b", -50]}
    x, y = app_map.point_of(c, (10, 10, 210, 110))
    assert 10 < x < 210 and 10 < y < 110


# -- storage -----------------------------------------------------------------------------


def test_save_load_remove(tmp_path, monkeypatch):
    monkeypatch.setattr(app_map, "folder", lambda: tmp_path)
    m = inzx()
    m["controls"]["next"]["vis"] = {"p": b"\x00webp", "h": 123, "o": b"\x01" * 64}
    p = app_map.save(m)
    assert p.read_bytes()[:4] == app_map.MAGIC
    assert p.stat().st_size < 4000
    back = app_map.load("inzx.exe")
    assert back["controls"]["next"]["vis"]["o"] == b"\x01" * 64
    assert back["tasks"]["play song"]["slots"] == ["song"]
    assert [x["app"] for x in app_map.load_all()] == ["inzx.exe"]
    back["controls"].pop("next")
    app_map.save(back)
    assert (
        "next" not in app_map.load("inzx.exe")["controls"]
    )  # the cache follows the file
    assert app_map.remove("inzx.exe")
    assert app_map.load_all() == []


# -- understanding commands --------------------------------------------------------------

RUNNING = {"inzx.exe"}


def go(cmd: str, maps=None, front: str = "inzx.exe", running=RUNNING) -> dict | None:
    hit = app_map.resolve(cmd, maps if maps is not None else [inzx()], front, running)
    if hit is None:
        return None
    return {k: v for k, v in hit.items() if k != "map"}


@pytest.mark.parametrize(
    "cmd,control",
    [
        ("next", "next"),
        ("Edith, next song", "next"),
        ("skip", "next"),
        ("skip this", "next"),
        ("click the next button", "next"),
        ("previous song", "previous"),
        ("pause", "play"),  # one toggle button: taught as play, it also pauses
        ("resume the music", "play"),
        ("play", "play"),
        ("press play in Inzx", "play"),
        ("search bar", "search bar"),
    ],
)
def test_controls_by_name_or_meaning(cmd, control):
    assert go(cmd) == {"control": control}


@pytest.mark.parametrize(
    "cmd,value",
    [
        ("play Believer in Inzx", "Believer"),
        ("play rage of raga song in inzx app", "rage of raga"),
        ("hey edith play Arijit Singh", "Arijit Singh"),
        ("please play the song Kesariya", "Kesariya"),
    ],
)
def test_task_with_the_value_to_type(cmd, value):
    assert go(cmd) == {"task": "play song", "value": value}


def test_which_app():
    # Not in front but open and used a minute ago: "next" still means its next.
    m = inzx()
    m["used"] = int(time.time()) - 60
    assert go("next", [m], front="chrome.exe") == {"control": "next"}
    # Not open: "pause" is left to the system media keys.
    assert go("pause", [m], front="chrome.exe", running=set()) is None
    # Open but not used for hours: not without its name...
    m["used"] = int(time.time()) - 5 * 3600
    assert go("next", [m], front="chrome.exe") is None
    # ...with it, yes.
    assert go("next in inzx", [m], front="chrome.exe") == {"control": "next"}
    # A task with no app named: the only app that can do it does it (and opens it).
    assert go("play Believer", [m], front="chrome.exe", running=set()) == {
        "task": "play song",
        "value": "Believer",
    }


def test_not_for_a_mapped_app():
    assert go("play Believer on YouTube") is None
    assert go("what is next?") is None
    assert go("open settings") is None
    assert go("learn the inzx app") is None
    assert go("forget next in inzx") is None
    assert go("tell me a joke") is None
    assert go("stop") is None  # EDITH's own stop, not the pause button


def test_built_in_recipe_without_a_taught_task():
    m = inzx(tasks=False)
    assert go("search Arijit Singh", [m]) == {
        "task": "*search",
        "value": "Arijit Singh",
    }
    assert go("play Believer", [m]) == {"task": "*play", "value": "Believer"}
    steps = app_map.recipe_steps(m, "play")
    assert [s["do"] for s in steps] == ["click", "type", "key", "click"]
    assert steps[-1]["c"] == "first result"
    m["controls"].pop("first result")
    assert [s["do"] for s in app_map.recipe_steps(m, "play")] == [
        "click",
        "type",
        "key",
    ]


def test_two_maps_the_named_one_wins():
    other = app_map.empty("vlc.exe", "VLC")
    other["controls"] = {"next": {**ctrl_at(700, 720), "kind": "button"}}
    hit = app_map.resolve(
        "next in vlc", [inzx(), other], "inzx.exe", {"inzx.exe", "vlc.exe"}
    )
    assert hit["map"]["app"] == "vlc.exe"


def test_tools_for_the_brain(tmp_path, monkeypatch):
    monkeypatch.setattr(app_map, "folder", lambda: tmp_path)
    app_map.save(inzx())
    listed = app_map.run("list_app_maps", {}, "")
    assert listed[0]["controls"] == [
        "first result",
        "next",
        "play",
        "previous",
        "search bar",
    ]
    assert "Inzx" in app_map.hint("next song")
    assert "no control like" in app_map.run(
        "app_control", {"app": "inzx", "control": "shuffle"}, ""
    )
    assert (
        app_map.run("forget_app_control", {"app": "inzx", "name": "previous"}, "")
        == "Forgot previous in Inzx."
    )
    assert "previous" not in app_map.load("inzx.exe")["controls"]
    assert {
        "app_control",
        "app_task",
        "list_app_maps",
        "forget_app_control",
    } == app_map.NAMES


# -- teaching ----------------------------------------------------------------------------


def click(
    s: mapper.MapSession,
    x: int,
    y: int,
    app: str = "Inzx.exe",
    t: float | None = None,
    **extra,
) -> None:
    s.on_click(
        {
            "app": app,
            "t": time.monotonic() if t is None else t,
            **ctrl_at(x, y),
            **extra,
        }
    )


@pytest.fixture
def s(tmp_path, monkeypatch):
    monkeypatch.setattr(app_map, "folder", lambda: tmp_path)
    badges: list[str] = []
    sess = mapper.MapSession("Inzx", on_badge=badges.append)
    sess.badges = badges  # type: ignore[attr-defined]
    return sess


@pytest.mark.parametrize(
    "said,name",
    [
        ("next", "next"),
        ("This is the next button.", "next"),
        ("that's the search bar", "search bar"),
        ("call it first result", "first result"),
        ("okay and this is the play/pause button", "play pause"),
        ("shuffle please", "shuffle"),
    ],
)
def test_label_of(said, name):
    assert mapper.label_of(said) == name


def test_name_then_click(s):
    assert s.on_say("next") == "Click the next."
    click(s, 640, 720)
    assert "next" in s.controls and s.controls["next"]["kind"] == "button"
    assert s.badges[-1] == "Mapped \u201cnext\u201d"
    assert s.app == "inzx.exe"


def test_click_then_name_a_moment_later(s):
    click(s, 600, 80, uia={"ct": "EditControl"})
    assert "Say or type its name" in s.badges[-1]
    assert s.on_say("search bar") == "Mapped search bar."
    assert s.controls["search bar"]["kind"] == "input"


def test_a_late_name_is_too_late(s):
    click(s, 600, 80, t=time.monotonic() - 10)
    assert s.on_say("search bar") == "Click the search bar."
    assert not s.controls


def test_other_apps_are_ignored(s):
    s.on_say("next")
    click(s, 640, 720)
    s.on_say("play")
    click(s, 300, 300, app="explorer.exe")
    assert "not mapped" in s.badges[-1]
    assert set(s.controls) == {"next"}
    assert s.pending == "play"  # still waiting for Inzx's play button


def test_clicking_a_known_control_names_it(s):
    s.on_say("next")
    click(s, 640, 720)
    click(s, 642, 718)
    assert s.badges[-1] == "That's \u201cnext\u201d"


def test_teaching_a_task_from_the_controls(s):
    s.on_say("search bar")
    click(s, 600, 80, uia={"ct": "EditControl"})
    assert s.on_say("task play song").startswith("Show me how to play song")
    click(s, 601, 81)  # the search bar again: a step that names it
    for ch in "rage of ragaa":
        s.on_key(ch=ch)
    s.on_key(ch="\b")
    s.on_key(chord="enter")
    click(s, 600, 200, uia={"ct": "ListItemControl"})  # unnamed...
    assert s.on_say("first result") == "Mapped first result."  # ...named a beat later
    out = s.on_say("done")
    assert out.startswith("Kept play song: 4 steps.") and "play <song> in Inzx" in out
    task = s.tasks["play song"]
    assert task["verb"] == "play" and task["slots"] == ["song"]
    assert task["steps"] == [
        {"do": "click", "c": "search bar"},
        {"do": "type", "slot": "song", "eg": "rage of raga"},
        {"do": "key", "k": "enter"},
        {"do": "click", "c": "first result"},
    ]
    assert s.controls["first result"]["kind"] == "item"
    m = s.compile()
    assert set(m["controls"]) == {"search bar", "first result"}
    assert "inzx" in m["aliases"]
    # The map answers the command it was taught for.
    assert (
        app_map.resolve("play Believer in Inzx", [m], "", set())["value"] == "Believer"
    )


def test_unnamed_task_steps_become_hidden_controls(s):
    s.on_say("task open library")
    click(s, 150, 300)
    s.on_say("done")
    m = s.compile()
    hidden = [k for k in m["controls"] if k.startswith("~")]
    assert hidden == ["~open library 1"]
    assert s.visible() == []
    assert app_map.control_for(m, "open library 1") is None  # never a command by itself


def test_double_click_in_a_task(s):
    s.on_say("task open album")
    t = time.monotonic()
    click(s, 500, 400, t=t)
    click(s, 501, 400, t=t + 0.2)
    assert s.task["steps"] == [{"do": "click", "c": "~open album 1", "n": 2}]


def test_undo(s):
    s.on_say("next")
    click(s, 640, 720)
    s.on_say("play")
    click(s, 600, 720)
    assert s.undo() == "Unmapped play."
    assert set(s.controls) == {"next"}
    s.on_say("task skip twice")
    click(s, 640, 720)
    click(s, 640, 720, t=time.monotonic() + 1)
    assert s.undo() == "Removed the last step."
    assert len(s.task["steps"]) == 1
    s.on_say("done")
    assert s.undo() == "Removed the task skip twice."
    assert not s.tasks
    assert s.undo() == "Unmapped next."
    assert s.undo() == "Nothing to undo."


def test_passwords_are_not_kept(s):
    s.on_say("task sign in")
    click(s, 600, 300)
    s.on_key(ch="x", secret=True)
    s.on_key(chord="enter")
    s.on_say("done")
    assert s.tasks["sign in"]["secret"] is True
    assert all(st["do"] != "type" for st in s.tasks["sign in"]["steps"])


def test_compile_merges_with_the_saved_map(s, tmp_path):
    old = inzx()
    old["controls"]["shuffle"] = {**ctrl_at(800, 720), "kind": "button"}
    app_map.save(old)
    s2 = mapper.MapSession("Inzx", app="inzx.exe")
    s2.on_say("next")
    s2.on_click({"app": "Inzx.exe", "t": time.monotonic(), **ctrl_at(650, 715)})
    m = s2.compile()
    assert set(m["controls"]) >= {"shuffle", "search bar", "next"}
    assert m["controls"]["next"]["ax"] != old["controls"]["next"]["ax"]  # re-taught
    assert "play song" in m["tasks"]


def test_status_for_the_hud(s):
    s.on_say("next")
    click(s, 640, 720)
    s.on_say("task play song")
    st = s.status()
    assert st["mode"] == "map" and st["app"] == "Inzx"
    assert st["controls"] == ["next"] and st["teaching"] == "play song"


def test_pause_stops_listening(s):
    s.paused = True
    s.on_say("next")
    click(s, 640, 720)
    assert not s.controls and s.pending is None


def test_session_commands_reach_the_mapper(s, monkeypatch):
    from edith.neural_learner import session

    monkeypatch.setattr(mapper, "SESSION", s)
    assert session.active()
    assert session.status()["mode"] == "map"
    assert session.narrate("next") == "Click the next."
    assert "mapping Inzx" in session.start("open a file")


def test_learn_app_voice_pattern():
    from edith.server import edith_brain

    pat = next(
        p
        for p, act in edith_brain._INSTANT
        if getattr(act, "__name__", "") == "_learn_app"
    )
    m = pat.fullmatch("learn the inzx app")
    assert m and m.group("app") == "inzx" and m.group("marker")
    m = pat.fullmatch("map spotify")
    assert m and m.group("app") == "spotify" and m.group("verb") == "map"
    m = pat.fullmatch("learn inzx")
    assert m and m.group("app") == "inzx" and not m.group("marker")
    for said in (
        "learn my voice",
        "learn how to play a song",
        "learn this",
        "learn to code",
    ):
        assert not pat.fullmatch(said), said


# -- what went wrong on the PC (20 Dec) ----------------------------------------------------


def _taught_on_the_pc() -> tuple[dict, dict]:
    """The Inzx and Brave maps as they were saved: no tasks, names as spoken."""
    inz = app_map.empty("inzx.exe", "INZX")
    inz["controls"] = {
        "search bar": {**ctrl_at(560, 76), "kind": "input"},
        "play and pause": {**ctrl_at(632, 698), "kind": "button"},
        "previous": {**ctrl_at(589, 702), "kind": "button"},
        "next": {**ctrl_at(667, 699), "kind": "button"},
    }
    brave = app_map.empty("brave.exe", "Brave")
    brave["controls"] = {
        "when i say click on always profile": {**ctrl_at(357, 71), "kind": "button"},
        "when i say close tabs": {**ctrl_at(577, 72), "kind": "button"},
    }
    return inz, brave


def test_open_the_app_and_play_a_song():
    inz, brave = _taught_on_the_pc()
    hit = app_map.resolve(
        "open inzx and play rage of raga", [inz, brave], "chrome.exe", set()
    )
    assert hit["map"]["app"] == "inzx.exe"
    assert (hit["task"], hit["value"]) == ("*play", "rage of raga")


@pytest.mark.parametrize(
    "cmd", ["open inzx", "Edith, open the inzx app", "launch inzx"]
)
def test_just_opening_a_mapped_app(cmd):
    inz, brave = _taught_on_the_pc()
    assert app_map.resolve(cmd, [inz, brave], "", set()) == {"map": inz, "open": True}


@pytest.mark.parametrize(
    "cmd,control",
    [
        ("close tabs", "when i say close tabs"),
        ("click on always profile", "when i say click on always profile"),
        ("always profile in brave", "when i say click on always profile"),
    ],
)
def test_names_taught_as_when_i_say(cmd, control):
    inz, brave = _taught_on_the_pc()
    hit = app_map.resolve(cmd, [inz, brave], "brave.exe", {"brave.exe"})
    assert hit and hit["control"] == control


def test_pause_finds_play_and_pause():
    inz, _ = _taught_on_the_pc()
    assert (
        app_map.resolve("pause", [inz], "inzx.exe", {"inzx.exe"})["control"]
        == "play and pause"
    )
    assert (
        app_map.resolve("resume the song", [inz], "inzx.exe", {"inzx.exe"})["control"]
        == "play and pause"
    )


def test_whatsapp_in_brave_is_not_a_brave_control():
    inz, brave = _taught_on_the_pc()
    assert (
        app_map.resolve(
            "open whatsapp in brave", [inz, brave], "brave.exe", {"brave.exe"}
        )
        is None
    )


def test_new_names_drop_when_i_say():
    assert mapper.label_of("when I say close tabs") == "close tabs"
    assert mapper.label_of("if I say always profile") == "always profile"
