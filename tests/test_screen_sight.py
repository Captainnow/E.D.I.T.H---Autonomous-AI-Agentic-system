"""EDITH's eyes: text found by OCR (forgiving speech-to-text spelling), the vision
model only as a fallback and always checked, "the second one" by reading order, and
no guessing."""

from __future__ import annotations

import pytest

pytest.importorskip("PIL")  # desktop-only dependency (``edith-desktop`` extra)

from PIL import Image  # noqa: E402

from edith.server import screen_sight as ss  # noqa: E402

W = ss.Word
LINES = [
    [W("Kollywood", 100, 200, 90, 20), W("Hits", 195, 200, 40, 20)],
    [W("Hollywood", 100, 240, 90, 20), W("Classics", 195, 240, 70, 20)],
    [
        W("Top", 100, 280, 30, 20),
        W("50", 135, 280, 20, 20),
        W("Kollywood", 160, 280, 90, 20),
    ],
    [W("Settings", 10, 10, 60, 15)],
]


@pytest.mark.parametrize(
    "said,expect",
    [
        ("kolloywood hits", "Kollywood Hits"),
        ("the kollywood hits playlist", "Kollywood Hits"),
        ("settings", "Settings"),
        ("hollywood classics", "Hollywood Classics"),
    ],
)
def test_spoken_names_find_the_text_on_screen(said, expect):
    hits = ss.find_text(LINES, said, (1000, 50))
    assert hits and hits[0].text == expect


def test_text_that_isnt_there_is_not_found():
    assert ss.find_text(LINES, "spotify premium") == []


def test_screen_coordinates_include_the_window_origin():
    hit = ss.find_text(LINES, "settings", (1000, 50))[0]
    assert (hit.x, hit.y) == (1000 + 40, 50 + 17)


@pytest.mark.parametrize(
    "text,box",
    [
        (
            '```json\n[{"box_2d": [120, 340, 160, 520], "label": "x"}]\n```',
            (0.34, 0.12, 0.52, 0.16),
        ),
        ("[]", None),
        ("NONE", None),
        ("[0, 0, 2000, 10]", None),
        ("[500, 500, 400, 600]", None),
    ],
)
def test_gemini_boxes_are_y_first_on_a_0_1000_scale(text, box):
    assert ss.parse_box(text) == box


def test_ocr_json_from_powershell():
    raw = '[{"text":"Play all","words":[{"t":"Play","x":1,"y":2,"w":3,"h":4},{"t":"all","x":5,"y":2,"w":3,"h":4}]}]'
    assert ss.parse_ocr(raw) == [[W("Play", 1, 2, 3, 4), W("all", 5, 2, 3, 4)]]
    assert ss.parse_ocr('{"text":"x","words":{"t":"x","x":0,"y":0,"w":1,"h":1}}') == [
        [W("x", 0, 0, 1, 1)]
    ]
    assert ss.parse_ocr("not json") == []
    raw_bell = (
        '[{"text":"LAPTOP \x07","words":[{"t":"LAPTOP","x":1,"y":2,"w":3,"h":4}]}]'
    )
    assert ss.parse_ocr(raw_bell) == [
        [W("LAPTOP", 1, 2, 3, 4)]
    ]  # PowerShell leaves \x07 raw


@pytest.fixture
def screen(monkeypatch):
    asked: list[str] = []
    replies: list[str] = []
    monkeypatch.setattr(
        ss,
        "ask_vision",
        lambda b64, prompt, max_tokens=300, only="": (
            asked.append(prompt) or (replies.pop(0) if replies else "")
        ),
    )
    monkeypatch.setattr(ss, "ocr", lambda img, upscale=2.0: [])
    return Image.new("RGB", (1000, 800)), asked, replies


def test_ocr_answers_first_with_no_vision_call(screen, monkeypatch):
    img, asked, _ = screen
    monkeypatch.setattr(ss, "ocr", lambda img, upscale=2.0: LINES)
    hit, others = ss.locate(img, (0, 0), "kolloywood hits")
    assert hit.how == "ocr" and hit.text == "Kollywood Hits" and not asked


