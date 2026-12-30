"""EDITH's window comes from the API server: built page, same port, no Node running."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from edith.server import hud_static as hs

PORT = 5173


@pytest.fixture
def window(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<title>EDITH</title>")
    (tmp_path / "assets" / "app-1a2b.js").write_text("export {}")
    (tmp_path.parent / "secret.txt").write_text("secret")
    api = FastAPI()

    @api.get("/v1/ping")
    def ping():
        return {"api": True}

    app = hs.WithWindow(api, PORT, tmp_path)
    return lambda port=PORT: TestClient(app, base_url=f"http://localhost:{port}")


def test_the_page_and_its_files(window):
    c = window()
    assert "<title>EDITH</title>" in c.get("/edith?app=1").text
    js = c.get("/assets/app-1a2b.js")
    assert js.headers["content-type"].startswith("text/javascript")
    assert "immutable" in js.headers["cache-control"]
    assert c.get("/edith").headers["cache-control"] == "no-cache"
    # Vision mode needs the camera and a frame of its own.
    assert "permissions-policy" not in c.get("/edith").headers


def test_the_api_answers_on_the_windows_port_too(window):
    assert window().get("/v1/ping").json() == {"api": True}
    assert window().post("/omni/v1/chat/completions").status_code == 404


def test_other_ports_are_left_to_the_api(window):
    assert window(8000).get("/edith").status_code == 404


def test_only_built_files_are_served(window):
    for path in ("/..%2fsecret.txt", "/%2e%2e/secret.txt"):
        assert "secret" not in window().get(path).text


def test_a_changed_source_needs_a_new_build(tmp_path):
    front, static = tmp_path / "frontend", tmp_path / "static"
    for d in (front / "src", front / "public", static):
        d.mkdir(parents=True)
    for f in ("index.html", "package.json", "vite.config.ts", "src/a.ts"):
        (front / f).write_bytes(b"one\n")
    assert not hs.current(front, static)
    (static / hs._STAMP).write_text(hs.source_hash(front))
    assert hs.current(front, static)
    (front / "src/a.ts").write_bytes(b"one\r\n")  # only the line ending
    assert hs.current(front, static)
    (front / "src/a.ts").write_bytes(b"two\n")
    assert not hs.current(front, static)


def test_without_node_the_developer_server_is_used(tmp_path, monkeypatch):
    monkeypatch.setattr(hs.shutil, "which", lambda _n: None)
    (tmp_path / "src").mkdir()
    assert hs.prepare(tmp_path, tmp_path / "static") is False
