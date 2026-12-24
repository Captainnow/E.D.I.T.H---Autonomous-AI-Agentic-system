"""EmbeddingStore — disk-persistent ColBERT token embeddings (Rust index)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from edith._rust_bridge import get_rust_module

if TYPE_CHECKING:
    import torch  # type: ignore[import]

logger = logging.getLogger(__name__)


class EmbeddingStore:
    """Stores ColBERT token-level embeddings on disk with a Rust SQLite index."""

    def __init__(self, store_dir: str = "") -> None:
        if not store_dir:
            from edith.core.config import DEFAULT_CONFIG_DIR

            store_dir = str(DEFAULT_CONFIG_DIR / "embeddings")

        self._store_dir = Path(store_dir)
        self._tensor_dir = self._store_dir / "tensors"
        self._tensor_dir.mkdir(parents=True, exist_ok=True)
        db_path = self._store_dir / "index.db"
        self._rust = get_rust_module().EmbeddingIndexStore(str(db_path))

    def store(self, chunk_id: str, embedding: "torch.Tensor") -> None:
        """Save a chunk's embedding tensor to disk."""
        try:
            import torch as _torch  # noqa: F401
        except ImportError:
            logger.debug("EmbeddingStore.store: torch not available, skipping.")
            return

        filename = f"{chunk_id}.pt"
        tensor_path = self._tensor_dir / filename
        _torch.save(embedding, str(tensor_path))
        self._rust.put(chunk_id, filename)

    def get(self, chunk_id: str) -> Optional["torch.Tensor"]:
        """Load a chunk's embedding from disk."""
        try:
            import torch as _torch  # noqa: F401
        except ImportError:
            return None

        filename = self._rust.get_filename(chunk_id)
        if filename is None:
            return None

        tensor_path = self._tensor_dir / filename
        if not tensor_path.exists():
            self._rust.delete(chunk_id)
            return None

        try:
            return _torch.load(str(tensor_path), weights_only=True)
        except Exception as exc:
            logger.warning(
                "EmbeddingStore.get: failed to load tensor for %s (%s)", chunk_id, exc
            )
            return None

    def has(self, chunk_id: str) -> bool:
        """Check if embeddings exist for a chunk."""
        return self._rust.has(chunk_id)

    def count(self) -> int:
        """Return the number of stored embeddings."""
        return self._rust.count()

    def delete(self, chunk_id: str) -> bool:
        """Delete the embedding for a chunk."""
        filename = self._rust.get_filename(chunk_id)
        if filename is None:
            return False

        tensor_path = self._tensor_dir / filename
        if tensor_path.exists():
            tensor_path.unlink()

        return self._rust.delete(chunk_id)

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self._rust.close()


__all__ = ["EmbeddingStore"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "connectors/embedding_store.py")
