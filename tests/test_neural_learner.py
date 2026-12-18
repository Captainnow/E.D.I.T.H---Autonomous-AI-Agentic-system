"""EDITH's neural learner: zones, signatures, gestures, the .eskill format, the index,
a save end to end, and replay (Windows parts stubbed)."""

from __future__ import annotations

import io
import random
import time

import pytest

# Desktop-only dependencies (the ``edith-desktop`` extra): skip cleanly in CI,
# which installs only ``dev`` + ``server``.
pytest.importorskip("PIL")
pytest.importorskip("cv2")
pytest.importorskip("msgpack")

from PIL import Image, ImageDraw  # noqa: E402

from edith.neural_learner import eskill, gestures, index, signature, zones  # noqa: E402


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("EDITH_HOME", str(tmp_path / "home"))


def ui_crop(seed: int) -> Image.Image:
    """A 128x128 piece of a made-up toolbar: buttons, text, edges."""
    rnd = random.Random(seed)
    img = Image.new("RGB", (128, 128), (30 + seed % 40, 34, 40))
    d = ImageDraw.Draw(img)
    for _ in range(8):
        x, y = rnd.randrange(0, 110), rnd.randrange(0, 110)
        d.rectangle(
            (x, y, x + rnd.randrange(10, 40), y + rnd.randrange(8, 20)),
            outline=(200, 210, 220),
            fill=(rnd.randrange(255), 90, 120),
        )
        d.text((x + 2, y + 2), "Extrude"[: rnd.randrange(2, 7)], fill=(240, 240, 240))
    return img


def target(name="Extrude", zone="top_menubar_or_ribbon", seed=1, cls="Qt5QWindow"):
    sig = {
        "aid": f"btn_{name}",
        "name": name,
        "ct": "ButtonControl",
        "parent": "ToolBarControl:Create",
    }
    return {
        "zone": zone,
        "uia": sig,
        "label": signature.label(sig),
        "app": "Fusion360.exe",
        "vis": signature.visual(ui_crop(seed)),
        "before": {"cls": cls, "title": "Fusion", "popup": False},
    }


# -- zones ------------------------------------------------------------------------------


def test_zones_cover_the_six_regions():
    assert zones.classify(0.5, 0.05) == "top_menubar_or_ribbon"
    assert (
        zones.classify(0.5, 0.2, ancestors=("Pane:Ribbon",)) == "top_menubar_or_ribbon"
    )
    assert zones.classify(0.1, 0.5) == "left_browser_or_tree"
    assert (
        zones.classify(0.5, 0.5, control_type="TreeItemControl")
        == "left_browser_or_tree"
    )
    assert zones.classify(0.9, 0.5) == "right_inspector_or_properties"
    assert zones.classify(0.5, 0.95) == "bottom_timeline_or_terminal"
    assert zones.classify(0.5, 0.5) == "center_primary_workspace"
    assert zones.classify(0.5, 0.5, popup=True) == "floating_modal_or_dropdown"
    assert (
        zones.badge("top_menubar_or_ribbon", "Create > Extrude", 2)
        == "[Ribbon: Create > Extrude] • 2x"
    )


# -- signatures -------------------------------------------------------------------------


def test_visual_signature_is_small_and_stable():
    vis = signature.visual(ui_crop(3))
    assert len(vis["p"]) < 4000 and len(vis["o"]) <= 32 * 32
    again = signature.dhash(ui_crop(3).resize((140, 140)))
    assert signature.hamming(vis["h"], again) <= 6
    assert signature.hamming(vis["h"], signature.dhash(ui_crop(99))) > 10


def test_uia_signature_never_keeps_a_password():
    class Ctrl:
        AutomationId, Name, ControlTypeName, ClassName, IsPassword = (
            "pw",
            "Password",
            "EditControl",
            "Edit",
            True,
        )

        def GetValuePattern(self):
            raise AssertionError("a password box's value must not be read")

        def GetParentControl(self):
            return None

    sig = signature.uia(Ctrl())
    assert sig == {"aid": "pw", "name": "Password", "ct": "EditControl", "cls": "Edit"}
    assert (
        signature.uia_score(sig, {"aid": "pw", "name": "Password", "ct": "EditControl"})
        > 0.8
    )


