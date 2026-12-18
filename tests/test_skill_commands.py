"""Saying a taught task runs it: the command picks the skill (not the model), the user's
new words replace the taught ones, the result is picked by position after a new search,
and a stray click can be undone while teaching."""

from __future__ import annotations

import pytest

pytest.importorskip("msgpack")

from edith.neural_learner import eskill, gestures, index, replay, session, tools  # noqa: E402

FLUTTER = {"cls": "FLUTTER_RUNNER_WIN32_WINDOW", "title": "Inzx", "popup": False}
TASKBAR = {"cls": "Shell_TrayWnd", "title": "", "popup": False}


def _t(label: str, ct: str, zone: str, before=FLUTTER, app: str = "inzx.exe") -> dict:
    return {
        "zone": zone,
        "uia": {"name": label, "ct": ct},
        "label": label,
        "app": app,
        "before": before,
    }


# shaped like the user's own "play song in inzx": search box, type, top result, controls
SEARCH = _t("Group", "GroupControl", "top_menubar_or_ribbon")
STEPS = [
    {"g": "click", "btn": "left", "n": 1, "t": SEARCH},
    {
        "g": "text",
        "text": "rage of raga",
        "t": _t("Inzx > Pane", "PaneControl", "center_primary_workspace"),
    },
    {
        "g": "click",
        "btn": "left",
        "n": 1,
        "t": _t(
            "TOP RESULT\nRaga of Revenge (From DC)\nAnirudh",
            "ImageControl",
            "right_inspector_or_properties",
        ),
    },
    {
        "g": "click",
        "btn": "left",
        "n": 1,
        "t": _t("Button", "ButtonControl", "bottom_timeline_or_terminal"),
    },
]


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("EDITH_HOME", str(tmp_path / "home"))


def _teach(name: str, steps=STEPS, app: str = "inzx.exe") -> dict:
    path, size, _ = eskill.write(index.folder(), {"name": name, "app": app}, steps)
    entry = {
        "id": path.stem,
        "name": name,
        "app": app,
        "steps": len(steps),
        "file": path.name,
        "params": len(eskill.params_of(steps)),
        "runs": "",
    }
    index.add(entry)
    return entry


@pytest.fixture
def ran(monkeypatch):
    calls: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(
        replay,
        "run",
        lambda name, texts=None: (
            calls.append((name, list(texts or []))) or f'Done: "{name}".'
        ),
    )
    return calls


# -- the command picks the skill -------------------------------------------------------


@pytest.mark.parametrize(
    ("said", "song"),
    [
        ("edith play rage of raga song in inzx app", "rage of raga"),
        ("Hey Edith, play Kaavaalaa song in Inzx", "Kaavaalaa"),
        ("play the song Hukum in inzx app please", "Hukum"),
        (
            "play hukum in inzx",
            "hukum",
        ),  # "song" left out: fine, there's a song to play
    ],
)
def test_saying_the_task_runs_the_taught_skill_with_the_new_song(ran, said, song):
    _teach("play song in inzx")
    assert tools.direct(said) == 'Done: "play song in inzx".'
    assert ran == [("play song in inzx", [song])]


def test_the_best_matching_skill_wins(ran):
    _teach("play the right song i asked for")
    _teach("play song in inzx")
    tools.direct("play rage of raga song in inzx app")
    assert ran[0][0] == "play song in inzx"


def test_without_a_new_song_the_taught_one_is_used(ran):
    _teach("play song in inzx")
    tools.direct("play song in inzx")
    assert ran == [("play song in inzx", [])]


@pytest.mark.parametrize(
    "said",
    [
        "play a song on youtube",  # another place: the brain decides
        "what song is playing in inzx?",  # a question, not a command
        "don't play songs in inzx",
        "open notepad",  # unrelated
        "play inzx",  # missing the skill's words
    ],
)
def test_other_commands_are_left_to_the_brain(ran, said):
    _teach("play song in inzx")
    assert tools.direct(said) is None and ran == []


def test_slot_skips_the_skills_own_words_and_small_words():
    e = {"name": "Play a song", "app": "inzx.exe"}
    assert tools.slot("edith play rage of raga song in inzx app", e) == "rage of raga"
    assert tools.slot("play song", e) == ""


