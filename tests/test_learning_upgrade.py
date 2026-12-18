"""The learning-mode upgrade: voice narration in the skill, the pooled ESK2 format, the
frame that hugs the app being taught, and the HUD's Learn button."""

from __future__ import annotations

import time
import zlib

import pytest

pytest.importorskip("msgpack")
pytest.importorskip("PIL")
pytest.importorskip("cv2")

import msgpack  # noqa: E402

from edith.neural_learner import eskill, gestures, index, session, zones  # noqa: E402
from tests.test_neural_learner import target  # noqa: E402


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("EDITH_HOME", str(tmp_path / "home"))


def _session(n_steps: int, n_controls: int, narrate_every: int = 0) -> list[dict]:
    """A user working among a few controls, as real sessions do, optionally talking."""
    b = gestures.Builder()
    tg = [target(f"Ctl{i}", zones.ZONES[i % 5], seed=i) for i in range(n_controls)]
    for i in range(n_steps):
        c = tg[(i * 7) % n_controls]
        b.mouse_down("left", i, c)
        b.mouse_up("left", i + 0.05, c, moved=False)
        if narrate_every and i % narrate_every == 0:
            b.say(f"now step {i}", i + 0.5)
    return b.finish()


# -- voice --------------------------------------------------------------------------


def test_narration_lands_in_order_between_hand_steps():
    b = gestures.Builder()
    a, c = target("Sketch", seed=1), target("Extrude", seed=2)
    b.mouse_down("left", 0, a)
    b.mouse_up("left", 0.05, a, moved=False)
    b.char("1", 0.5, c)
    b.say("  now   pick the extrude tool  ", 1.0)  # flushes the typed text first
    b.mouse_down("left", 2, c)
    b.mouse_up("left", 2.05, c, moved=False)
    steps = b.finish()
    assert [s["g"] for s in steps] == ["click", "text", "say", "click"]
    assert steps[2] == {"g": "say", "text": "now pick the extrude tool"}
    # the typed step keeps its readiness: what the next hand step started from
    assert steps[1]["after"] == steps[3]["t"]["before"]


def test_narration_waits_while_a_button_is_held_and_ignores_blank():
    b = gestures.Builder()
    tg = target("Handle", seed=3)
    b.mouse_down("left", 0, tg)
    assert b.say("dragging this", 0.2) is None
    assert b.say("   ", 0.3) is None


# -- ESK2: each distinct target stored once ---------------------------------------


def test_pooled_format_round_trips_to_the_same_steps():
    steps = _session(60, 8, narrate_every=10)
    data = eskill.compile_skill({"name": "export pdf", "app": "App.exe"}, steps)
    assert data.startswith(b"ESK2")
    back = eskill.load(data)
    assert "pool" not in back
    assert back["steps"] == msgpack.unpackb(
        msgpack.packb(steps, use_bin_type=True), raw=False
    )


def test_long_sessions_stay_small_and_fast():
    """400 steps over 20 controls: ESK1 was ~580 KB (zlib can't see repeats more than
    32 KB apart); pooled it stays as small as a short session, at zlib speed."""
    steps = _session(400, 20)
    t0 = time.perf_counter()
    data = eskill.compile_skill({"name": "long", "app": "App.exe"}, steps)
    compile_ms = (time.perf_counter() - t0) * 1000
    t0 = time.perf_counter()
    eskill.load(data)
    load_ms = (time.perf_counter() - t0) * 1000
    v1 = eskill.MAGIC_V1 + zlib.compress(
        msgpack.packb({"v": 1, "steps": steps}, use_bin_type=True), 6
    )
    assert len(data) < 60_000, len(data)
    assert len(data) * 8 < len(v1), (len(data), len(v1))
    assert compile_ms < 50 and load_ms < 20, (compile_ms, load_ms)


def test_old_esk1_files_still_load():
    steps = _session(5, 3)
    v1 = eskill.MAGIC_V1 + zlib.compress(
        msgpack.packb({"v": 1, "name": "old", "steps": steps}, use_bin_type=True), 6
    )
    back = eskill.load(v1)
    assert back["name"] == "old" and back["steps"][0]["t"]["uia"]["name"].startswith(
        "Ctl"
    )


def test_coordinates_are_still_refused_before_pooling():
    with pytest.raises(eskill.CoordinateError):
        eskill.compile_skill(
            {"name": "bad"}, [{"g": "click", "t": {"zone": "z", "x": 1, "y": 2}}]
        )


# -- narration helps find the skill ---------------------------------------------------


