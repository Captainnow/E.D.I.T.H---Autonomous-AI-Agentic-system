"""Apply-patch tool — apply unified diff patches to files."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, List, Optional

from edith._rust_bridge import get_rust_module
from edith.core.registry import ToolRegistry
from edith.core.types import ToolResult
from edith.tools._stubs import BaseTool, ToolSpec


@dataclass
class _Hunk:
    """A single hunk from a unified diff."""

    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: List[str] = field(default_factory=list)


def _parse_patch(patch_text: str) -> tuple[Optional[str], List[_Hunk], bool]:
    """Parse a unified diff string via Rust ``parse_patch``."""
    data = json.loads(get_rust_module().parse_patch(patch_text))
    hunks = [
        _Hunk(
            old_start=int(h["old_start"]),
            old_count=int(h["old_count"]),
            new_start=int(h["new_start"]),
            new_count=int(h["new_count"]),
            lines=list(h["lines"]),
        )
        for h in data["hunks"]
    ]
    return data.get("target_path"), hunks, bool(data.get("is_creation", False))


def _apply_hunks(original: str, hunks: List[_Hunk], eol: Optional[str] = None) -> str:
    """Apply parsed hunks to the original file content via Rust."""
    payload = [
        {
            "old_start": h.old_start,
            "old_count": h.old_count,
            "new_start": h.new_start,
            "new_count": h.new_count,
            "lines": h.lines,
        }
        for h in hunks
    ]
    return str(get_rust_module().apply_patch_hunks(original, json.dumps(payload), eol))


# ---------------------------------------------------------------------------
# ApplyPatchTool
# ---------------------------------------------------------------------------


@ToolRegistry.register("apply_patch")
class ApplyPatchTool(BaseTool):
    """Apply a unified diff patch to a file."""

    tool_id = "apply_patch"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="apply_patch",
            description=(
                "Apply a unified diff patch to a file."
                " Supports standard unified diff format with"
                " context lines, additions, and removals."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "patch": {
                        "type": "string",
                        "description": ("The unified diff patch text to apply."),
                    },
                    "path": {
                        "type": "string",
                        "description": (
                            "Target file path. If omitted, auto-detected"
                            " from the patch +++ header."
                        ),
                    },
                    "backup": {
                        "type": "boolean",
                        "description": (
                            "Create a .bak backup before applying (default: true)."
                        ),
                    },
                },
                "required": ["patch"],
            },
            category="filesystem",
            required_capabilities=["file:write"],
        )

    def execute(self, **params: Any) -> ToolResult:
        patch_text = params.get("patch", "")
        if not patch_text:
            return ToolResult(
                tool_name="apply_patch",
                content="No patch provided.",
                success=False,
            )

        # Parse the patch
        try:
            header_path, hunks, is_creation = _parse_patch(patch_text)
        except ValueError as exc:
            return ToolResult(
                tool_name="apply_patch",
                content=f"Malformed patch: {exc}",
                success=False,
            )

        # Determine target path
        target = params.get("path") or header_path
        if not target:
            return ToolResult(
                tool_name="apply_patch",
                content=(
                    "No target path provided and could not"
                    " auto-detect from patch header."
                ),
                success=False,
            )

        path = Path(target)

        # Block sensitive files
        from edith.security.file_policy import is_sensitive_file

        if is_sensitive_file(path):
            return ToolResult(
                tool_name="apply_patch",
                content=f"Access denied: {target} is a sensitive file.",
                success=False,
            )

        # Check file exists
        file_existed = path.exists()
        if file_existed and is_creation:
            return ToolResult(
                tool_name="apply_patch",
                content=f"Cannot create file: {target} already exists.",
                success=False,
            )
        if not file_existed:
            empty_source = hunks[0].old_start == 0 and hunks[0].old_count == 0
            if not is_creation and not empty_source:
                return ToolResult(
                    tool_name="apply_patch",
                    content=f"File not found: {target}",
                    success=False,
                )
            original = ""
        else:
            if not path.is_file():
                return ToolResult(
                    tool_name="apply_patch",
                    content=f"Not a file: {target}",
                    success=False,
                )

            # Read original content
            try:
                with open(path, "r", encoding="utf-8", newline="") as f:
                    original = f.read()
            except (OSError, UnicodeDecodeError) as exc:
                return ToolResult(
                    tool_name="apply_patch",
                    content=f"Cannot read file: {exc}",
                    success=False,
                )

        # Detect newline convention
        if original:
            eol = "\r\n" if "\r\n" in original else "\n"
        else:
            eol = "\r\n" if "\r\n" in patch_text else "\n"

        # Apply hunks
        try:
            patched = _apply_hunks(original, hunks, eol=eol)
        except ValueError as exc:
            return ToolResult(
                tool_name="apply_patch",
                content=f"Patch failed: {exc}",
                success=False,
            )

        # Backup (only if file existed previously)
        backup = params.get("backup", True)
        backup_path: Optional[str] = None
        if backup and file_existed:
            bak = Path(str(path) + ".bak")
            try:
                shutil.copy2(str(path), str(bak))
                backup_path = str(bak)
            except OSError as exc:
                return ToolResult(
                    tool_name="apply_patch",
                    content=f"Backup failed: {exc}",
                    success=False,
                )

        # Ensure parent directory exists for new file creation or nested path
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return ToolResult(
                tool_name="apply_patch",
                content=f"Cannot create directories: {exc}",
                success=False,
            )

        # Write patched content
        try:
            mode = "w" if file_existed else "x"
            with open(path, mode, encoding="utf-8", newline="") as f:
                f.write(patched)
        except OSError as exc:
            return ToolResult(
                tool_name="apply_patch",
                content=f"Write failed: {exc}",
                success=False,
            )

        metadata: dict[str, Any] = {
            "path": str(path.resolve()),
            "hunks_applied": len(hunks),
        }
        if backup_path:
            metadata["backup_path"] = backup_path

        return ToolResult(
            tool_name="apply_patch",
            content=f"Patch applied successfully ({len(hunks)} hunk(s)).",
            success=True,
            metadata=metadata,
        )


__all__ = ["ApplyPatchTool"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "tools/apply_patch.py")
