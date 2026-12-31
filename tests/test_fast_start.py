"""A quick, light start: the window first, and no PyTorch for Whisper."""

from __future__ import annotations

import asyncio
import socket
import subprocess
import sys
import threading
import types

import httpx
import pytest
import uvicorn

from edith.core import light_import
from edith.server import hud_static as hs


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def early(tmp_path):
    (tmp_path / "index.html").write_text("<title>EDITH</title>")
    port = _free_port()
    window = hs.EarlyWindow(port, tmp_path)
    yield window, port, tmp_path
    for s in window.servers:
        s.server_close()


def test_the_page_answers_before_the_server_and_the_api_says_wait(early):
    _, port, _ = early
    url = f"http://127.0.0.1:{port}"
    assert "<title>EDITH</title>" in httpx.get(f"{url}/edith?app=1").text
    assert httpx.get(f"{url}/v1/edith/events").status_code == 503
    assert httpx.post(f"{url}/v1/edith/reply", content=b"x").status_code == 503


def test_the_server_takes_over_the_same_port_without_a_gap(early):
    window, port, static = early

    async def api(scope, receive, send):
        head = {"type": "http.response.start", "status": 200, "headers": []}
        await send(head)
        await send({"type": "http.response.body", "body": b"api"})

    url = f"http://127.0.0.1:{port}"
    sockets = window.hand_over()
    waiting: list[str] = []  # asked in between: waits, is not refused
    t = threading.Thread(
        target=lambda: waiting.append(httpx.get(f"{url}/v1/x", timeout=10).text)
    )
    t.start()
    app = hs.WithWindow(api, port, static)
    server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="error"))
    run = threading.Thread(target=lambda: asyncio.run(server.serve(sockets)))
    run.start()
    t.join(10)
    page = httpx.get(f"{url}/edith").text
    server.should_exit = True
    run.join(10)
    assert waiting == ["api"] and "<title>EDITH</title>" in page


def test_pytorch_is_blocked_only_while_whisper_loads(monkeypatch):
    for name in light_import.UNUSED:
        monkeypatch.delitem(sys.modules, name, raising=False)
    with light_import.without():
        with pytest.raises(ImportError):
            import torch  # noqa: F401
    assert "torch" not in sys.modules
    loaded = types.ModuleType("torch")
    monkeypatch.setitem(sys.modules, "torch", loaded)
    with light_import.without():
        assert sys.modules["torch"] is loaded  # in use already: left alone
    assert sys.modules["torch"] is loaded


def test_the_servers_modules_stay_light():
    code = (
        "import sys, edith.speech, edith.agents, edith.tools.storage as s;"
        "getattr(s, 'ensure_backends', lambda: None)();"
        "print([m for m in ('torch','transformers','faster_whisper','ctranslate2',"
        "'openai','scipy') if m in sys.modules])"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert out.stdout.strip().endswith("[]"), out.stdout + out.stderr
