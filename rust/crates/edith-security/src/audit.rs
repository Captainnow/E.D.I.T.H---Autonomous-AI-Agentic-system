//! Audit logger — persist security events to SQLite with Merkle hash chain.

use crate::types::{ScanFinding, SecurityEvent, SecurityEventType};
use openjarvis_core::EdithError;
use rusqlite::Connection;
use sha2::{Digest, Sha256};
use std::collections::HashSet;
use std::path::{Path, PathBuf};

pub struct AuditLogger {
    conn: Option<Connection>,
    _db_path: PathBuf,
}

fn db_err(msg: impl ToString) -> EdithError {
    EdithError::Io(std::io::Error::other(msg.to_string()))
}

/// Format a float consistently with Python's `str(float)` for whole numbers
/// (e.g. `1000.0` -> `"1000.0"`, `1.5` -> `"1.5"`).
fn format_py_float(v: f64) -> String {
    if v.is_finite() && v.fract() == 0.0 {
        format!("{v:.1}")
    } else {
        format!("{v}")
    }
}

impl AuditLogger {
    fn conn(&self) -> Result<&Connection, EdithError> {
        self.conn
            .as_ref()
            .ok_or_else(|| db_err("Cannot operate on a closed database."))
    }

    pub fn new(db_path: &Path) -> Result<Self, EdithError> {
        let is_memory = db_path.as_os_str() == ":memory:";
        if !is_memory {
            if let Some(parent) = db_path.parent() {
                if !parent.as_os_str().is_empty() {
                    std::fs::create_dir_all(parent).map_err(EdithError::Io)?;
                }
            }
        }

        let conn = if is_memory {
            Connection::open_in_memory()
        } else {
            Connection::open(db_path)
        }
        .map_err(db_err)?;

        conn.execute_batch(
            "PRAGMA busy_timeout = 30000;
             CREATE TABLE IF NOT EXISTS security_events (
                id          INTEGER PRIMARY KEY,
                timestamp   REAL,
                event_type  TEXT,
                findings_json TEXT,
                content_preview TEXT,
                action_taken TEXT,
                row_hash    TEXT DEFAULT '',
                prev_hash   TEXT DEFAULT ''
            );",
        )
        .map_err(db_err)?;

        // Migrate legacy databases missing Merkle hash columns.
        let columns: HashSet<String> = {
            let mut stmt = conn
                .prepare("PRAGMA table_info(security_events)")
                .map_err(db_err)?;
            let rows = stmt
                .query_map([], |row| row.get::<_, String>(1))
                .map_err(db_err)?;
            let cols: HashSet<String> = rows.filter_map(Result::ok).collect();
            cols
        };
        if !columns.contains("row_hash") {
            conn.execute(
                "ALTER TABLE security_events ADD COLUMN row_hash TEXT DEFAULT ''",
                [],
            )
            .map_err(db_err)?;
        }
        if !columns.contains("prev_hash") {
            conn.execute(
                "ALTER TABLE security_events ADD COLUMN prev_hash TEXT DEFAULT ''",
                [],
            )
            .map_err(db_err)?;
        }

        Ok(Self {
            conn: Some(conn),
            _db_path: db_path.to_path_buf(),
        })
    }

    pub fn close(&mut self) {
        self.conn.take();
    }

