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
from pathlib import Path
from typing import Any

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


class WithWindow:
    """The API app, plus the built page for requests on the window port."""

    def __init__(self, api: Any, port: int, static: Path = STATIC) -> None:
        self.api, self.port, self.static = api, port, static.resolve()

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        path = scope.get("path", "")
        to_api = any(path == p or path.startswith(p + "/") for p in API_PATHS)
        ours = scope["type"] == "http" and (scope.get("server") or (0, 0))[1]
        if ours != self.port or to_api or scope["method"] not in ("GET", "HEAD"):
            return await self.api(scope, receive, send)
        from starlette.responses import FileResponse

        file = (self.static / path.lstrip("/")).resolve()
        if not (file.is_relative_to(self.static) and file.is_file()):
            file = self.static / "index.html"  # a page address such as /edith
        # Names under /assets carry a hash of their content: they never change.
        keep = "max-age=31536000, immutable" if "/assets/" in path else "no-cache"
        await FileResponse(file, headers={"Cache-Control": keep})(scope, receive, send)