# -- gestures ---------------------------------------------------------------------------


def test_clicks_double_triple_quad_hold_drag_wheel_text_keys():
    b = gestures.Builder(double_click_ms=500)
    t = target()
    for k in range(5):  # five quick clicks: a 4x click, then a new single click
        b.mouse_down("left", k * 0.1, t)
        b.mouse_up("left", k * 0.1 + 0.03, t, moved=False)
    b.mouse_down("right", 2.0, t)
    b.mouse_up("right", 2.7, t, moved=False)  # a 700 ms hold
    b.mouse_down("left", 3.0, t)
    b.mouse_up("left", 3.4, target("Canvas", "center_primary_workspace", 5), moved=True)
    for k in range(3):
        b.wheel(-1, 4.0 + k * 0.1, t)
    field = target("Distance", "floating_modal_or_dropdown", 7, cls="#32770")
    for ch in "10mx\b":
        b.char(ch, 5.0, field)
    b.keys("enter", 5.5, field)
    steps = b.finish({"cls": "Qt5QWindow", "title": "Fusion", "popup": False})
    g = [(s["g"], s.get("n"), s.get("hold")) for s in steps]
    assert g == [
        ("click", 4, 0),
        ("click", 1, 0),
        ("click", 1, 700),
        ("drag", None, 400),
        ("wheel", None, None),
        ("text", None, None),
        ("keys", None, None),
    ]
    assert steps[4]["notches"] == -3 and steps[5]["text"] == "10m"
    assert (
        steps[4]["after"] == field["before"]
    )  # readiness: the dialog the next step needs
    assert all(not k.startswith("_") for s in steps for k in s)


def test_secret_typing_is_never_stored():
    b = gestures.Builder()
    t = {**target("Password"), "secret": True}
    for ch in "hunter2":
        b.char(ch, 1.0, t, secret=True)
    (step,) = b.finish()
    assert step["g"] == "text" and step["text"] == "" and step["secret"] is True


# -- the .eskill format -------------------------------------------------------------------


def _skill_steps(n=10):
    b = gestures.Builder()
    for i in range(n):
        tg = target(f"Tool{i}", zones.ZONES[i % 5], seed=i)
        b.mouse_down("left", i, tg)
        b.mouse_up("left", i + 0.05, tg, moved=False)
    b.char("2", n + 1, target("Depth", seed=50))
    b.char("5", n + 1, target("Depth", seed=50))
    return b.finish()


def test_eskill_is_small_fast_and_coordinate_free():
    steps = _skill_steps(10)
    t0 = time.perf_counter()
    data = eskill.compile_skill(
        {"name": "extrude a sketch", "app": "Fusion360.exe"}, steps
    )
    ms = (time.perf_counter() - t0) * 1000
    assert data.startswith(b"ESK2") and 15_000 <= len(data) <= 45_000, len(data)
    assert ms < 50, ms
    back = eskill.load(data)
    assert back["steps"][0]["t"]["uia"]["name"] == "Tool0" and back["params"] == [
        {"step": 10, "default": "25"}
    ]
    eskill.assert_no_coordinates(back)
    keys: set[str] = set()

    def walk(o):
        if isinstance(o, dict):
            keys.update(o)
            [walk(v) for v in o.values()]
        elif isinstance(o, list):
            [walk(v) for v in o]

    walk(back)
    assert not keys & eskill.COORD_KEYS, keys & eskill.COORD_KEYS


def test_coordinates_are_refused():
    with pytest.raises(eskill.CoordinateError):
        eskill.compile_skill(
            {"name": "bad"}, [{"g": "click", "t": {"zone": "z", "x": 100, "y": 200}}]
        )


# -- index -----------------------------------------------------------------------------