def test_narrated_words_raise_a_skills_match():
    base = {"app": "Excel.exe", "steps": 4, "file": "x.eskill", "runs": "1111"}
    index.add({**base, "id": "a", "name": "export report"})
    index.add(
        {
            **base,
            "id": "b",
            "name": "export report",
            "said": "save it as a pdf to the shared drive",
        }
    )
    hits = index.match("export report as pdf")
    assert [e["id"] for _, e in hits][:2] == ["b", "a"]


# -- session glue (no Windows needed) -------------------------------------------------


class _Worker:
    def __init__(self):
        self.q = []

    def push(self, ev):
        self.q.append(ev)


class _Fake:
    def __init__(self):
        self.task, self.paused, self.started = "export pdf", False, time.time()
        self.worker, self.builder = _Worker(), gestures.Builder()


def test_narrate_queues_speech_and_status_reports_the_session(monkeypatch):
    assert session.status() == {"on": False}
    assert session.narrate("hello") == ""
    fake = _Fake()
    monkeypatch.setattr(session, "SESSION", fake)
    assert session.narrate("now open the File menu") == "Noted."
    assert fake.worker.q[0][:2] == ("say", "now open the File menu")
    assert session.status() == {
        "on": True,
        "task": "export pdf",
        "state": "rec",
        "steps": 0,
    }
    fake.paused = True
    assert "Paused" in session.narrate("ignored")
    assert len(fake.worker.q) == 1


# -- the brain: while teaching, speech is narration, never a command ------------------


def test_speech_while_learning_is_recorded_not_acted_on(monkeypatch):
    pytest.importorskip("fastapi")
    from edith.server import edith_brain

    fake = _Fake()
    monkeypatch.setattr(session, "SESSION", fake)
    monkeypatch.setattr(edith_brain, "_instant", lambda *a, **k: None)
    monkeypatch.setattr(
        edith_brain,
        "_chat_stream",
        lambda *a, **k: pytest.fail("the model must not run"),
    )
    out = list(
        edith_brain.reply_events(
            "t", [{"role": "user", "content": "now click export and close the window"}]
        )
    )
    assert "".join(o for o in out if isinstance(o, str)) == "Noted."
    assert (
        fake.worker.q and fake.worker.q[0][1] == "now click export and close the window"
    )


def test_learn_route_and_events_report_status(monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from edith.server import edith_brain

    app = FastAPI()
    app.include_router(edith_brain.edith_router)
    client = TestClient(app, base_url="http://127.0.0.1")
    monkeypatch.setattr(edith_brain, "desktop_control_enabled", lambda: True)
    started: list[str] = []
    monkeypatch.setattr(
        session,
        "start",
        lambda task, *a, **k: started.append(task) or f'Learning "{task}".',
    )
    r = client.post(
        "/v1/edith/learn", params={"action": "start", "task": "export the report"}
    )
    assert r.status_code == 200 and started == ["export the report"]
    assert r.json()["say"] == 'Learning "export the report".'
    assert (
        client.post("/v1/edith/learn", params={"action": "explode"}).status_code == 400
    )
    monkeypatch.setattr(session, "SESSION", _Fake())
    assert (
        client.get("/v1/edith/events", params={"client": "desktop"}).json()["learn"][
            "on"
        ]
        is True
    )


# -- the frame hugs the app's exact edges ---------------------------------------------


def test_frame_and_dock_follow_the_app_edges():
    pytest.importorskip("tkinter")
    from edith.neural_learner import recorder_hud as hud

    mon = (0, 0, 1920, 1040)  # work area above the taskbar
    (x, y, fw, fh), (dx, dy) = hud.place((300, 200, 1300, 900), mon)
    assert (x, y, fw, fh) == (294, 194, 1012, 712)  # app + 6 px margin on every side
    assert (
        dy + hud.DOCK_H <= 200 - hud.MARGIN
    )  # the dock sits above the app, never over it
    assert dx + hud.DOCK_W // 2 == 800  # centred on the app
    # the user resizes the app: the frame follows the new edges
    (x2, y2, fw2, fh2), _ = hud.place((300, 200, 900, 600), mon)
    assert (fw2, fh2) == (612, 412)
    # maximised: no room above, so the dock drops just inside the top edge; frame clipped
    (x3, y3, fw3, fh3), (dx3, dy3) = hud.place((0, 0, 1920, 1040), mon)
    assert (x3, y3, fw3, fh3) == (0, 0, 1920, 1040) and dy3 == hud.DOCK_GAP
    # near the right edge, the dock stays on screen
    _, (dx4, _) = hud.place((1700, 300, 1920, 700), mon)
    assert dx4 + hud.DOCK_W <= 1920
