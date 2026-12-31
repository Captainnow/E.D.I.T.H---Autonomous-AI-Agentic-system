"""EDITH's window as ready-built files, served by the API server itself.

The window used to come from Vite's developer server: two Node processes and a
Python wrapper, about 360 MB, just to hand out the same files. Now the page is
built once, again only after its source changed, and the API server answers on
the window's port too.

The page keeps its own port (5173), so its saved settings and microphone
permission stay. Its files skip the API's security headers, which refuse the
camera, frames and the hand tracker that Vision mode needs; Vite never sent
them either. API paths go to the API as is.
"""

from __future__ import annotations

import hashlib
import logging
import mimetypes
import os
import shutil
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any
from urllib.parse import unquote

logger = logging.getLogger(__name__)

STATIC = Path(__file__).parent / "static"
_STAMP = ".source"
API_PATHS = ("/v1", "/api", "/health", "/omni")

# Windows can have .js registered as text/plain, which a browser won't run as a module.
for _type, _ext in (
    ("text/javascript", ".js"),
    ("text/javascript", ".mjs"),
    ("text/css", ".css"),
    ("application/wasm", ".wasm"),
    ("font/woff2", ".woff2"),
    ("application/manifest+json", ".webmanifest"),
):
    mimetypes.add_type(_type, _ext)


def source_hash(frontend: Path) -> str:
    """Changes when anything the page is built from changes (not when it is copied)."""
    files = [frontend / n for n in ("index.html", "package.json", "vite.config.ts")]
    for folder in ("src", "public"):
        files += sorted(p for p in (frontend / folder).rglob("*") if p.is_file())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(frontend).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def current(frontend: Path, static: Path = STATIC) -> bool:
    try:
        return (static / _STAMP).read_text() == source_hash(frontend)
    except OSError:
        return False


def prepare(frontend: Path, static: Path = STATIC) -> bool:
    """Make sure the built page matches the source. False: use the developer server."""
    frontend, static = frontend.resolve(), static.resolve()
    if current(frontend, static):
        return True
    node = shutil.which("node")
    vite = frontend / "node_modules" / "vite" / "bin" / "vite.js"
    if not node or not vite.is_file():
        return False
    fresh = static.with_name("static.new")
    try:
        subprocess.run(
            [node, str(vite), "build", "--outDir", str(fresh), "--emptyOutDir"],
            cwd=frontend,
            env={**os.environ, "EDITH_DESKTOP": "1"},
            check=True,
            capture_output=True,
            timeout=180,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        (fresh / _STAMP).write_text(source_hash(frontend))
        if static.exists():
            shutil.rmtree(static)
        fresh.rename(static)
        return True
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("Couldn't build EDITH's window: %s", exc)
        return False


def listen(host: str, port: int) -> socket.socket:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    if sys.platform != "win32":  # on Windows this would let two servers share a port
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host, port))
    except OSError:
        sock.close()
        raise
    sock.setblocking(False)
    return sock


def page(static: Path, path: str) -> tuple[Path, str]:
    """The file for *path* and how long the browser may keep it."""
    file = (static / path.lstrip("/")).resolve()
    if not (file.is_relative_to(static) and file.is_file()):
        file = static / "index.html"  # a page address such as /edith
    # Names under /assets carry a hash of their content: they never change.
    keep = "max-age=31536000, immutable" if "/assets/" in path else "no-cache"
    return file, keep


def is_api(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in API_PATHS)


class EarlyWindow:
    """The page alone, on the window's port, while the server is still loading."""

    def __init__(self, port: int, static: Path = STATIC) -> None:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        root = static.resolve()

        class Handler(BaseHTTPRequestHandler):  # HTTP/1.0: every answer closes
            def do_GET(self) -> None:  # noqa: N802
                path = unquote(self.path.split("?", 1)[0])
                if is_api(path):
                    return self.answer(503, b"{}", "application/json", "no-store")
                file, keep = page(root, path)
                kind = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
                self.answer(200, file.read_bytes(), kind, keep)

            def do_POST(self) -> None:  # noqa: N802
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.answer(503, b"{}", "application/json", "no-store")

            def answer(self, status: int, body: bytes, kind: str, keep: str) -> None:
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", keep)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args: Any) -> None:
                pass

        class Server(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, *_args: Any) -> None:
                pass  # the window was closed mid-download

        self.servers = []
        for host in ("127.0.0.1", "::1"):
            try:
                sock = listen(host, port)
            except OSError as exc:
                logger.warning("Window port %d on %s: %s", port, host, exc)
                continue
            sock.setblocking(True)
            sock.listen(128)
            server = Server((host, port), Handler, bind_and_activate=False)
            server.socket.close()
            server.socket = sock
            threading.Thread(
                target=server.serve_forever, args=(0.1,), daemon=True, name="window"
            ).start()
            self.servers.append(server)

    def hand_over(self) -> list[socket.socket]:
        """Stop answering but keep listening: new requests wait for the server."""
        for server in self.servers:
            server.shutdown()
            server.socket.setblocking(False)
        return [server.socket for server in self.servers]


_early: EarlyWindow | None = None


def open_early(port: int) -> None:
    global _early
    _early = EarlyWindow(port)


def window_sockets(port: int) -> list[socket.socket]:
    """The window's listening sockets: the early page's if it is up, else new ones."""
    if _early is not None and _early.servers:
        return _early.hand_over()
    out = []
    for host in ("127.0.0.1", "::1"):
        try:
            out.append(listen(host, port))
        except OSError as exc:
            logger.warning("Window port %d on %s: %s", port, host, exc)
    return out


class WithWindow:
    """The API app, plus the built page for requests on the window port."""

    def __init__(self, api: Any, port: int, static: Path = STATIC) -> None:
        self.api, self.port, self.static = api, port, static.resolve()

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        path = scope.get("path", "")
        ours = scope["type"] == "http" and (scope.get("server") or (0, 0))[1]
        if ours != self.port or is_api(path) or scope["method"] not in ("GET", "HEAD"):
            return await self.api(scope, receive, send)
        from starlette.responses import FileResponse

        file, keep = page(self.static, path)
        await FileResponse(file, headers={"Cache-Control": keep})(scope, receive, send)
