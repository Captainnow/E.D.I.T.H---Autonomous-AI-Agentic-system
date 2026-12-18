//! MemoryBackend trait for all storage backends.

use openjarvis_core::{EdithError, RetrievalResult};
use serde_json::Value;

pub trait MemoryBackend: Send + Sync {
    fn backend_id(&self) -> &str;
    fn store(
        &self,
        content: &str,
        source: &str,
        metadata: Option<&Value>,
    ) -> Result<String, EdithError>;
    fn retrieve(
        &self,
        query: &str,
        top_k: usize,
    ) -> Result<Vec<RetrievalResult>, EdithError>;
    fn delete(&self, doc_id: &str) -> Result<bool, EdithError>;
    fn clear(&self) -> Result<(), EdithError>;
    fn count(&self) -> Result<usize, EdithError>;
}
