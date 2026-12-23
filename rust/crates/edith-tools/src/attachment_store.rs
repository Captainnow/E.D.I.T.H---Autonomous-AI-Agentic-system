//! AttachmentStore — content-addressed SHA-256 blob storage with SQLite metadata index.

use parking_lot::Mutex;
use rusqlite::{params, Connection};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

const CREATE_TABLE: &str = "
CREATE TABLE IF NOT EXISTS attachments (
    sha256          TEXT PRIMARY KEY,
    filename        TEXT NOT NULL DEFAULT '',
    mime_type       TEXT NOT NULL DEFAULT '',
    size_bytes      INTEGER NOT NULL DEFAULT 0,
    source_doc_ids  TEXT NOT NULL DEFAULT '[]',
    created_at      REAL NOT NULL
);
";

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AttachmentMetadata {
    pub sha256: String,
    pub filename: String,
    pub mime_type: String,
    pub size_bytes: i64,
    pub source_doc_ids: Vec<String>,
    pub created_at: f64,
}

fn sha256_hex(data: &[u8]) -> String {
    let digest = Sha256::digest(data);
    let mut out = String::with_capacity(digest.len() * 2);
    const HEX: &[u8; 16] = b"0123456789abcdef";
    for b in digest {
        out.push(HEX[(b >> 4) as usize] as char);
        out.push(HEX[(b & 0x0f) as usize] as char);
    }
    out
}

pub struct AttachmentStore {
    base_dir: PathBuf,
    conn: Mutex<Option<Connection>>,
}

impl AttachmentStore {
    pub fn open(base_dir: &Path) -> Result<Self, String> {
        std::fs::create_dir_all(base_dir).map_err(|e| e.to_string())?;
        let db_path = base_dir.join("attachments.db");
        let conn = Connection::open(db_path).map_err(|e| e.to_string())?;
        conn.execute_batch("PRAGMA journal_mode=WAL;")
            .map_err(|e| e.to_string())?;
        conn.execute_batch(CREATE_TABLE).map_err(|e| e.to_string())?;
        Ok(Self {
            base_dir: base_dir.to_path_buf(),
            conn: Mutex::new(Some(conn)),
        })
    }

    fn with_conn<T>(&self, f: impl FnOnce(&Connection) -> Result<T, String>) -> Result<T, String> {
        let guard = self.conn.lock();
        let conn = guard
            .as_ref()
            .ok_or_else(|| "AttachmentStore is closed".to_string())?;
        f(conn)
    }

    pub fn store(
        &self,
        content: &[u8],
        filename: &str,
        mime_type: &str,
        source_doc_id: &str,
    ) -> Result<String, String> {
        let sha = sha256_hex(content);
        let blob_dir = self.base_dir.join(&sha[..2]);
        std::fs::create_dir_all(&blob_dir).map_err(|e| e.to_string())?;
        let blob_path = blob_dir.join(&sha);
        if !blob_path.exists() {
            std::fs::write(&blob_path, content).map_err(|e| e.to_string())?;
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                let _ = std::fs::set_permissions(&blob_path, std::fs::Permissions::from_mode(0o600));
            }
        }

        self.with_conn(|conn| {
            let existing: Option<String> = conn
                .query_row(
                    "SELECT source_doc_ids FROM attachments WHERE sha256 = ?1",
                    params![sha],
                    |r| r.get(0),
                )
                .ok();
            if let Some(raw_ids) = existing {
                let mut ids: Vec<String> = serde_json::from_str(&raw_ids).unwrap_or_default();
                if !source_doc_id.is_empty() && !ids.iter().any(|x| x == source_doc_id) {
                    ids.push(source_doc_id.to_string());
                }
                let ids_json = serde_json::to_string(&ids).unwrap_or_else(|_| "[]".into());
                conn.execute(
                    "UPDATE attachments SET source_doc_ids = ?1 WHERE sha256 = ?2",
                    params![ids_json, sha],
                )
                .map_err(|e| e.to_string())?;
            } else {
                let ids: Vec<String> = if source_doc_id.is_empty() {
                    Vec::new()
                } else {
                    vec![source_doc_id.to_string()]
                };
                let ids_json = serde_json::to_string(&ids).unwrap_or_else(|_| "[]".into());
                let now = SystemTime::now()
                    .duration_since(UNIX_EPOCH)
                    .unwrap_or_default()
                    .as_secs_f64();
                conn.execute(
                    "INSERT INTO attachments
                        (sha256, filename, mime_type, size_bytes, source_doc_ids, created_at)
                     VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
                    params![sha, filename, mime_type, content.len() as i64, ids_json, now],
                )
                .map_err(|e| e.to_string())?;
            }
            Ok(sha.clone())
        })
    }

    pub fn get_metadata(&self, sha: &str) -> Result<Option<AttachmentMetadata>, String> {
        self.with_conn(|conn| {
            let mut stmt = conn
                .prepare(
                    "SELECT sha256, filename, mime_type, size_bytes, source_doc_ids, created_at
                     FROM attachments WHERE sha256 = ?1",
                )
                .map_err(|e| e.to_string())?;
            let mut rows = stmt
                .query_map(params![sha], |r| {
                    let raw_ids: String = r.get(4)?;
                    Ok(AttachmentMetadata {
                        sha256: r.get(0)?,
                        filename: r.get(1)?,
                        mime_type: r.get(2)?,
                        size_bytes: r.get(3)?,
                        source_doc_ids: serde_json::from_str(&raw_ids).unwrap_or_default(),
                        created_at: r.get(5)?,
                    })
                })
                .map_err(|e| e.to_string())?;
            match rows.next() {
                Some(Ok(m)) => Ok(Some(m)),
                Some(Err(e)) => Err(e.to_string()),
                None => Ok(None),
            }
        })
    }

    pub fn get_content(&self, sha: &str) -> Result<Option<Vec<u8>>, String> {
        if sha.len() < 2 {
            return Ok(None);
        }
        let blob_path = self.base_dir.join(&sha[..2]).join(sha);
        if !blob_path.exists() {
            return Ok(None);
        }
        std::fs::read(&blob_path).map(Some).map_err(|e| e.to_string())
    }

    pub fn close(&self) {
        self.conn.lock().take();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_attachment_store_dedup() {
        let dir = std::env::temp_dir().join(format!(
            "edith_attach_{}",
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        let store = AttachmentStore::open(&dir).unwrap();
        let sha1 = store.store(b"hello blob", "a.txt", "text/plain", "d1").unwrap();
        let sha2 = store.store(b"hello blob", "b.txt", "text/plain", "d2").unwrap();
        assert_eq!(sha1, sha2);
        let meta = store.get_metadata(&sha1).unwrap().unwrap();
        assert_eq!(meta.source_doc_ids, vec!["d1", "d2"]);
        assert_eq!(store.get_content(&sha1).unwrap().unwrap(), b"hello blob");
        store.close();
        let _ = std::fs::remove_dir_all(&dir);
    }
}
