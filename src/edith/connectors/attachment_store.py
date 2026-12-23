"""AttachmentStore — content-addressed blob storage (Rust-backed)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional

from edith._rust_bridge import get_rust_module


class AttachmentStore:
    """Content-addressed SHA-256 blob store with SQLite metadata index."""

    def __init__(self, base_dir: str = "") -> None:
        if not base_dir:
            from edith.core.config import DEFAULT_CONFIG_DIR

            base_dir = str(DEFAULT_CONFIG_DIR / "blobs")

        self._base_dir = Path(base_dir)
        from edith.security.file_utils import secure_mkdir

        secure_mkdir(self._base_dir)
        self._rust = get_rust_module().AttachmentStore(str(self._base_dir))

    def store(
        self,
        content: bytes,
        *,
        filename: str,
        mime_type: str = "",
        source_doc_id: str = "",
    ) -> str:
        """Store *content* and return its SHA-256 hex digest."""
        return self._rust.store(content, filename, mime_type, source_doc_id)

    def get_metadata(self, sha: str) -> Optional[Dict]:
        """Return the metadata dict for *sha*, or ``None`` if not found."""
        raw = self._rust.get_metadata(sha)
        return json.loads(raw) if raw is not None else None

    def get_content(self, sha: str) -> Optional[bytes]:
        """Return the raw bytes for *sha*, or ``None`` if the blob is missing."""
        return self._rust.get_content(sha)

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self._rust.close()


__all__ = ["AttachmentStore"]
