"""The cloned-voice server reports healthy only when a TTS engine can actually load.

A voice install that stopped half-way left python.exe but no PyTorch, and the server
still answered /health with 200, so EDITH tried (and failed) the cloned voice on
every sentence before falling back to the online voice.
"""

from __future__ import annotations

import json
import threading
from http.server import ThreadingHTTPServer

import httpx
import pytest

from edith.live_voice import voice_server


@pytest.fixture
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), voice_server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _spec(present: set[str]):
    return lambda name: object() if name in present else None


def test_health_is_503_without_pytorch(server, monkeypatch):
    monkeypatch.setattr("importlib.util.find_spec", _spec({"chatterbox"}))
    r = httpx.get(f"{server}/health")
    assert r.status_code == 503
    assert json.loads(r.content)["ok"] is False


def test_health_is_503_without_any_tts_engine(server, monkeypatch):
    monkeypatch.setattr("importlib.util.find_spec", _spec({"torch"}))
    assert httpx.get(f"{server}/health").status_code == 503


@pytest.mark.parametrize("engine", ["chatterbox", "f5_tts"])
def test_health_is_200_when_an_engine_is_installed(server, monkeypatch, engine):
    monkeypatch.setattr("importlib.util.find_spec", _spec({"torch", engine}))
    r = httpx.get(f"{server}/health")
    assert r.status_code == 200
    assert json.loads(r.content)["ok"] is True
