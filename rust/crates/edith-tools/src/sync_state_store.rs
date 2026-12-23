//! SyncStateStore — SQLite checkpoint store for connector SyncEngine.

use parking_lot::Mutex;
use rusqlite::{params, Connection};
use serde::{Deserialize, Serialize};
use std::path::Path;

const CREATE_STATE_TABLE: &str = "
CREATE TABLE IF NOT EXISTS sync_state (
    connector_id  TEXT PRIMARY KEY,
    items_synced  INTEGER NOT NULL DEFAULT 0,
    cursor        TEXT,
    last_sync     TEXT,
    error         TEXT
);
";

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SyncCheckpoint {
    pub items_synced: i64,
    pub cursor: Option<String>,
    pub last_sync: Option<String>,
    pub error: Option<String>,
}

pub struct SyncStateStore {
    conn: Mutex<Option<Connection>>,
}

impl SyncStateStore {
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
        conn.execute_batch(CREATE_STATE_TABLE)
            .map_err(|e| e.to_string())?;
        Ok(Self {
            conn: Mutex::new(Some(conn)),
        })
    }

    fn with_conn<T>(&self, f: impl FnOnce(&Connection) -> Result<T, String>) -> Result<T, String> {
        let guard = self.conn.lock();
        let conn = guard
            .as_ref()
            .ok_or_else(|| "SyncStateStore is closed".to_string())?;
        f(conn)
    }

    pub fn get_checkpoint(&self, connector_id: &str) -> Result<Option<SyncCheckpoint>, String> {
        self.with_conn(|conn| {
            let mut stmt = conn
                .prepare(
                    "SELECT items_synced, cursor, last_sync, error
                     FROM sync_state WHERE connector_id = ?1",
                )
                .map_err(|e| e.to_string())?;
            let mut rows = stmt
                .query_map(params![connector_id], |r| {
                    Ok(SyncCheckpoint {
                        items_synced: r.get(0)?,
                        cursor: r.get(1)?,
                        last_sync: r.get(2)?,
                        error: r.get(3)?,
                    })
                })
                .map_err(|e| e.to_string())?;
            match rows.next() {
                Some(Ok(c)) => Ok(Some(c)),
                Some(Err(e)) => Err(e.to_string()),
                None => Ok(None),
            }
        })
    }

    pub fn save_checkpoint(
        &self,
        connector_id: &str,
        items_synced: i64,
        cursor: Option<&str>,
        error: Option<&str>,
        last_sync: Option<&str>,
    ) -> Result<(), String> {
        self.with_conn(|conn| {
            conn.execute(
                "INSERT INTO sync_state (connector_id, items_synced, cursor, last_sync, error)
                 VALUES (?1, ?2, ?3, ?4, ?5)
                 ON CONFLICT(connector_id) DO UPDATE SET
                     items_synced = excluded.items_synced,
                     cursor       = excluded.cursor,
                     last_sync    = COALESCE(excluded.last_sync, sync_state.last_sync),
                     error        = excluded.error",
                params![connector_id, items_synced, cursor, last_sync, error],
            )
            .map_err(|e| e.to_string())?;
            Ok(())
        })
    }

    pub fn restore_checkpoint(
        &self,
        connector_id: &str,
        checkpoint: Option<&SyncCheckpoint>,
    ) -> Result<(), String> {
        let Some(cp) = checkpoint else {
            return self.reset_checkpoint(connector_id);
        };
        self.with_conn(|conn| {
            conn.execute(
                "INSERT INTO sync_state (connector_id, items_synced, cursor, last_sync, error)
                 VALUES (?1, ?2, ?3, ?4, ?5)
                 ON CONFLICT(connector_id) DO UPDATE SET
                     items_synced = excluded.items_synced,
                     cursor       = excluded.cursor,
                     last_sync    = excluded.last_sync,
                     error        = excluded.error",
                params![
                    connector_id,
                    cp.items_synced,
                    cp.cursor,
                    cp.last_sync,
                    cp.error
                ],
            )
            .map_err(|e| e.to_string())?;
            Ok(())
        })
    }

    pub fn reset_checkpoint(&self, connector_id: &str) -> Result<(), String> {
        self.with_conn(|conn| {
            conn.execute(
                "DELETE FROM sync_state WHERE connector_id = ?1",
                params![connector_id],
            )
            .map_err(|e| e.to_string())?;
            Ok(())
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
    fn test_sync_state_store_preserves_watermark() {
        let store = SyncStateStore::open(Path::new(":memory:")).unwrap();
        store
            .save_checkpoint("gmail", 10, Some("c1"), None, Some("2026-01-01T00:00:00+00:00"))
            .unwrap();
        store
            .save_checkpoint("gmail", 15, Some("c2"), Some("boom"), None)
            .unwrap();
        let cp = store.get_checkpoint("gmail").unwrap().unwrap();
        assert_eq!(cp.items_synced, 15);
        assert_eq!(cp.last_sync.as_deref(), Some("2026-01-01T00:00:00+00:00"));
        assert_eq!(cp.error.as_deref(), Some("boom"));
        store.reset_checkpoint("gmail").unwrap();
        assert!(store.get_checkpoint("gmail").unwrap().is_none());
    }
}