def test_index_matching_weights_and_budget():
    index.add(
        {
            "id": "extrude-a-sketch",
            "name": "extrude a sketch",
            "app": "Fusion360.exe",
            "steps": 4,
            "file": "a.eskill",
            "runs": "",
        }
    )
    index.add(
        {
            "id": "export-pdf",
            "name": "export the drawing as pdf",
            "app": "Fusion360.exe",
            "steps": 6,
            "file": "b.eskill",
            "runs": "",
            "corrective": True,
            "for": "save my drawing as a pdf",
        }
    )
    hits = index.match(
        "open fusion, extrude the sketch by 10 mm and export it as a PDF",
        "Fusion360.exe",
    )
    assert [e["id"] for _, e in hits] == ["export-pdf", "extrude-a-sketch"]
    for ok in [True] * 20 + [False] * 10:
        index.record_run("extrude-a-sketch", ok)
    e = next(e for e in index.load() if e["id"] == "extrude-a-sketch")
    assert len(e["runs"]) == 25 and index.weight(e) == pytest.approx(15 / 25)
    for i in range(80):
        index.add(
            {
                "id": f"s{i}",
                "name": f"skill number {i} with a fairly long descriptive name",
                "app": "app.exe",
                "steps": 3,
                "file": "x",
                "runs": "1",
            }
        )
    assert index.path().stat().st_size <= index.MAX_BYTES


# -- a whole session, Windows bits stubbed --------------------------------------------------


def test_learning_session_saves_an_eskill(monkeypatch):
    from edith.neural_learner import recorder, session

    class FakeHooks:
        def __init__(self, cb):
            self.cb = cb

        def start(self):
            pass

        def stop(self):
            pass

    class FakeWorker:
        def __init__(self, builder, targets, on_step):
            self.builder, self.on_step = builder, on_step
            self.paused = __import__("threading").Event()

        def start(self):
            pass

        def stop(self):
            pass

        def push(self, ev):
            pass

    class FakeTargets:
        def __init__(self, ignore):
            pass

        @staticmethod
        def _top(h):
            return h

        @staticmethod
        def window_state(h):
            return {"cls": "Qt5QWindow", "title": "Fusion", "popup": False}

    class FakeHud:
        stdin = io.StringIO()
        stdout = io.StringIO("")

        def wait(self, t=None):
            return 0

    monkeypatch.setattr(recorder, "Hooks", FakeHooks)
    monkeypatch.setattr(recorder, "Worker", FakeWorker)
    monkeypatch.setattr(recorder, "Targets", FakeTargets)
    monkeypatch.setattr(session.subprocess, "Popen", lambda *a, **k: FakeHud())
    monkeypatch.setattr(session, "_double_click_ms", lambda: 500)
    monkeypatch.setattr(
        session.ctypes,
        "windll",
        type(
            "W",
            (),
            {"user32": type("U", (), {"GetForegroundWindow": staticmethod(lambda: 1)})},
        )(),
        raising=False,
    )

    assert "Learning" in session.start("extrude a sketch")
    assert session.active() and "already learning" in session.start("other")
    s = session.SESSION
    for i, st in enumerate(_skill_steps(6)):
        s.builder.out.append(st)
    out = session.save()
    assert out.startswith('Learned "extrude a sketch": 7 steps')
    assert not session.active() and len(s.builder.out) == 0  # the buffer is freed
    (e,) = index.load()
    data = eskill.load((index.folder() / e["file"]).read_bytes())
    assert (
        data["kind"] == "part"
        and data["app"] == "Fusion360.exe"
        and len(data["steps"]) == 7
    )
    assert session.cancel() == "I'm not learning anything right now."


def test_key_chords():
    from edith.neural_learner.recorder import key_name

    assert key_name(0x53, {"ctrl"}) == "ctrl+s"
    assert key_name(0x0D, set()) == "enter"
    assert key_name(0x41, set()) is None  # plain typing
    assert key_name(0x41, {"shift"}) is None
    assert key_name(0x09, {"shift"}) == "shift+tab"


# -- replay ------------------------------------------------------------------------------


