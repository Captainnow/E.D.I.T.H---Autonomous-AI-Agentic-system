"""In-memory dense retrieval backend.

Uses any :class:`Embedder` (default: :class:`OllamaEmbedder` with
``nomic-embed-text``) to embed stored text, then ranks queries by
cosine similarity via a single matrix multiply against an
L2-normalized matrix of document embeddings.

Design notes
------------
* **No persistence.** The index lives in memory and is rebuilt at
  startup via :mod:`scripts.index_docs`. The docs corpus is small
  (~700 chunks) so this is fine and keeps the implementation simple.
* **Normalization happens at embed time**, not at query time. Storing
  unit vectors means retrieval is one ``docs @ query`` dot product.
* **Store growth is amortized**: we keep a list of per-call embedding
  matrices and concatenate lazily in :meth:`retrieve`. This avoids an
  O(n²) ``np.concatenate`` pattern while still giving callers one
  contiguous matrix when they actually need to search.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from edith._rust_bridge import get_rust_module
from edith.core.registry import MemoryRegistry
from edith.tools.storage._stubs import MemoryBackend, RetrievalResult
from edith.tools.storage.embeddings import Embedder, OllamaEmbedder

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Markdown-aware chunking
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class MdChunk:
    """A markdown chunk annotated with its header breadcrumb."""

    content: str  # chunk body text (with breadcrumb prefix)
    source: str  # originating file
    breadcrumb: str
    start_line: int = 0


def chunk_markdown(
    text: str,
    *,
    source: str = "",
    max_section_tokens: int = 500,
    paragraph_overlap_tokens: int = 50,
    max_section_chars: int = 4000,
) -> List[MdChunk]:
    """Split markdown into header-annotated chunks via Rust."""
    if not text:
        return []
    raw = get_rust_module().chunk_markdown(
        text,
        source,
        max_section_tokens,
        paragraph_overlap_tokens,
        max_section_chars,
    )
    items = json.loads(raw)
    return [
        MdChunk(
            content=item["content"],
            source=item["source"],
            breadcrumb=item["breadcrumb"],
            start_line=item["start_line"],
        )
        for item in items
    ]


# ---------------------------------------------------------------------------
# Cross-file deduplication
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class DuplicateGroup:
    """A cluster of chunks judged to be near-duplicates of each other."""

    kept_index: int
    kept_source: str
    dropped_indices: List[int] = field(default_factory=list)
    dropped_sources: List[str] = field(default_factory=list)
    distinct_files: int = 0
    sample_text: str = ""


@dataclass(slots=True)
class DedupeReport:
    """Audit trail for a deduplication pass."""

    input_count: int = 0
    output_count: int = 0
    groups: List[DuplicateGroup] = field(default_factory=list)

    @property
    def removed_count(self) -> int:
        return self.input_count - self.output_count

    @property
    def removed_fraction(self) -> float:
        return self.removed_count / self.input_count if self.input_count else 0.0


def dedupe_chunks(
    chunks: List[MdChunk],
    *,
    ngram_n: int = 5,
    similarity_threshold: float = 0.7,
    min_files_for_dup: int = 3,
) -> Tuple[List[MdChunk], DedupeReport]:
    """Drop near-duplicate chunks across files via Rust n-gram/Union-Find."""
    if not chunks:
        return [], DedupeReport()
    payload = [
        {
            "content": c.content,
            "source": c.source,
            "breadcrumb": c.breadcrumb,
            "start_line": c.start_line,
        }
        for c in chunks
    ]
    survivors_raw, report_raw = get_rust_module().dedupe_chunks(
        json.dumps(payload),
        ngram_n,
        similarity_threshold,
        min_files_for_dup,
    )
    survivors = [
        MdChunk(
            content=item["content"],
            source=item["source"],
            breadcrumb=item["breadcrumb"],
            start_line=item["start_line"],
        )
        for item in json.loads(survivors_raw)
    ]
    rep = json.loads(report_raw)
    report = DedupeReport(
        input_count=rep["input_count"],
        output_count=rep["output_count"],
        groups=[
            DuplicateGroup(
                kept_index=g["kept_index"],
                kept_source=g["kept_source"],
                dropped_indices=g["dropped_indices"],
                dropped_sources=g["dropped_sources"],
                distinct_files=g["distinct_files"],
                sample_text=g["sample_text"],
            )
            for g in rep["groups"]
        ],
    )
    return survivors, report


def log_dedupe_report(report: DedupeReport, *, level: int = logging.INFO) -> None:
    """Emit a human-readable summary of a dedupe pass at ``level``."""
    pct = report.removed_fraction * 100
    logger.log(
        level,
        "dedupe: %d -> %d chunks (%d removed, %.1f%%) across %d clusters",
        report.input_count,
        report.output_count,
        report.removed_count,
        pct,
        len(report.groups),
    )
    for grp in report.groups:
        logger.log(
            level,
            "  kept %s  dropped %d (across %d files): %s | %r",
            grp.kept_source,
            len(grp.dropped_indices),
            grp.distinct_files,
            ", ".join(sorted(set(grp.dropped_sources))),
            grp.sample_text,
        )


# ---------------------------------------------------------------------------
# DenseMemory backend
# ---------------------------------------------------------------------------


@MemoryRegistry.register("dense")
class DenseMemory(MemoryBackend):
    """In-memory dense retrieval via cosine similarity.

    The embedder is lazy: it is created on first :meth:`store` or
    :meth:`retrieve` call, so instantiating :class:`DenseMemory` does
    not require Ollama to be running.

    Parameters
    ----------
    embedder:
        An :class:`Embedder` instance.  If ``None``, defaults to
        :class:`OllamaEmbedder` with ``nomic-embed-text``.
    """

    backend_id = "dense"
    _COMPACTION_TOMBSTONE_RATIO = 0.25

    def __init__(self, embedder: Optional[Embedder] = None) -> None:
        self._embedder: Optional[Embedder] = embedder
        # Shape (n_docs, dim), L2-normalized row-wise. None until first store.
        self._matrix = None
        self._contents: List[str] = []
        self._sources: List[str] = []
        self._metadatas: List[Dict[str, Any]] = []
        self._doc_ids: List[str] = []
        self._active: List[bool] = []
        self._live_count = 0
        # id -> index; lets us delete in O(1) for lookups
        self._id_to_index: Dict[str, int] = {}
        self._lock = threading.Lock()

    # -- embedder lifecycle ------------------------------------------------

    def _get_embedder(self) -> Embedder:
        if self._embedder is None:
            self._embedder = OllamaEmbedder()
        return self._embedder

    # -- MemoryBackend ABC -------------------------------------------------

    def store(
        self,
        content: str,
        *,
        source: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Embed and store one document. Returns its id."""
        return self.store_many(
            [content],
            sources=[source],
            metadatas=[metadata or {}],
        )[0]

    def store_many(
        self,
        contents: List[str],
        *,
        sources: Optional[List[str]] = None,
        metadatas: Optional[List[Dict[str, Any]]] = None,
    ) -> List[str]:
        """Embed a batch of documents in one go. Much faster than per-doc.

        Accepts parallel lists; missing sources/metadatas default to empty.
        """
        import numpy as np

        if not contents:
            return []
        sources = sources if sources is not None else [""] * len(contents)
        metadatas = metadatas if metadatas is not None else [{} for _ in contents]
        assert len(sources) == len(contents) and len(metadatas) == len(contents)

        emb = self._get_embedder()
        vectors = emb.embed(contents)  # already normalized
        new_ids = [uuid.uuid4().hex for _ in contents]

        with self._lock:
            if self._matrix is None:
                self._matrix = vectors
            else:
                self._matrix = np.concatenate([self._matrix, vectors], axis=0)
            for c, s, m, doc_id in zip(contents, sources, metadatas, new_ids):
                self._contents.append(c)
                self._sources.append(s)
                self._metadatas.append(dict(m))
                self._doc_ids.append(doc_id)
                self._active.append(True)
                self._id_to_index[doc_id] = len(self._contents) - 1
                self._live_count += 1
        return new_ids

    def _compact_if_needed(self) -> None:
        """Drop soft-deleted rows once the tombstone ratio grows too large."""
        if self._matrix is None or not self._contents:
            return
        dead_count = len(self._contents) - self._live_count
        if dead_count == 0:
            return
        if dead_count / len(self._contents) < self._COMPACTION_TOMBSTONE_RATIO:
            return

        keep = [i for i, is_live in enumerate(self._active) if is_live]
        if not keep:
            self._matrix = None
            self._contents.clear()
            self._sources.clear()
            self._metadatas.clear()
            self._doc_ids.clear()
            self._active.clear()
            self._id_to_index.clear()
            self._live_count = 0
            return

        self._matrix = self._matrix[keep]
        self._contents = [self._contents[i] for i in keep]
        self._sources = [self._sources[i] for i in keep]
        self._metadatas = [dict(self._metadatas[i]) for i in keep]
        self._doc_ids = [self._doc_ids[i] for i in keep]
        self._active = [True] * len(self._contents)
        self._id_to_index = {doc_id: idx for idx, doc_id in enumerate(self._doc_ids)}
        self._live_count = len(self._contents)

    def retrieve(
        self,
        query: str,
        *,
        top_k: int = 5,
        **kwargs: Any,
    ) -> List[RetrievalResult]:
        """Return top-k documents by cosine similarity.

        Scores are in ``[-1, 1]`` for normalized vectors; for
        nomic-embed-text in practice scores on reasonable queries
        fall in ``[0.3, 0.8]``. Empty index or query → empty list.
        """
        import numpy as np

        if not query or not query.strip():
            return []

        with self._lock:
            matrix_snapshot = self._matrix
            contents = list(self._contents)
            sources = list(self._sources)
            metadatas = [dict(m) for m in self._metadatas]
            doc_ids = list(self._doc_ids)
            active = list(self._active)

        if matrix_snapshot is None or matrix_snapshot.shape[0] == 0:
            return []

        live_count = sum(active)
        if live_count == 0:
            return []

        emb = self._get_embedder()
        q_vec = emb.embed([query])  # shape (1, dim), normalized
        # Compute against the bounded physical matrix, then mask tombstoned
        # scores in-place. Advanced row indexing would copy an O(n * dim)
        # active matrix on every query; compaction keeps the extra dot-product
        # work below the named tombstone threshold without that allocation.
        scores = matrix_snapshot @ q_vec[0]  # shape (n_physical,)
        active_mask = np.asarray(active, dtype=bool)
        scores[~active_mask] = -np.inf

        # Top-k via argpartition then sort
        n = scores.shape[0]
        k = min(top_k, live_count)
        if k <= 0:
            return []
        if k < n:
            top_idx = np.argpartition(-scores, k - 1)[:k]
        else:
            top_idx = np.arange(n)
        # Sort the top-k chunk descending by score
        top_idx = top_idx[np.argsort(-scores[top_idx])]

        results: List[RetrievalResult] = []
        for i in top_idx:
            i = int(i)
            results.append(
                RetrievalResult(
                    content=contents[i],
                    score=float(scores[i]),
                    source=sources[i],
                    metadata={**metadatas[i], "doc_id": doc_ids[i]},
                )
            )
        return results

    def delete(self, doc_id: str) -> bool:
        """Soft-delete a document by id. Returns True if it existed."""
        with self._lock:
            idx = self._id_to_index.get(doc_id)
            if idx is None or not self._active[idx]:
                return False
            self._active[idx] = False
            self._id_to_index.pop(doc_id, None)
            self._live_count -= 1
            self._compact_if_needed()
        return True

    def clear(self) -> None:
        """Drop all stored documents."""
        with self._lock:
            self._matrix = None
            self._contents.clear()
            self._sources.clear()
            self._metadatas.clear()
            self._doc_ids.clear()
            self._active.clear()
            self._id_to_index.clear()
            self._live_count = 0

    def count(self) -> int:
        """Number of stored documents."""
        with self._lock:
            return self._live_count


__all__ = [
    "DenseMemory",
    "DedupeReport",
    "DuplicateGroup",
    "MdChunk",
    "chunk_markdown",
    "dedupe_chunks",
    "log_dedupe_report",
]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "tools/storage/dense.py")
