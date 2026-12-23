//! ApprovalStore — SQLite-backed store for proactive agent action approvals.

use parking_lot::Mutex;
use rusqlite::{params, Connection};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value as JsonValue};
use std::collections::HashSet;
use std::path::Path;

const SCHEMA_SQL: &str = "
CREATE TABLE IF NOT EXISTS pending_actions (
    id TEXT PRIMARY KEY,
    action_type TEXT NOT NULL,
    description TEXT NOT NULL,
    payload TEXT NOT NULL,
    permission_key TEXT NOT NULL,
    tier TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    notification_sent INTEGER NOT NULL DEFAULT 0,
    decision_at TEXT
);
CREATE TABLE IF NOT EXISTS permission_memory (
    permission_key TEXT PRIMARY KEY,
    decision TEXT NOT NULL,
    times_approved INTEGER NOT NULL DEFAULT 0,
    times_denied INTEGER NOT NULL DEFAULT 0,
    last_updated TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT ''
);
";

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PendingAction {
    pub id: String,
    pub action_type: String,
    pub description: String,
    pub payload: Map<String, JsonValue>,
    pub permission_key: String,
    pub tier: String,
    pub status: String,
    pub created_at: String,
    pub expires_at: String,
    pub notification_sent: bool,
    pub decision_at: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PermissionRule {
    pub permission_key: String,
    pub decision: String,
    pub times_approved: i64,
    pub times_denied: i64,
    pub last_updated: String,
    pub notes: String,
}

fn read_action(row: &rusqlite::Row<'_>) -> rusqlite::Result<PendingAction> {
    let payload_raw: String = row.get(3)?;
    let payload: Map<String, JsonValue> = if payload_raw.is_empty() {
        Map::new()
    } else {
        serde_json::from_str(&payload_raw).unwrap_or_default()
    };
    let notif: i64 = row.get(9)?;
    Ok(PendingAction {
        id: row.get(0)?,
        action_type: row.get(1)?,
        description: row.get(2)?,
        payload,
        permission_key: row.get(4)?,
        tier: row.get(5)?,
        status: row.get(6)?,
        created_at: row.get::<_, Option<String>>(7)?.unwrap_or_default(),
        expires_at: row.get::<_, Option<String>>(8)?.unwrap_or_default(),
        notification_sent: notif != 0,
        decision_at: row.get(10)?,
    })
}

fn read_rule(row: &rusqlite::Row<'_>) -> rusqlite::Result<PermissionRule> {
    Ok(PermissionRule {
        permission_key: row.get(0)?,
        decision: row.get(1)?,
        times_approved: row.get(2)?,
        times_denied: row.get(3)?,
        last_updated: row.get::<_, Option<String>>(4)?.unwrap_or_default(),
        notes: row.get::<_, Option<String>>(5)?.unwrap_or_default(),
    })
}

pub struct ApprovalStore {
    conn: Mutex<Option<Connection>>,
}

impl ApprovalStore {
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
        conn.execute_batch(SCHEMA_SQL).map_err(|e| e.to_string())?;
        Ok(Self {
            conn: Mutex::new(Some(conn)),
        })
    }

    fn with_conn<T>(&self, f: impl FnOnce(&Connection) -> Result<T, String>) -> Result<T, String> {
        let guard = self.conn.lock();
        let conn = guard
            .as_ref()
            .ok_or_else(|| "ApprovalStore is closed".to_string())?;
        f(conn)
    }

    pub fn save_action(&self, action: &PendingAction) -> Result<(), String> {
        let payload_json =
            serde_json::to_string(&action.payload).unwrap_or_else(|_| "{}".into());
        self.with_conn(|conn| {
            conn.execute(
                "INSERT OR REPLACE INTO pending_actions
                    (id, action_type, description, payload, permission_key,
                     tier, status, created_at, expires_at, notification_sent, decision_at)
                 VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11)",
                params![
                    action.id,
                    action.action_type,
                    action.description,
                    payload_json,
                    action.permission_key,
                    action.tier,
                    action.status,
                    action.created_at,
                    action.expires_at,
                    if action.notification_sent { 1 } else { 0 },
                    action.decision_at,
                ],
            )
            .map_err(|e| e.to_string())?;
            Ok(())
        })
    }

    pub fn get_action(&self, action_id: &str) -> Result<Option<PendingAction>, String> {
        self.with_conn(|conn| {
            let mut stmt = conn
                .prepare(
                    "SELECT id, action_type, description, payload, permission_key,
                            tier, status, created_at, expires_at, notification_sent, decision_at
                     FROM pending_actions WHERE id = ?1",
                )
                .map_err(|e| e.to_string())?;
            let mut rows = stmt
                .query_map(params![action_id], read_action)
                .map_err(|e| e.to_string())?;
            match rows.next() {
                Some(Ok(a)) => Ok(Some(a)),
                Some(Err(e)) => Err(e.to_string()),
                None => Ok(None),
            }
        })
    }

    pub fn list_pending(&self, now_iso: &str) -> Result<Vec<PendingAction>, String> {
        self.with_conn(|conn| {
            let mut stmt = conn
                .prepare(
                    "SELECT id, action_type, description, payload, permission_key,
                            tier, status, created_at, expires_at, notification_sent, decision_at
                     FROM pending_actions WHERE status = 'pending' AND expires_at > ?1
                     ORDER BY created_at",
                )
                .map_err(|e| e.to_string())?;
            let rows = stmt
                .query_map(params![now_iso], read_action)
                .map_err(|e| e.to_string())?;
            let mut out = Vec::new();
            for r in rows {
                out.push(r.map_err(|e| e.to_string())?);
            }
            Ok(out)
        })
    }

    pub fn list_approved(&self) -> Result<Vec<PendingAction>, String> {
        self.with_conn(|conn| {
            let mut stmt = conn
                .prepare(
                    "SELECT id, action_type, description, payload, permission_key,
                            tier, status, created_at, expires_at, notification_sent, decision_at
                     FROM pending_actions WHERE status = 'approved' ORDER BY created_at",
                )
                .map_err(|e| e.to_string())?;
            let rows = stmt.query_map([], read_action).map_err(|e| e.to_string())?;
            let mut out = Vec::new();
            for r in rows {
                out.push(r.map_err(|e| e.to_string())?);
            }
            Ok(out)
        })
    }

    pub fn update_status(
        &self,
        action_id: &str,
        status: &str,
        decision_at: &str,
        notification_sent: Option<bool>,
    ) -> Result<(), String> {
        self.with_conn(|conn| {
            if let Some(notif) = notification_sent {
                conn.execute(
                    "UPDATE pending_actions SET status = ?1, decision_at = ?2,
                            notification_sent = ?3 WHERE id = ?4",
                    params![status, decision_at, if notif { 1 } else { 0 }, action_id],
                )
                .map_err(|e| e.to_string())?;
            } else {
                conn.execute(
                    "UPDATE pending_actions SET status = ?1, decision_at = ?2 WHERE id = ?3",
                    params![status, decision_at, action_id],
                )
                .map_err(|e| e.to_string())?;
            }
            Ok(())
        })
    }

    pub fn expire_stale(&self, now_iso: &str) -> Result<usize, String> {
        self.with_conn(|conn| {
            conn.execute(
                "UPDATE pending_actions SET status = 'expired'
                 WHERE status = 'pending' AND expires_at <= ?1",
                params![now_iso],
            )
            .map_err(|e| e.to_string())
        })
    }

    pub fn get_permission(&self, permission_key: &str) -> Result<Option<PermissionRule>, String> {
        self.with_conn(|conn| {
            let mut stmt = conn
                .prepare(
                    "SELECT permission_key, decision, times_approved, times_denied,
                            last_updated, notes
                     FROM permission_memory WHERE permission_key = ?1",
                )
                .map_err(|e| e.to_string())?;
            let mut rows = stmt
                .query_map(params![permission_key], read_rule)
                .map_err(|e| e.to_string())?;
            match rows.next() {
                Some(Ok(r)) => Ok(Some(r)),
                Some(Err(e)) => Err(e.to_string()),
                None => Ok(None),
            }
        })
    }

    pub fn set_permission(
        &self,
        permission_key: &str,
        decision: &str,
        approved: bool,
        now_iso: &str,
        notes: &str,
    ) -> Result<(), String> {
        self.with_conn(|conn| {
            let existing: Option<(i64, i64, String)> = conn
                .query_row(
                    "SELECT times_approved, times_denied, notes
                     FROM permission_memory WHERE permission_key = ?1",
                    params![permission_key],
                    |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
                )
                .ok();
            if let Some((ta, td, old_notes)) = existing {
                let new_notes = if notes.is_empty() {
                    old_notes
                } else {
                    notes.to_string()
                };
                conn.execute(
                    "UPDATE permission_memory SET decision = ?1, times_approved = ?2,
                            times_denied = ?3, last_updated = ?4, notes = ?5
                     WHERE permission_key = ?6",
                    params![
                        decision,
                        ta + if approved { 1 } else { 0 },
                        td + if approved { 0 } else { 1 },
                        now_iso,
                        new_notes,
                        permission_key,
                    ],
                )
                .map_err(|e| e.to_string())?;
            } else {
                conn.execute(
                    "INSERT INTO permission_memory
                        (permission_key, decision, times_approved, times_denied,
                         last_updated, notes)
                     VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
                    params![
                        permission_key,
                        decision,
                        if approved { 1 } else { 0 },
                        if approved { 0 } else { 1 },
                        now_iso,
                        notes,
                    ],
                )
                .map_err(|e| e.to_string())?;
            }
            Ok(())
        })
    }

    pub fn clear_permission(&self, permission_key: &str) -> Result<(), String> {
        self.with_conn(|conn| {
            conn.execute(
                "DELETE FROM permission_memory WHERE permission_key = ?1",
                params![permission_key],
            )
            .map_err(|e| e.to_string())?;
            Ok(())
        })
    }

    pub fn list_permissions(&self) -> Result<Vec<PermissionRule>, String> {
        self.with_conn(|conn| {
            let mut stmt = conn
                .prepare(
                    "SELECT permission_key, decision, times_approved, times_denied,
                            last_updated, notes
                     FROM permission_memory ORDER BY last_updated DESC",
                )
                .map_err(|e| e.to_string())?;
            let rows = stmt.query_map([], read_rule).map_err(|e| e.to_string())?;
            let mut out = Vec::new();
            for r in rows {
                out.push(r.map_err(|e| e.to_string())?);
            }
            Ok(out)
        })
    }

    pub fn get_seen_ids(&self) -> Result<Vec<String>, String> {
        self.with_conn(|conn| {
            let mut stmt = conn
                .prepare("SELECT payload FROM pending_actions")
                .map_err(|e| e.to_string())?;
            let rows = stmt
                .query_map([], |r| r.get::<_, Option<String>>(0))
                .map_err(|e| e.to_string())?;
            let mut seen = HashSet::new();
            for r in rows {
                let raw = r.map_err(|e| e.to_string())?.unwrap_or_default();
                let Ok(JsonValue::Object(map)) = serde_json::from_str::<JsonValue>(&raw) else {
                    continue;
                };
                if let Some(JsonValue::String(doc_id)) = map.get("doc_id") {
                    if !doc_id.is_empty() {
                        seen.insert(doc_id.clone());
                    }
                }
                if let Some(JsonValue::String(msg_id)) = map.get("message_id") {
                    if !msg_id.is_empty() {
                        seen.insert(format!("gmail:{msg_id}"));
                    }
                }
            }
            Ok(seen.into_iter().collect())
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
    fn test_approval_store_roundtrip() {
        let store = ApprovalStore::open(Path::new(":memory:")).unwrap();
        let mut payload = Map::new();
        payload.insert("doc_id".into(), JsonValue::String("d1".into()));
        let action = PendingAction {
            id: "a1".into(),
            action_type: "email_delete".into(),
            description: "Delete spam".into(),
            payload,
            permission_key: "email_delete:domain:x.com".into(),
            tier: "low".into(),
            status: "pending".into(),
            created_at: "2026-01-01T00:00:00+00:00".into(),
            expires_at: "2026-01-02T00:00:00+00:00".into(),
            notification_sent: false,
            decision_at: None,
        };
        store.save_action(&action).unwrap();
        assert_eq!(store.list_pending("2026-01-01T12:00:00+00:00").unwrap().len(), 1);
        assert_eq!(store.expire_stale("2026-01-03T00:00:00+00:00").unwrap(), 1);
        assert_eq!(store.get_seen_ids().unwrap(), vec!["d1"]);

        store
            .set_permission("k1", "always_approve", true, "2026-01-01T00:00:00+00:00", "ok")
            .unwrap();
        store
            .set_permission("k1", "always_deny", false, "2026-01-01T01:00:00+00:00", "")
            .unwrap();
        let rule = store.get_permission("k1").unwrap().unwrap();
        assert_eq!(rule.times_approved, 1);
        assert_eq!(rule.times_denied, 1);
        assert_eq!(rule.notes, "ok");
    }
}