    pub fn log(&self, event: &SecurityEvent) -> Result<(), EdithError> {
        let conn = self.conn()?;
        let findings_json = serde_json::to_string(&event.findings).unwrap_or_else(|_| "[]".into());
        let event_type_str = event.event_type.to_string();
        let ts_str = format_py_float(event.timestamp);

        // Serialize writers across both threads and independent connections.
        conn.execute_batch("BEGIN IMMEDIATE").map_err(db_err)?;
        let res = (|| {
            let prev_hash = conn
                .query_row(
                    "SELECT row_hash FROM security_events ORDER BY id DESC LIMIT 1",
                    [],
                    |row| row.get::<_, String>(0),
                )
                .unwrap_or_default();

            let hash_input = format!(
                "{prev_hash}|{ts_str}|{event_type_str}|{findings_json}|{}|{}",
                event.content_preview, event.action_taken
            );
            let row_hash = hex_sha256(&hash_input);

            conn.execute(
                "INSERT INTO security_events
                    (timestamp, event_type, findings_json, content_preview,
                     action_taken, row_hash, prev_hash)
                VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7)",
                rusqlite::params![
                    event.timestamp,
                    event_type_str,
                    findings_json,
                    event.content_preview,
                    event.action_taken,
                    row_hash,
                    prev_hash,
                ],
            )
            .map_err(db_err)?;
            conn.execute_batch("COMMIT").map_err(db_err)?;
            Ok(())
        })();
        if res.is_err() {
            let _ = conn.execute_batch("ROLLBACK");
        }
        res
    }

    pub fn tail_hash(&self) -> String {
        let Ok(conn) = self.conn() else {
            return String::new();
        };
        conn.query_row(
            "SELECT row_hash FROM security_events ORDER BY id DESC LIMIT 1",
            [],
            |row| row.get::<_, String>(0),
        )
        .unwrap_or_default()
    }

    /// Verify the Merkle hash chain integrity.
    /// Returns `(true, None)` if valid, or `(false, Some(row_id))` for first broken link.
    pub fn verify_chain(&self) -> Result<(bool, Option<i64>), EdithError> {
        let conn = self.conn()?;
        let mut stmt = conn
            .prepare(
                "SELECT id, timestamp, event_type, findings_json,
                        content_preview, action_taken, row_hash, prev_hash
                 FROM security_events ORDER BY id",
            )
            .map_err(db_err)?;

        let rows = stmt
            .query_map([], |row| {
                Ok((
                    row.get::<_, i64>(0)?,
                    row.get::<_, f64>(1)?,
                    row.get::<_, String>(2)?,
                    row.get::<_, String>(3)?,
                    row.get::<_, Option<String>>(4)?,
                    row.get::<_, Option<String>>(5)?,
                    row.get::<_, String>(6)?,
                    row.get::<_, String>(7)?,
                ))
            })
            .map_err(db_err)?;

        let mut expected_prev = String::new();

        for row_result in rows {
            let (rid, ts, etype, fj, preview, action, stored_hash, stored_prev) =
                row_result.map_err(db_err)?;

            if stored_hash.is_empty() {
                continue;
            }

            if stored_prev != expected_prev {
                return Ok((false, Some(rid)));
            }

            let preview_s = preview.unwrap_or_default();
            let action_s = action.unwrap_or_default();
            let hash_input = format!(
                "{stored_prev}|{}|{etype}|{fj}|{preview_s}|{action_s}",
                format_py_float(ts)
            );
            let computed = hex_sha256(&hash_input);
            if computed != stored_hash {
                // Fallback for chains written with legacy Rust float formatting (no `.0`).
                let legacy_input = format!("{stored_prev}|{ts}|{etype}|{fj}|{preview_s}|{action_s}");
                if hex_sha256(&legacy_input) != stored_hash {
                    return Ok((false, Some(rid)));
                }
            }
            expected_prev = stored_hash;
        }

        Ok((true, None))
    }

    pub fn count(&self) -> i64 {
        let Ok(conn) = self.conn() else {
            return 0;
        };
        conn.query_row("SELECT COUNT(*) FROM security_events", [], |row| row.get(0))
            .unwrap_or(0)
    }

    pub fn query(
        &self,
        event_type: Option<&str>,
        since: Option<f64>,
        limit: usize,
    ) -> Result<Vec<SecurityEvent>, EdithError> {
        let conn = self.conn()?;
        let mut sql = String::from(
            "SELECT timestamp, event_type, findings_json, content_preview, action_taken
             FROM security_events WHERE 1=1",
        );
        let mut params: Vec<Box<dyn rusqlite::types::ToSql>> = Vec::new();

        if let Some(et) = event_type {
            sql.push_str(" AND event_type = ?");
            params.push(Box::new(et.to_string()));
        }
        if let Some(s) = since {
            sql.push_str(" AND timestamp >= ?");
            params.push(Box::new(s));
        }
        sql.push_str(" ORDER BY timestamp DESC LIMIT ?");
        params.push(Box::new(limit as i64));

        let param_refs: Vec<&dyn rusqlite::types::ToSql> =
            params.iter().map(|p| p.as_ref()).collect();

        let mut stmt = conn.prepare(&sql).map_err(db_err)?;

        let rows = stmt
            .query_map(param_refs.as_slice(), |row| {
                Ok((
                    row.get::<_, f64>(0)?,
                    row.get::<_, String>(1)?,
                    row.get::<_, Option<String>>(2)?,
                    row.get::<_, Option<String>>(3)?,
                    row.get::<_, Option<String>>(4)?,
                ))
            })
            .map_err(db_err)?;

        let mut events = Vec::new();
        for row_result in rows {
            let (ts, etype, findings_json, preview, action) = row_result.map_err(db_err)?;

            let findings: Vec<ScanFinding> = findings_json
                .as_deref()
                .and_then(|s| serde_json::from_str(s).ok())
                .unwrap_or_default();

            let parsed_type = etype
                .parse::<SecurityEventType>()
                .unwrap_or(SecurityEventType::SecretDetected);

            events.push(SecurityEvent {
                event_type: parsed_type,
                timestamp: ts,
                findings,
                content_preview: preview.unwrap_or_default(),
                action_taken: action.unwrap_or_default(),
            });
        }

        Ok(events)
    }
}