def test_replay_runs_keys_and_text_and_learns_from_the_outcome(monkeypatch):
    import sys
    import types

    from edith.neural_learner import recorder, replay

    dc = types.ModuleType("edith.server.desktop_control")  # the real one needs Windows
    monkeypatch.setitem(sys.modules, "edith.server.desktop_control", dc)
    import edith.server as server_pkg

    monkeypatch.setattr(server_pkg, "desktop_control", dc, raising=False)

    b = gestures.Builder()
    fld = target("Name", "floating_modal_or_dropdown", cls="#32770")
    b.keys("ctrl+shift+s", 0, target())
    for ch in "report":
        b.char(ch, 1, fld)
    b.keys("enter", 2, fld)
    path, _, _ = eskill.write(
        index.folder(), {"name": "save a copy", "app": "Fusion360.exe"}, b.finish()
    )
    index.add(
        {
            "id": path.stem,
            "name": "save a copy",
            "app": "Fusion360.exe",
            "steps": 3,
            "file": path.name,
            "runs": "",
        }
    )

    done = []
    monkeypatch.setattr(replay, "_front", lambda: 1)
    monkeypatch.setattr(replay, "wait_ready", lambda want, timeout=4.0: True)
    monkeypatch.setattr(recorder.Targets, "_top", staticmethod(lambda h: h))
    monkeypatch.setattr(
        recorder.Targets, "app_of", staticmethod(lambda h: "Fusion360.exe")
    )
    dc.press = lambda k: done.append(("key", k))
    dc.type_text = lambda t: done.append(("type", t))

    assert replay.run("save a copy", ["Q4 report"]) == 'Done: "save a copy", 3 steps.'
    assert done == [("key", "ctrl+shift+s"), ("type", "Q4 report"), ("key", "enter")]
    assert next(e for e in index.load() if e["name"] == "save a copy")["runs"] == "1"

    monkeypatch.setattr(
        recorder.Targets, "app_of", staticmethod(lambda h: "notepad.exe")
    )
    # Another app in front: EDITH brings the skill's app forward (or opens it) first,
    # and says so if it never comes to the front.
    asked: list[str] = []
    wl = types.ModuleType("edith.server.window_lock")
    wl.bring_forward = lambda app: asked.append(app)  # returns None: not running
    launcher = types.ModuleType("edith.server.launcher")
    launcher.open_anything = lambda target, said="": asked.append("open " + target)
    monkeypatch.setitem(sys.modules, "edith.server.window_lock", wl)
    monkeypatch.setitem(sys.modules, "edith.server.launcher", launcher)
    monkeypatch.setattr(server_pkg, "window_lock", wl, raising=False)
    monkeypatch.setattr(server_pkg, "launcher", launcher, raising=False)
    monkeypatch.setattr(replay, "APP_S", 0.05)
    assert "couldn't bring it to the front" in replay.run("save a copy")
    assert asked == ["fusion360", "open fusion360"]
    assert "haven't learned" in replay.run("bake a cake")


def test_brain_hint_lists_relevant_skills(monkeypatch):
    from edith.neural_learner import tools

    index.add(
        {
            "id": "x",
            "name": "extrude a sketch",
            "app": "Fusion360.exe",
            "steps": 4,
            "file": "x",
            "runs": "1111",
        }
    )
    monkeypatch.setattr(tools.index, "match", index.match)
    hint = tools.hint("extrude the sketch 10 mm")
    assert "'extrude a sketch'" in hint and "run_skill" in hint
    assert tools.hint("what's the weather") == ""


def test_picture_fallback_finds_a_moved_and_resized_control(monkeypatch):
    from PIL import ImageGrab

    from edith.neural_learner import replay

    crop = ui_crop(11)
    tg = {
        "vis": signature.visual(crop),
        "uia": {"name": ""},
        "zone": "top_menubar_or_ribbon",
    }
    screen = Image.new("RGB", (900, 300), (22, 24, 28))
    d = ImageDraw.Draw(screen)
    for i in range(0, 900, 37):  # other clutter
        d.rectangle((i, 200, i + 20, 230), outline=(90, 90, 90))
    screen.paste(crop.resize((112, 112)), (600, 40))  # a different place, 0.875x size
    monkeypatch.setattr(
        ImageGrab,
        "grab",
        lambda bbox=None, all_screens=False: screen.crop(
            (0, 0, bbox[2] - bbox[0], bbox[3] - bbox[1])
        ),
    )
    pt = replay.find_visual(tg, (1000, 500, 1900, 800))
    assert (
        pt is not None
        and abs(pt[0] - (1000 + 656)) <= 12
        and abs(pt[1] - (500 + 96)) <= 12
    ), pt
