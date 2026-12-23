//! EmbeddingIndexStore — SQLite index mapping chunk_id to ColBERT tensor filenames.

use parking_lot::Mutex;
use rusqlite::{params, Connection};
use std::path::Path;

const CREATE_INDEX_TABLE: &str = "
CREATE TABLE IF NOT EXISTS embedding_index (
    chunk_id  TEXT PRIMARY KEY,
    filename  TEXT NOT NULL
);
";

pub struct EmbeddingIndexStore {
    conn: Mutex<Option<Connection>>,
}

impl EmbeddingIndexStore {
    pub fn open(db_path: &Path) -> Result<Self, String> {
        let is_memory = db_path.as_os_str() == ":memory:";
        if !is_memory {
            if let Some(parent) = db_path.parent() {
                if !parent.as_os_str().is_empty() {
                    std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
                }
            }
        }
        let conn = if is_memory {
            Connection::open_in_memory()
        } else {
            Connection::open(db_path)
        }
        .map_err(|e| e.to_string())?;
        conn.execute_batch("PRAGMA journal_mode=WAL;")
            .map_err(|e| e.to_string())?;
        conn.execute_batch(CREATE_INDEX_TABLE)
            .map_err(|e| e.to_string())?;
        Ok(Self {
            conn: Mutex::new(Some(conn)),
        })
    }

    fn with_conn<T>(&self, f: impl FnOnce(&Connection) -> Result<T, String>) -> Result<T, String> {
        let guard = self.conn.lock();
        let conn = guard
            .as_ref()
            .ok_or_else(|| "EmbeddingIndexStore is closed".to_string())?;
        f(conn)
    }

    pub fn put(&self, chunk_id: &str, filename: &str) -> Result<(), String> {
        self.with_conn(|conn| {
            conn.execute(
                "INSERT OR REPLACE INTO embedding_index (chunk_id, filename) VALUES (?1, ?2)",
                params![chunk_id, filename],
            )
            .map_err(|e| e.to_string())?;
            Ok(())
        })
    }

    pub fn get_filename(&self, chunk_id: &str) -> Result<Option<String>, String> {
        self.with_conn(|conn| {
            let mut stmt = conn
                .prepare("SELECT filename FROM embedding_index WHERE chunk_id = ?1")
                .map_err(|e| e.to_string())?;
            let mut rows = stmt
                .query_map(params![chunk_id], |r| r.get::<_, String>(0))
                .map_err(|e| e.to_string())?;
            match rows.next() {
                Some(Ok(f)) => Ok(Some(f)),
                Some(Err(e)) => Err(e.to_string()),
                None => Ok(None),
            }
        })
    }

    pub fn has(&self, chunk_id: &str) -> Result<bool, String> {
        Ok(self.get_filename(chunk_id)?.is_some())
    }

    pub fn count(&self) -> Result<i64, String> {
        self.with_conn(|conn| {
            conn.query_row("SELECT COUNT(*) FROM embedding_index", [], |r| r.get(0))
                .map_err(|e| e.to_string())
        })
    }

    pub fn delete(&self, chunk_id: &str) -> Result<bool, String> {
        self.with_conn(|conn| {
            let n = conn
                .execute(
                    "DELETE FROM embedding_index WHERE chunk_id = ?1",
                    params![chunk_id],
                )
                .map_err(|e| e.to_string())?;
            Ok(n > 0)
        })
    }

    pub fn close(&self) {
        self.conn.lock().take();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_embedding_index_crud() {
        let store = EmbeddingIndexStore::open(Path::new(":memory:")).unwrap();
        assert_eq!(store.count().unwrap(), 0);
        store.put("c1", "c1.pt").unwrap();
        assert!(store.has("c1").unwrap());
        assert_eq!(store.get_filename("c1").unwrap().as_deref(), Some("c1.pt"));
        assert!(store.delete("c1").unwrap());
        assert!(!store.delete("c1").unwrap());
    }
}
