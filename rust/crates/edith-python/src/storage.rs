//! PyO3 bindings for storage/memory backends.

use openjarvis_tools::storage::MemoryBackend;
use pyo3::prelude::*;

#[pyclass(name = "SQLiteMemory")]
pub struct PySQLiteMemory {
    inner: openjarvis_tools::storage::SQLiteMemory,
}

#[pymethods]
impl PySQLiteMemory {
    #[new]
    #[pyo3(signature = (path=":memory:"))]
    fn new(path: &str) -> PyResult<Self> {
        let inner = openjarvis_tools::storage::SQLiteMemory::new(std::path::Path::new(path))
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(Self { inner })
    }

    fn backend_id(&self) -> &str {
        self.inner.backend_id()
    }

    #[pyo3(signature = (content, source, metadata=None))]
    fn store(&self, content: &str, source: &str, metadata: Option<&str>) -> PyResult<String> {
        let meta = metadata
            .map(|m| serde_json::from_str(m))
            .transpose()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
        self.inner
            .store(content, source, meta.as_ref())
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    fn replace_source(
        &self,
        source: &str,
        documents: Vec<(String, Option<String>)>,
    ) -> PyResult<Vec<String>> {
        let parsed_documents = documents
            .into_iter()
            .map(|(content, metadata)| {
                let metadata = metadata
                    .map(|value| serde_json::from_str(&value))
                    .transpose()
                    .map_err(|e| {
                        PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string())
                    })?;
                Ok((content, metadata))
            })
            .collect::<PyResult<Vec<_>>>()?;
        let document_refs = parsed_documents
            .iter()
            .map(|(content, metadata)| (content.as_str(), metadata.as_ref()))
            .collect::<Vec<_>>();

        self.inner
            .replace_source(source, &document_refs)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    #[pyo3(signature = (query, top_k=5))]
    fn retrieve(&self, query: &str, top_k: usize) -> PyResult<String> {
        let results = self
            .inner
            .retrieve(query, top_k)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(serde_json::to_string(&results).unwrap_or_default())
    }

    fn count(&self) -> PyResult<usize> {
        self.inner
            .count()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    fn delete(&self, doc_id: &str) -> PyResult<bool> {
        self.inner
            .delete(doc_id)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    fn clear(&self) -> PyResult<()> {
        self.inner
            .clear()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }
}

#[pyclass(name = "BM25Memory")]
pub struct PyBM25Memory {
    inner: openjarvis_tools::storage::BM25Memory,
}

#[pymethods]
impl PyBM25Memory {
    #[new]
    #[pyo3(signature = (k1=1.2, b=0.75))]
    fn new(k1: f64, b: f64) -> Self {
        Self {
            inner: openjarvis_tools::storage::BM25Memory::new(k1, b),
        }
    }

    fn backend_id(&self) -> &str {
        self.inner.backend_id()
    }

    #[pyo3(signature = (content, source, metadata=None))]
    fn store(&self, content: &str, source: &str, metadata: Option<&str>) -> PyResult<String> {
        let meta = metadata
            .map(|m| serde_json::from_str(m))
            .transpose()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
        self.inner
            .store(content, source, meta.as_ref())
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    #[pyo3(signature = (query, top_k=5))]
    fn retrieve(&self, query: &str, top_k: usize) -> PyResult<String> {
        let results = self
            .inner
            .retrieve(query, top_k)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(serde_json::to_string(&results).unwrap_or_default())
    }

    fn count(&self) -> PyResult<usize> {
        self.inner
            .count()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }
}

#[pyclass(name = "FAISSMemory")]
pub struct PyFAISSMemory {
    inner: openjarvis_tools::storage::FAISSMemory,
}

#[pymethods]
impl PyFAISSMemory {
    #[new]
    #[pyo3(signature = (path=":memory:", dim=128))]
    fn new(path: &str, dim: usize) -> PyResult<Self> {
        let inner = openjarvis_tools::storage::FAISSMemory::new(std::path::Path::new(path), dim)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(Self { inner })
    }

    fn backend_id(&self) -> &str {
        self.inner.backend_id()
    }

    #[pyo3(signature = (content, source, metadata=None))]
    fn store(&self, content: &str, source: &str, metadata: Option<&str>) -> PyResult<String> {
        let meta = metadata
            .map(|m| serde_json::from_str(m))
            .transpose()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
        self.inner
            .store(content, source, meta.as_ref())
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    #[pyo3(signature = (query, top_k=5))]
    fn retrieve(&self, query: &str, top_k: usize) -> PyResult<String> {
        let results = self
            .inner
            .retrieve(query, top_k)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(serde_json::to_string(&results).unwrap_or_default())
    }

    fn count(&self) -> PyResult<usize> {
        self.inner
            .count()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    fn delete(&self, doc_id: &str) -> PyResult<bool> {
        self.inner
            .delete(doc_id)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    fn clear(&self) -> PyResult<()> {
        self.inner
            .clear()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }
}

#[pyclass(name = "ColBERTMemory")]
pub struct PyColBERTMemory {
    inner: openjarvis_tools::storage::ColBERTMemory,
}

#[pymethods]
impl PyColBERTMemory {
    #[new]
    #[pyo3(signature = (path=":memory:", token_dim=64))]
    fn new(path: &str, token_dim: usize) -> PyResult<Self> {
        let inner =
            openjarvis_tools::storage::ColBERTMemory::new(std::path::Path::new(path), token_dim)
                .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(Self { inner })
    }

    fn backend_id(&self) -> &str {
        self.inner.backend_id()
    }

    #[pyo3(signature = (content, source, metadata=None))]
    fn store(&self, content: &str, source: &str, metadata: Option<&str>) -> PyResult<String> {
        let meta = metadata
            .map(|m| serde_json::from_str(m))
            .transpose()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
        self.inner
            .store(content, source, meta.as_ref())
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    #[pyo3(signature = (query, top_k=5))]
    fn retrieve(&self, query: &str, top_k: usize) -> PyResult<String> {
        let results = self
            .inner
            .retrieve(query, top_k)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(serde_json::to_string(&results).unwrap_or_default())
    }

    fn count(&self) -> PyResult<usize> {
        self.inner
            .count()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    fn delete(&self, doc_id: &str) -> PyResult<bool> {
        self.inner
            .delete(doc_id)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    fn clear(&self) -> PyResult<()> {
        self.inner
            .clear()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }
}

#[pyclass(name = "HybridMemory")]
pub struct PyHybridMemory {
    inner: openjarvis_tools::storage::HybridMemory,
}

#[pymethods]
impl PyHybridMemory {
    /// Create a HybridMemory combining named backends.
    ///
    /// `backend_keys` is a list of strings like `["sqlite", "bm25"]`.
    /// Supported keys: "sqlite", "bm25", "faiss", "colbert".
    #[new]
    #[pyo3(signature = (backend_keys))]
    fn new(backend_keys: Vec<String>) -> PyResult<Self> {
        let mut backends: Vec<Box<dyn MemoryBackend>> = Vec::new();
        for key in &backend_keys {
            let backend: Box<dyn MemoryBackend> = match key.as_str() {
                "sqlite" => {
                    let m = openjarvis_tools::storage::SQLiteMemory::new(
                        std::path::Path::new(":memory:"),
                    )
                    .map_err(|e| {
                        PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string())
                    })?;
                    Box::new(m)
                }
                "bm25" => Box::new(openjarvis_tools::storage::BM25Memory::default()),
                "faiss" => {
                    let m = openjarvis_tools::storage::FAISSMemory::in_memory().map_err(|e| {
                        PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string())
                    })?;
                    Box::new(m)
                }
                "colbert" => {
                    let m =
                        openjarvis_tools::storage::ColBERTMemory::in_memory().map_err(|e| {
                            PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string())
                        })?;
                    Box::new(m)
                }
                other => {
                    return Err(PyErr::new::<pyo3::exceptions::PyValueError, _>(format!(
                        "Unknown backend key: {other}. Supported: sqlite, bm25, faiss, colbert"
                    )));
                }
            };
            backends.push(backend);
        }
        Ok(Self {
            inner: openjarvis_tools::storage::HybridMemory::new(backends),
        })
    }

    fn backend_id(&self) -> &str {
        self.inner.backend_id()
    }

    #[pyo3(signature = (content, source, metadata=None))]
    fn store(&self, content: &str, source: &str, metadata: Option<&str>) -> PyResult<String> {
        let meta = metadata
            .map(|m| serde_json::from_str(m))
            .transpose()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
        self.inner
            .store(content, source, meta.as_ref())
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    #[pyo3(signature = (query, top_k=5))]
    fn retrieve(&self, query: &str, top_k: usize) -> PyResult<String> {
        let results = self
            .inner
            .retrieve(query, top_k)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(serde_json::to_string(&results).unwrap_or_default())
    }

    fn count(&self) -> PyResult<usize> {
        self.inner
            .count()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }
}

#[pyclass(name = "KnowledgeGraphMemory")]
pub struct PyKnowledgeGraphMemory {
    inner: openjarvis_tools::storage::KnowledgeGraphMemory,
}

#[pymethods]
impl PyKnowledgeGraphMemory {
    #[new]
    #[pyo3(signature = (path=":memory:"))]
    fn new(path: &str) -> PyResult<Self> {
        let inner = openjarvis_tools::storage::KnowledgeGraphMemory::new(std::path::Path::new(path))
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(Self { inner })
    }

    fn backend_id(&self) -> &str {
        self.inner.backend_id()
    }

    #[pyo3(signature = (content, source, metadata=None))]
    fn store(&self, content: &str, source: &str, metadata: Option<&str>) -> PyResult<String> {
        let meta = metadata
            .map(|m| serde_json::from_str(m))
            .transpose()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
        self.inner
            .store(content, source, meta.as_ref())
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    #[pyo3(signature = (query, top_k=5))]
    fn retrieve(&self, query: &str, top_k: usize) -> PyResult<String> {
        let results = self
            .inner
            .retrieve(query, top_k)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(serde_json::to_string(&results).unwrap_or_default())
    }

    fn count(&self) -> PyResult<usize> {
        self.inner
            .count()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }
}

#[pyfunction]
#[pyo3(signature = (text, source="", chunk_size=512, chunk_overlap=64, min_chunk_size=50))]
pub fn chunk_text(
    text: &str,
    source: &str,
    chunk_size: usize,
    chunk_overlap: usize,
    min_chunk_size: usize,
) -> PyResult<String> {
    let cfg = openjarvis_tools::storage::ChunkConfig {
        chunk_size,
        chunk_overlap,
        min_chunk_size,
    };
    let chunks = openjarvis_tools::storage::chunk_text(text, source, &cfg)
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e))?;
    serde_json::to_string(&chunks)
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
}

#[pyfunction]
#[pyo3(signature = (text, source="", chunk_size=512, chunk_overlap=64, min_chunk_size=50))]
pub fn chunk_text_tuples(
    text: &str,
    source: &str,
    chunk_size: usize,
    chunk_overlap: usize,
    min_chunk_size: usize,
) -> PyResult<Vec<(String, usize, usize)>> {
    let cfg = openjarvis_tools::storage::ChunkConfig {
        chunk_size,
        chunk_overlap,
        min_chunk_size,
    };
    let chunks = openjarvis_tools::storage::chunk_text(text, source, &cfg)
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e))?;
    Ok(chunks
        .into_iter()
        .map(|c| (c.content, c.offset, c.index))
        .collect())
}

#[pyfunction]
#[pyo3(signature = (text, source="", max_section_tokens=500, paragraph_overlap_tokens=50, max_section_chars=4000))]
pub fn chunk_markdown(
    text: &str,
    source: &str,
    max_section_tokens: usize,
    paragraph_overlap_tokens: usize,
    max_section_chars: usize,
) -> PyResult<String> {
    let chunks = openjarvis_tools::storage::chunk_markdown(
        text,
        source,
        max_section_tokens,
        paragraph_overlap_tokens,
        max_section_chars,
    );
    serde_json::to_string(&chunks)
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
}

#[pyfunction]
#[pyo3(signature = (chunks_json, ngram_n=5, similarity_threshold=0.7, min_files_for_dup=3))]
pub fn dedupe_chunks(
    chunks_json: &str,
    ngram_n: usize,
    similarity_threshold: f64,
    min_files_for_dup: usize,
) -> PyResult<(String, String)> {
    let chunks: Vec<openjarvis_tools::storage::MdChunk> = serde_json::from_str(chunks_json)
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
    let (survivors, report) = openjarvis_tools::storage::dedupe_chunks(
        &chunks,
        ngram_n,
        similarity_threshold,
        min_files_for_dup,
    );
    let survivors_json = serde_json::to_string(&survivors)
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
    let report_json = serde_json::to_string(&report)
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
    Ok((survivors_json, report_json))
}

#[pyfunction]
#[pyo3(signature = (ranked_lists_json, k=60.0, weights=None))]
pub fn reciprocal_rank_fusion(
    ranked_lists_json: &str,
    k: f64,
    weights: Option<Vec<f64>>,
) -> PyResult<String> {
    let ranked_lists: Vec<Vec<openjarvis_core::RetrievalResult>> =
        serde_json::from_str(ranked_lists_json)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
    let fused = openjarvis_tools::storage::reciprocal_rank_fusion(
        &ranked_lists,
        k,
        weights.as_deref(),
    );
    serde_json::to_string(&fused)
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
}

#[pyfunction]
#[pyo3(signature = (ranked_keys, k=60.0, weights=None))]
pub fn reciprocal_rank_fusion_indices(
    ranked_keys: Vec<Vec<String>>,
    k: f64,
    weights: Option<Vec<f64>>,
) -> Vec<(usize, usize, f64)> {
    openjarvis_tools::storage::reciprocal_rank_fusion_indices(
        &ranked_keys,
        k,
        weights.as_deref(),
    )
}

#[pyclass(name = "KnowledgeGraphStore")]
pub struct PyKnowledgeGraphStore {
    inner: openjarvis_tools::storage::KnowledgeGraphStore,
}

#[pymethods]
impl PyKnowledgeGraphStore {
    #[new]
    #[pyo3(signature = (db_path=":memory:"))]
    fn new(db_path: &str) -> PyResult<Self> {
        let inner = openjarvis_tools::storage::KnowledgeGraphStore::open(db_path)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))?;
        Ok(Self { inner })
    }

    fn add_entity(&self, entity_json: &str) -> PyResult<()> {
        let entity: openjarvis_tools::storage::KgEntity = serde_json::from_str(entity_json)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
        self.inner
            .add_entity(&entity)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))
    }

    fn get_entity(&self, entity_id: &str) -> PyResult<Option<String>> {
        let res = self
            .inner
            .get_entity(entity_id)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))?;
        Ok(res.map(|e| serde_json::to_string(&e).unwrap_or_default()))
    }

    fn add_relation(&self, relation_json: &str) -> PyResult<()> {
        let rel: openjarvis_tools::storage::KgRelation = serde_json::from_str(relation_json)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
        self.inner
            .add_relation(&rel)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))
    }

    #[pyo3(signature = (query, top_k=5))]
    fn search(&self, query: &str, top_k: usize) -> PyResult<String> {
        let hits = self
            .inner
            .search(query, top_k)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))?;
        serde_json::to_string(&hits)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    fn delete(&self, key: &str) -> PyResult<bool> {
        self.inner
            .delete(key)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))
    }

    fn clear(&self) -> PyResult<()> {
        self.inner
            .clear()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))
    }

    #[pyo3(signature = (entity_id, relation_type=None, direction="both", limit=50))]
    fn neighbors(
        &self,
        entity_id: &str,
        relation_type: Option<&str>,
        direction: &str,
        limit: usize,
    ) -> PyResult<String> {
        let entities = self
            .inner
            .neighbors(entity_id, relation_type, direction, limit)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))?;
        serde_json::to_string(&entities)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    #[pyo3(signature = (entity_type=None, relation_type=None, limit=50))]
    fn query_pattern(
        &self,
        entity_type: Option<&str>,
        relation_type: Option<&str>,
        limit: usize,
    ) -> PyResult<String> {
        let res = self
            .inner
            .query_pattern(entity_type, relation_type, limit)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))?;
        serde_json::to_string(&res)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    fn entity_count(&self) -> PyResult<usize> {
        self.inner
            .entity_count()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))
    }

    fn relation_count(&self) -> PyResult<usize> {
        self.inner
            .relation_count()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))
    }
}
