//! ChannelSessionStore — SQLite-backed per-sender, per-channel session store.

use rusqlite::{params, Connection};
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::path::Path;
use std::sync::Mutex;

const MAX_HISTORY_TURNS: usize = 20;

const SCHEMA_SQL: &str = "
CREATE TABLE IF NOT EXISTS channel_sessions (
    sender_id                      TEXT    NOT NULL,
    channel_type                   TEXT    NOT NULL,
    conversation_history           TEXT    NOT NULL DEFAULT '[]',
    preferred_notification_channel TEXT,
    pending_response               TEXT,
    created_at                     TIMESTAMP DEFAULT (datetime('now')),
    updated_at                     TIMESTAMP DEFAULT (datetime('now')),
    PRIMARY KEY (sender_id, channel_type)
);
CREATE INDEX IF NOT EXISTS idx_sessions_updated_at
    ON channel_sessions (updated_at);
";

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChannelSession {
    pub sender_id: String,
    pub channel_type: String,
    pub conversation_history: Vec<serde_json::Value>,
    pub preferred_notification_channel: Option<String>,
    pub pending_response: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct NotificationTarget {
    pub sender_id: String,
    pub channel_type: String,
    pub preferred_notification_channel: String,
}

pub struct ChannelSessionStore {
    conn: Mutex<Option<Connection>>,
}

impl ChannelSessionStore {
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
        conn.execute_batch("PRAGMA busy_timeout=5000;")
            .map_err(|e| e.to_string())?;
        conn.execute_batch(SCHEMA_SQL).map_err(|e| e.to_string())?;
        Ok(Self {
            conn: Mutex::new(Some(conn)),
        })
    }

    fn with_conn<T>(&self, f: impl FnOnce(&Connection) -> Result<T, String>) -> Result<T, String> {
        let guard = self.conn.lock().map_err(|e| e.to_string())?;
        let conn = guard
            .as_ref()
            .ok_or_else(|| "ChannelSessionStore is closed".to_string())?;
        f(conn)
    }

    pub fn get_or_create(
        &self,
        sender_id: &str,
        channel_type: &str,
    ) -> Result<ChannelSession, String> {
        self.with_conn(|conn| {
            let existing: Option<(String, Option<String>, Option<String>)> = conn
                .query_row(
                    "SELECT conversation_history, preferred_notification_channel, pending_response
                     FROM channel_sessions WHERE sender_id = ?1 AND channel_type = ?2",
                    params![sender_id, channel_type],
                    |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
                )
                .ok();
            if let Some((hist_raw, pref, pending)) = existing {
                let history: Vec<serde_json::Value> =
                    serde_json::from_str(&hist_raw).unwrap_or_default();
                return Ok(ChannelSession {
                    sender_id: sender_id.to_string(),
                    channel_type: channel_type.to_string(),
                    conversation_history: history,
                    preferred_notification_channel: pref,
                    pending_response: pending,
                });
            }
            conn.execute(
                "INSERT INTO channel_sessions (sender_id, channel_type) VALUES (?1, ?2)",
                params![sender_id, channel_type],
            )
            .map_err(|e| e.to_string())?;
            Ok(ChannelSession {
                sender_id: sender_id.to_string(),
                channel_type: channel_type.to_string(),
                conversation_history: Vec::new(),
                preferred_notification_channel: None,
                pending_response: None,
            })
        })
    }

    pub fn append_message(
        &self,
        sender_id: &str,
        channel_type: &str,
        role: &str,
        content: &str,
    ) -> Result<(), String> {
        self.with_conn(|conn| {
            conn.execute_batch("BEGIN IMMEDIATE")
                .map_err(|e| e.to_string())?;
            let res = (|| {
                let hist_raw: Option<String> = conn
                    .query_row(
                        "SELECT conversation_history FROM channel_sessions
                         WHERE sender_id = ?1 AND channel_type = ?2",
                        params![sender_id, channel_type],
                        |r| r.get(0),
                    )
                    .ok();
                let Some(hist_raw) = hist_raw else {
                    conn.execute_batch("ROLLBACK").map_err(|e| e.to_string())?;
                    return Ok(());
                };
                let mut history: Vec<serde_json::Value> =
                    serde_json::from_str(&hist_raw).unwrap_or_default();
                history.push(json!({"role": role, "content": content}));
                if history.len() > MAX_HISTORY_TURNS {
                    let drop_n = history.len() - MAX_HISTORY_TURNS;
                    history.drain(0..drop_n);
                }
                let updated = serde_json::to_string(&history).unwrap_or_else(|_| "[]".into());
                conn.execute(
                    "UPDATE channel_sessions
                     SET conversation_history = ?1, updated_at = datetime('now')
                     WHERE sender_id = ?2 AND channel_type = ?3",
                    params![updated, sender_id, channel_type],
                )
                .map_err(|e| e.to_string())?;
                conn.execute_batch("COMMIT").map_err(|e| e.to_string())?;
                Ok(())
            })();
            if res.is_err() {
                let _ = conn.execute_batch("ROLLBACK");
            }
            res
        })
    }

    pub fn set_notification_preference(
        &self,
        sender_id: &str,
        channel_type: &str,
        preferred: &str,
    ) -> Result<(), String> {
        self.with_conn(|conn| {
            conn.execute(
                "UPDATE channel_sessions
                 SET preferred_notification_channel = ?1, updated_at = datetime('now')
                 WHERE sender_id = ?2 AND channel_type = ?3",
                params![preferred, sender_id, channel_type],
            )
            .map_err(|e| e.to_string())?;
            Ok(())
        })
    }

    pub fn set_pending_response(
        &self,
        sender_id: &str,
        channel_type: &str,
        response: Option<&str>,
    ) -> Result<(), String> {
        self.with_conn(|conn| {
            conn.execute(
                "UPDATE channel_sessions
                 SET pending_response = ?1, updated_at = datetime('now')
                 WHERE sender_id = ?2 AND channel_type = ?3",
                params![response, sender_id, channel_type],
            )
            .map_err(|e| e.to_string())?;
            Ok(())
        })
    }

    pub fn expire_sessions(&self, max_age_hours: i64) -> Result<usize, String> {
        self.with_conn(|conn| {
            let offset = format!("-{max_age_hours}");
            conn.execute(
                "UPDATE channel_sessions
                 SET conversation_history = '[]', pending_response = NULL
                 WHERE updated_at < datetime('now', ?1 || ' hours')",
                params![offset],
            )
            .map_err(|e| e.to_string())
        })
    }

    pub fn get_last_active_channel(&self, sender_id: &str) -> Result<Option<String>, String> {
        self.with_conn(|conn| {
            let mut stmt = conn
                .prepare(
                    "SELECT channel_type FROM channel_sessions
                     WHERE sender_id = ?1 ORDER BY updated_at DESC LIMIT 1",
                )
                .map_err(|e| e.to_string())?;
            let mut rows = stmt
                .query_map(params![sender_id], |r| r.get::<_, String>(0))
                .map_err(|e| e.to_string())?;
            match rows.next() {
                Some(Ok(ch)) => Ok(Some(ch)),
                Some(Err(e)) => Err(e.to_string()),
                None => Ok(None),
            }
        })
    }

    pub fn get_notification_targets(&self) -> Result<Vec<NotificationTarget>, String> {
        self.with_conn(|conn| {
            let mut stmt = conn
                .prepare(
                    "SELECT sender_id, channel_type, preferred_notification_channel
                     FROM channel_sessions
                     WHERE preferred_notification_channel IS NOT NULL",
                )
                .map_err(|e| e.to_string())?;
            let rows = stmt
                .query_map([], |r| {
                    Ok(NotificationTarget {
                        sender_id: r.get(0)?,
                        channel_type: r.get(1)?,
                        preferred_notification_channel: r.get(2)?,
                    })
                })
                .map_err(|e| e.to_string())?;
            let mut out = Vec::new();
            for r in rows {
                out.push(r.map_err(|e| e.to_string())?);
            }
            Ok(out)
        })
    }

    pub fn close(&self) {
        if let Ok(mut guard) = self.conn.lock() {
            guard.take();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_channel_session_store_caps_history() {
        let store = ChannelSessionStore::open(Path::new(":memory:")).unwrap();
        let s = store.get_or_create("u1", "slack").unwrap();
        assert!(s.conversation_history.is_empty());
        for i in 0..25 {
            store
                .append_message("u1", "slack", "user", &format!("m{i}"))
                .unwrap();
        }
        let s2 = store.get_or_create("u1", "slack").unwrap();
        assert_eq!(s2.conversation_history.len(), 20);
        assert_eq!(s2.conversation_history[0]["content"], "m5");
    }
}
