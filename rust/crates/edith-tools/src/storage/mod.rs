//! Memory/storage backends — SQLite FTS5, BM25, FAISS, ColBERT, KnowledgeGraph, Hybrid.

pub mod backend_enum;
pub mod bm25;
pub mod chunking;
pub mod colbert;
pub mod faiss;
pub mod hybrid;
pub mod kg_store;
pub mod knowledge_graph;
pub mod sqlite;
pub mod traits;
pub mod utils;

pub use backend_enum::MemoryBackendEnum;
pub use bm25::BM25Memory;
pub use chunking::{chunk_markdown, chunk_text, dedupe_chunks, Chunk, ChunkConfig, DedupeReport, MdChunk};
pub use colbert::ColBERTMemory;
pub use faiss::FAISSMemory;
pub use hybrid::{reciprocal_rank_fusion, reciprocal_rank_fusion_indices, HybridMemory};
pub use kg_store::{KgEntity, KgQueryResult, KgRelation, KgSearchHit, KnowledgeGraphStore};
pub use knowledge_graph::KnowledgeGraphMemory;
pub use sqlite::SQLiteMemory;
pub use traits::MemoryBackend;
