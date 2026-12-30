"""Register daemon state only after Uvicorn has opened its listening socket."""

from __future__ import annotations

import logging
import os
import socket
from typing import Any

import uvicorn

from edith.cli.daemon_cmd import clear_server_state, record_server_state


class DaemonServer(uvicorn.Server):
    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        if not self.started:
            return
        listener = next(
            sock for server in self.servers for sock in (server.sockets or [])
        )
        host, port = listener.getsockname()[:2]
        try:
            # bound=True: this process holds host:port, so an older entry for
            # the same address is stale (a dead server whose PID was reused).
            record_server_state(os.getpid(), host, port, bound=True)
        except Exception:
            # A second supervised server must not take over an existing live
            # daemon's entry. Close this listener and its application cleanly.
            await self.shutdown(sockets=sockets)
            raise


# Status routes the HUD and the desktop app poll every few seconds. A successful poll
# is not news: logging each one grew desktop-services.log by megabytes a day.
POLLED = (
    "/health",
    "/v1/edith/presence",
    "/v1/edith/events",
    "/v1/edith/stats",
    "/v1/edith/bugbounty",
    "/v1/savings",
)


class QuietPolls(logging.Filter):
    """Drop access-log lines for successful polls; errors on them are still logged."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) < 5:
            return True
        path, status = str(args[2]).split("?", 1)[0], args[4]
        return not (path in POLLED and isinstance(status, int) and status < 400)


def _window_sockets(host: str, port: int, window: int) -> list[socket.socket] | None:
    """The API's socket plus the window's port on both loopback addresses."""
    from edith.server.hud_static import listen

    api = listen(host, port)  # taken by another server: fail as before
    extra = []
    for loopback in ("127.0.0.1", "::1"):
        try:
            extra.append(listen(loopback, window))
        except OSError as exc:
            logging.getLogger(__name__).warning("Window port %d: %s", window, exc)
    return [api, *extra]


def run_server(app: Any, *, host: str, port: int, log_level: str = "info") -> None:
    # Set by the desktop app when the window's page is built and up to date.
    window = os.environ.get("EDITH_WINDOW_PORT", "")
    sockets = None
    if window.isdigit():
        from edith.server.hud_static import WithWindow

        app = WithWindow(app, int(window))
        sockets = _window_sockets(host, port, int(window))
    config = uvicorn.Config(app, host=host, port=port, log_level=log_level)
    logging.getLogger("uvicorn.access").addFilter(
        QuietPolls()
    )  # after Config sets up logging
    server = DaemonServer(config)
    try:
        server.run(sockets=sockets)
    finally:
        # Includes startup failure: remove a parent-created pending entry, but
        # never an entry belonging to a different server process.
        clear_server_state(os.getpid())
