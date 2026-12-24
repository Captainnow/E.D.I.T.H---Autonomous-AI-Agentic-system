"""Hybrid memory backend — Reciprocal Rank Fusion of two retrievers (Rust RRF)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from edith._rust_bridge import get_rust_module
from edith.core.events import EventType, get_event_bus
from edith.core.registry import MemoryRegistry
from edith.tools.storage._stubs import MemoryBackend, RetrievalResult


def reciprocal_rank_fusion(
    ranked_lists: List[List[RetrievalResult]],
    *,
    k: int = 60,
    weights: Optional[List[float]] = None,
) -> List[RetrievalResult]:
    """Fuse multiple ranked result lists using zero-JSON Rust-backed weighted RRF."""
    if not ranked_lists:
        return []
    keys = [[r.content for r in lst] for lst in ranked_lists]
    w = [float(x) for x in weights] if weights is not None else None
    indices = get_rust_module().reciprocal_rank_fusion_indices(keys, float(k), w)
    out: List[RetrievalResult] = []
    for list_idx, item_idx, score in indices:
        orig = ranked_lists[list_idx][item_idx]
        out.append(
            RetrievalResult(
                content=orig.content,
                score=score,
                source=orig.source,
                metadata=orig.metadata,
            )
        )
    return out


@MemoryRegistry.register("hybrid")
class HybridMemory(MemoryBackend):
    """Fuses a sparse and a dense retriever via RRF.

    Stores documents in both sub-backends and merges retrieval
    results using Reciprocal Rank Fusion.
    """

    backend_id: str = "hybrid"

    def __init__(
        self,
        *,
        sparse: MemoryBackend,
        dense: MemoryBackend,
        k: int = 60,
        sparse_weight: float = 1.0,
        dense_weight: float = 1.0,
    ) -> None:
        self._sparse = sparse
        self._dense = dense
        self._k = k
        self._weights = [sparse_weight, dense_weight]
        self._id_map: Dict[str, str] = {}

    def store(
        self,
        content: str,
        *,
        source: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Store in both sub-backends with the same doc id."""
        sparse_id = self._sparse.store(
            content,
            source=source,
            metadata=metadata,
        )
        dense_id = self._dense.store(
            content,
            source=source,
            metadata=metadata,
        )
        self._id_map[sparse_id] = dense_id

        bus = get_event_bus()
        bus.publish(
            EventType.MEMORY_STORE,
            {
                "backend": self.backend_id,
                "doc_id": sparse_id,
                "source": source,
            },
        )
        return sparse_id

    def retrieve(
        self,
        query: str,
        *,
        top_k: int = 5,
        **kwargs: Any,
    ) -> List[RetrievalResult]:
        """Retrieve from both backends and fuse with RRF."""
        fetch_k = top_k * 3
        sparse_results = self._sparse.retrieve(query, top_k=fetch_k)
        dense_results = self._dense.retrieve(query, top_k=fetch_k)
        fused = reciprocal_rank_fusion(
            [sparse_results, dense_results],
            k=self._k,
            weights=self._weights,
        )

        bus = get_event_bus()
        bus.publish(
            EventType.MEMORY_RETRIEVE,
            {
                "backend": self.backend_id,
                "query": query,
                "num_results": min(len(fused), top_k),
            },
        )
        return fused[:top_k]

    def delete(self, doc_id: str) -> bool:
        """Delete from both sub-backends."""
        sparse_ok = self._sparse.delete(doc_id)
        dense_id = self._id_map.pop(doc_id, None)
        dense_ok = False
        if dense_id is not None:
            dense_ok = self._dense.delete(dense_id)
        return sparse_ok or dense_ok

    def clear(self) -> None:
        """Clear both sub-backends."""
        self._sparse.clear()
        self._dense.clear()
        self._id_map.clear()


__all__ = ["HybridMemory", "reciprocal_rank_fusion"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "tools/storage/hybrid.py")