fn hex_sha256(input: &str) -> String {
    let mut hasher = Sha256::new();
    hasher.update(input.as_bytes());
    let digest = hasher.finalize();
    let mut encoded = String::with_capacity(digest.len() * 2);
    const HEX: &[u8; 16] = b"0123456789abcdef";
    for byte in digest.iter().copied() {
        encoded.push(HEX[(byte >> 4) as usize] as char);
        encoded.push(HEX[(byte & 0x0f) as usize] as char);
    }
    encoded
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::types::ThreatLevel;

    #[test]
    fn test_audit_log_and_verify() {
        let dir = tempfile::tempdir().unwrap();
        let db_path = dir.path().join("test_audit.db");
        let logger = AuditLogger::new(&db_path).unwrap();

        let event = SecurityEvent {
            event_type: SecurityEventType::SecretDetected,
            timestamp: 1000.0,
            findings: vec![ScanFinding {
                pattern_name: "openai_key".into(),
                matched_text: "sk-test123".into(),
                threat_level: ThreatLevel::Critical,
                start: 0,
                end: 10,
                description: "OpenAI API key".into(),
            }],
            content_preview: "test".into(),
            action_taken: "warn".into(),
        };
        logger.log(&event).unwrap();

        assert_eq!(logger.count(), 1);
        let (valid, _) = logger.verify_chain().unwrap();
        assert!(valid);

        let queried = logger.query(Some("secret_detected"), None, 10).unwrap();
        assert_eq!(queried.len(), 1);
        assert_eq!(queried[0].event_type, SecurityEventType::SecretDetected);
    }

    #[test]
    fn test_audit_chain_integrity_and_event_types() {
        let dir = tempfile::tempdir().unwrap();
        let db_path = dir.path().join("test_chain.db");
        let logger = AuditLogger::new(&db_path).unwrap();

        let types = [
            SecurityEventType::SecretDetected,
            SecurityEventType::PiiDetected,
            SecurityEventType::SensitiveFileBlocked,
            SecurityEventType::ToolBlocked,
            SecurityEventType::ToolExecuted,
        ];
        for (i, et) in types.iter().enumerate() {
            let event = SecurityEvent {
                event_type: *et,
                timestamp: 1000.0 + i as f64,
                findings: vec![],
                content_preview: format!("event {i}"),
                action_taken: "warn".into(),
            };
            logger.log(&event).unwrap();
        }

        assert_eq!(logger.count(), 5);
        let (valid, _) = logger.verify_chain().unwrap();
        assert!(valid);
        let pii = logger.query(Some("pii_detected"), None, 10).unwrap();
        assert_eq!(pii.len(), 1);
        assert_eq!(pii[0].event_type, SecurityEventType::PiiDetected);
        let tools = logger.query(Some("tool_executed"), None, 10).unwrap();
        assert_eq!(tools.len(), 1);
        assert_eq!(tools[0].event_type, SecurityEventType::ToolExecuted);
    }
}
