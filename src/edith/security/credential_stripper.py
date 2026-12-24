from __future__ import annotations

from edith._rust_bridge import get_rust_module


class CredentialStripper:
    """Redacts credentials from text using Rust compiled regex patterns."""

    def strip(self, text: str) -> str:
        return str(get_rust_module().strip_credentials(text))


def wrap_tool_output(tool_name: str, content: str, success: bool = True) -> str:
    status = "success" if success else "error"
    header = f'<tool_result name="{tool_name}" status="{status}">'
    return f"{header}\n{content}\n</tool_result>"


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "security/credential_stripper.py")
