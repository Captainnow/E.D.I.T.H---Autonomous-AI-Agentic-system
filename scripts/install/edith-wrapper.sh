#!/usr/bin/env bash
# edith-wrapper.sh — symlinked to ~/.local/bin/edith.
# Activates the managed venv and execs the real edith CLI.

OPENJARVIS_HOME="${OPENJARVIS_HOME:-$HOME/.edith}"
VENV="$OPENJARVIS_HOME/.venv"

if [[ ! -d "$VENV" ]]; then
    echo "edith: venv not found at $VENV" >&2
    echo "Re-run the installer: curl -fsSL https://YOUR-GITHUB-USER.github.io/EDITH/install.sh | bash" >&2
    exit 1
fi

exec "$VENV/bin/edith" "$@"