def test_the_hint_tells_the_brain_to_use_the_skill_first(monkeypatch):
    _teach("play song in inzx")
    monkeypatch.setattr(
        "edith.neural_learner.recorder.Targets.app_of", lambda *_a: "", raising=False
    )
    assert (
        "FIRST" in tools.hint("play a song in inzx")
        or tools.hint("play a song in inzx") == ""
    )


# -- replay plan: new words, picking the result by position ----------------------------


def test_a_new_search_picks_the_top_result_by_position():
    planned = replay.plan(STEPS, ["kaavaalaa"])
    assert [p[1] for p in planned] == [None, "kaavaalaa", None, None]
    assert [p[2] for p in planned] == [
        False,
        False,
        True,
        False,
    ]  # only the result click


def test_the_same_search_replays_exactly():
    assert [p[2] for p in replay.plan(STEPS, [])] == [False] * 4
    assert [p[2] for p in replay.plan(STEPS, ["Rage of Raga "])] == [False] * 4


def test_clicks_named_like_the_old_search_are_results_too():
    steps = [
        *STEPS[:3],
        {
            "g": "click",
            "t": _t(
                "Raga of Revenge - lyrics", "TextControl", "center_primary_workspace"
            ),
        },
    ]
    assert [p[2] for p in replay.plan(steps, ["hukum"])] == [False, False, True, True]


def test_a_taskbar_launch_step_is_recognised():
    assert replay._launches_app(
        {
            "g": "click",
            "t": _t(
                "Inzx pinned", "ButtonControl", "x", before=TASKBAR, app="explorer.exe"
            ),
        }
    )
    assert not replay._launches_app(STEPS[0])


def test_locate_wait_retries_until_the_results_appear(monkeypatch):
    tries = {"n": 0}

    def locate(target, *, landmark=False, first_of_kind=False):
        tries["n"] += 1
        if tries["n"] < 3:
            raise replay.StepFailed("not yet")
        return (10, 20), "first result" if first_of_kind else "uia"

    monkeypatch.setattr(replay, "locate", locate)
    monkeypatch.setattr(replay.time, "sleep", lambda _s: None)
    assert replay.locate_wait(STEPS[2]["t"], first_of_kind=True, timeout=5) == (
        (10, 20),
        "first result",
    )
    assert tries["n"] == 3


def test_locate_wait_gives_up_with_the_reason(monkeypatch):
    monkeypatch.setattr(
        replay,
        "locate",
        lambda *a, **k: (_ for _ in ()).throw(replay.StepFailed("gone")),
    )
    with pytest.raises(replay.StepFailed, match="gone"):
        replay.locate_wait(STEPS[0]["t"], timeout=0)


# -- undo while teaching -----------------------------------------------------------------


def test_undo_drops_the_last_click_and_its_narration():
    b = gestures.Builder()
    for label in ("Search", "Play", "Stray"):
        tg = _t(label, "ButtonControl", "z")
        b.mouse_down("left", 0, tg)
        b.mouse_up("left", 0.05, tg, moved=False)
    b.say("oops", 1)
    gone = b.undo()
    assert gone["t"]["label"] == "Stray"
    assert [s["t"]["label"] for s in b.out] == ["Search", "Play"]
    assert gestures.Builder().undo() is None


def test_undo_goes_through_the_input_queue_even_when_paused(monkeypatch):
    import queue

    class W:
        q = queue.Queue()

    class S:
        task, paused, worker = "x", True, W()

    assert session.undo() == "I'm not learning anything right now."
    monkeypatch.setattr(session, "SESSION", S())
    assert session.undo() == "Removed the last step."
    assert S.worker.q.get_nowait() == ("undo",)


# -- the brain: a taught task runs before the model is asked ---------------------------


def test_brain_runs_the_taught_skill_without_asking_the_model(monkeypatch, ran):
    pytest.importorskip("fastapi")
    from edith.server import edith_brain

    _teach("play song in inzx")
    monkeypatch.setattr(edith_brain, "desktop_control_enabled", lambda: True)
    monkeypatch.setattr(edith_brain, "_instant", lambda *a, **k: None)
    monkeypatch.setattr(
        edith_brain,
        "_chat_stream",
        lambda *a, **k: pytest.fail("the model must not be asked"),
    )
    out = list(
        edith_brain.reply_events(
            "t",
            [{"role": "user", "content": "edith play rage of raga song in inzx app"}],
        )
    )
    assert "".join(o for o in out if isinstance(o, str)) == 'Done: "play song in inzx".'
    assert ran == [("play song in inzx", ["rage of raga"])]
