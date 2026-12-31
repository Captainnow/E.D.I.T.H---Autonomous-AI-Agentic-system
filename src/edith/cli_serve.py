"""Start EDITH's server with her window first.

    python -m edith.cli_serve serve --port 8000

Loading the server takes a while after the PC starts. The window's page needs
none of it, so it is handed out from the first second; the server takes the port over
when it is ready.
Without EDITH_WINDOW_PORT this is the same as `python -m edith.cli`.
"""

from __future__ import annotations

import os


def main() -> None:
    port = os.environ.get("EDITH_WINDOW_PORT", "")
    if port.isdigit():
        from edith.server import hud_static

        hud_static.open_early(int(port))
    os.environ["EDITH_SERVE_ONLY"] = "1"  # the other forty commands stay unloaded
    from edith.cli import main as cli

    cli()


if __name__ == "__main__":
    main()