def test_the_second_one_goes_by_reading_order(screen, monkeypatch):
    img, _, _ = screen
    monkeypatch.setattr(
        ss,
        "ocr",
        lambda img, upscale=2.0: [
            [W("Play", 10, 100, 30, 15)],
            [W("Play", 10, 300, 30, 15)],
        ],
    )
    assert ss.locate(img, (0, 0), "the second play")[0].y == 307
    assert ss.locate(img, (0, 0), "the last play")[0].y == 307
    hit, others = ss.locate(img, (0, 0), "play")
    assert others, "two equal matches: the caller asks which one"


def test_vision_box_is_refined_and_checked_before_it_counts(screen):
    img, asked, replies = screen
    replies += [
        '[{"box_2d": [500, 500, 520, 540], "label": "bell"}]',  # first look
        '[{"box_2d": [400, 400, 600, 600], "label": "bell"}]',  # zoomed look
        "YES",
    ]  # the check
    hit, _ = ss.locate(img, (100, 50), "the bell icon")
    assert hit is not None and hit.how == "vision"
    assert abs(hit.x - (100 + 520)) <= 3 and abs(hit.y - (50 + 408)) <= 3
    assert "crosshair" in asked[-1]


def test_a_rejected_vision_answer_is_not_used(screen):
    img, _, replies = screen
    replies += ['[{"box_2d": [500, 500, 520, 540]}]', "[]", "NO"]
    assert ss.locate(img, (0, 0), "the bell icon")[0] is None


def test_nothing_found_means_no_hit(screen):
    img, _, replies = screen
    replies += ["[]"]
    assert ss.locate(img, (0, 0), "a unicorn") == (None, [])


def test_describe_uses_cloud_vision_then_local(monkeypatch):
    monkeypatch.setattr(
        ss, "grab", lambda box=None: (Image.new("RGB", (800, 600)), (0, 0))
    )
    monkeypatch.setattr(
        ss,
        "ask_vision",
        lambda b64, prompt, max_tokens=300, only="": (
            "A YouTube page playing Vira Vira."
        ),
    )
    assert "YouTube" in ss.describe("what's on my screen?")
    monkeypatch.setenv("EDITH_SCREEN_VISION", "local")
    from edith.server import vision_mode

    monkeypatch.setattr(vision_mode, "look", lambda *a, **k: "local answer")
    assert (
        ss.describe("what's on my screen?") == "local answer"
    )  # pictures stay on the PC


def test_gemini_first_and_nvidia_only_as_a_backup(monkeypatch):
    monkeypatch.setattr(
        "edith.server.cloud_router._load_keys",
        lambda: {"GEMINI_API_KEY": "g", "NVIDIA_API_KEY": "n"},
    )
    names = [p[0] for p in ss._providers()]
    assert names[0] == "gemini" and "nvidia" in names
    assert ss._providers()[0][3] == "gemini-3.5-flash-lite"


def test_big_pictures_are_read_in_tiles_that_fit_the_ocr_limit():
    boxes = ss.tiles(1920, 1080, 2.0)
    assert len(boxes) == 2 and all(
        (r - l) * 2 <= ss.MAX_OCR_SIDE and (b - t) * 2 <= ss.MAX_OCR_SIDE
        for l, t, r, b in boxes
    )
    assert boxes[0][2] > boxes[1][0], "tiles overlap so no word is cut in half"
    assert ss.tiles(800, 600, 2.0) == [(0, 0, 800, 600)]
    covered = {
        (x, y)
        for l, t, r, b in ss.tiles(3840, 2160, 2.0)
        for x in (l, r - 1)
        for y in (t, b - 1)
    }
    assert (3839, 2159) in covered


def test_tile_results_map_back_to_the_whole_picture():
    out = 'IMG0 [{"text":"Home","words":[{"t":"Home","x":20,"y":40,"w":60,"h":20}]}]\nIMG1 []\nIMG1 {"text":"Hits","words":{"t":"Hits","x":100,"y":10,"w":40,"h":20}}'
    lines = ss.merge_tiles(out, [(0, 0, 1300, 1080), (1252, 0, 1920, 1080)], 2.0)
    assert lines == [[W("Home", 10, 20, 30, 10)], [W("Hits", 1302, 5, 20, 10)]]
