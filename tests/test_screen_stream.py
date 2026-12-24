"""Tests for OpenRouter free vision models and standalone live screen streaming."""

from __future__ import annotations

import json

import httpx
import pytest

pytest.importorskip("PIL")

from PIL import Image

from edith.live.screen_stream import ScreenStream
from edith.server import edith_brain as b
from edith.server import screen_sight as ss
from edith.server import vision_mode as vm


def test_all_four_openrouter_models_wired_across_brain_vision_and_sight(monkeypatch):
    expected = {
        "nvidia/nemotron-3.5-super-vl:free",
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
        "google/gemma-4-31b-it:free",
        "openrouter/free",
    }
    assert expected.issubset(set(b.PROVIDER_META["openrouter"]["models"]))
    vm_or = {m for base, key, m in vm.CLOUD if "openrouter.ai" in base}
    assert expected.issubset(vm_or)

    monkeypatch.setattr(
        "edith.server.cloud_router._load_keys",
        lambda: {"OPENROUTER_API_KEY": "or-test"},
    )
    ss_or = {m for name, url, key, m in ss._providers() if name == "openrouter"}
    assert expected.issubset(ss_or)


def test_screen_sight_only_gemini_falls_back_when_only_openrouter_configured(
    monkeypatch,
):
    monkeypatch.setattr(
        "edith.server.cloud_router._load_keys",
        lambda: {"OPENROUTER_API_KEY": "or-test"},
    )
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    selected = ss._selected_providers("gemini")
    assert selected and all(p[0] == "openrouter" for p in selected)

    monkeypatch.setattr(
        "edith.server.cloud_router._load_keys",
        lambda: {"GEMINI_API_KEY": "gm-test", "OPENROUTER_API_KEY": "or-test"},
    )
    strict = ss._selected_providers("gemini")
    assert strict and all(p[0] == "gemini" for p in strict)


def test_openrouter_payload_omits_reasoning_effort_none():
    body = vm._payload(
        "https://openrouter.ai/api/v1",
        "google/gemma-4-31b-it:free",
        "what is this?",
        ["AAAA"],
        stream=True,
    )
    assert "reasoning_effort" not in body
    assert body["stream"] is True
    assert vm._headers("https://openrouter.ai/api/v1", "k")["X-Title"] == "E.D.I.T.H"

    nv = vm._payload(
        "https://integrate.api.nvidia.com/v1",
        "nvidia/nemotron-3.5-super-vl-120b-a12b",
        "what is this?",
        ["AAAA"],
    )
    assert nv["reasoning_effort"] == "none"


def test_screen_stream_deduplicates_static_frames_and_tracks_window_move():
    now = [0.0]

    def clock() -> float:
        return now[0]

    def sleep(dt: float) -> None:
        now[0] += dt

    seq = [
        (Image.new("RGB", (200, 120), (10, 10, 10)), (0, 0), (0, 0, 200, 120)),
        (Image.new("RGB", (200, 120), (10, 10, 10)), (0, 0), (0, 0, 200, 120)),
        (Image.new("RGB", (200, 120), (240, 240, 240)), (50, 40), (50, 40, 250, 160)),
    ]
    idx = [0]

    def grab(box):
        item = seq[min(idx[0], len(seq) - 1)]
        idx[0] += 1
        return item[0].copy(), item[1]

    def rect(hwnd):
        return seq[min(idx[0], len(seq) - 1)][2]

    with ScreenStream(
        hwnd=123,
        threshold=2.0,
        heartbeat_s=10.0,
        interval_s=0.1,
        still_s=0.3,
        grab_fn=grab,
        rect_fn=rect,
        title_fn=lambda h: "Notepad",
        clock=clock,
        sleep=sleep,
    ) as stream:
        burst = stream.capture_burst(max_duration_s=0.8)

    assert len(burst.frames) == 2  # duplicate middle frame skipped
    assert burst.window_moved is True
    assert burst.latest is not None and burst.latest.origin == (50, 40)


def test_screen_stream_refuses_secrets_window():
    called = []

    def grab(box):
        called.append(True)
        return Image.new("RGB", (100, 100)), (0, 0)

    with ScreenStream(
        hwnd=99,
        grab_fn=grab,
        rect_fn=lambda h: (0, 0, 100, 100),
        title_fn=lambda h: "Bitwarden - Passwords",
    ) as stream:
        burst = stream.capture_burst(max_duration_s=0.5)
        hit, others = stream.locate_control("Unlock")

    assert burst.private is True and burst.frames == []
    assert (hit, others) == (None, [])
    assert not called


def test_screen_stream_multi_frame_locate_maps_to_latest_origin(monkeypatch):
    now = [0.0]
    frames = [
        (Image.new("RGB", (1000, 500), (0, 0, 0)), (0, 0), (0, 0, 1000, 500)),
        (
            Image.new("RGB", (1000, 500), (200, 200, 200)),
            (100, 200),
            (100, 200, 1100, 700),
        ),
    ]
    idx = [0]

    def grab(box):
        item = frames[min(idx[0], len(frames) - 1)]
        idx[0] += 1
        return item[0].copy(), item[1]

    def rect(hwnd):
        return frames[min(idx[0], len(frames) - 1)][2]

    seen_counts = []
    monkeypatch.setattr(ss, "ocr", lambda img, upscale=2.0: [])
    monkeypatch.setattr(
        ss,
        "ask_vision_frames",
        lambda b64s, prompt, max_tokens=300, only="": (
            seen_counts.append(len(b64s))
            or '[{"box_2d": [400, 500, 600, 700], "label": "Save"}]'
        ),
    )
    monkeypatch.setattr(ss, "judge", lambda img, origin, hit, target: True)

    with ScreenStream(
        hwnd=42,
        threshold=2.0,
        interval_s=0.1,
        still_s=0.3,
        grab_fn=grab,
        rect_fn=rect,
        title_fn=lambda h: "Editor",
        clock=lambda: now[0],
        sleep=lambda dt: now.__setitem__(0, now[0] + dt),
    ) as stream:
        hit, _ = stream.locate_control("Save", skip_single_frame_locate=True)

    assert seen_counts == [2]
    assert hit is not None and hit.how == "stream_vision"
    assert (hit.x, hit.y) == (100 + 600, 200 + 250)


def test_ask_vision_frames_stream_yields_sse_tokens(monkeypatch):
    monkeypatch.setattr(
        "edith.server.cloud_router._load_keys",
        lambda: {"OPENROUTER_API_KEY": "or-test"},
    )
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    ss._DOWN.clear()

    seen_payloads = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen_payloads.append(json.loads(req.content))
        sse = (
            b'data: {"choices":[{"delta":{"content":"Save "}}]}\n\n'
            b'data: {"choices":[{"delta":{"content":"button"}}]}\n\n'
            b"data: [DONE]\n\n"
        )
        return httpx.Response(200, content=sse)

    orig_stream = httpx.stream

    def fake_stream(method, url, **kw):
        transport = httpx.MockTransport(handler)
        client = httpx.Client(transport=transport)
        return client.stream(method, url, **kw)

    monkeypatch.setattr(httpx, "stream", fake_stream)
    chunks = list(ss.ask_vision_frames_stream(["AAAA", "BBBB"], "find Save"))
    assert "".join(chunks) == "Save button"
    assert seen_payloads[0]["stream"] is True
    assert seen_payloads[0]["model"] == "nvidia/nemotron-3.5-super-vl:free"
    assert orig_stream is not None
