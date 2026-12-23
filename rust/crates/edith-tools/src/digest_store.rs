//! DigestStore — SQLite-backed storage for pre-computed morning digest artifacts.

use parking_lot::Mutex;
use rusqlite::{params, Connection};
use serde::{Deserialize, Serialize};
use std::collections::HashSet;
use std::path::Path;

const SCHEMA_SQL: &str = "
CREATE TABLE IF NOT EXISTS digests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    audio_path TEXT NOT NULL,
    sections TEXT NOT NULL,
    sources_used TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    model_used TEXT NOT NULL,
    voice_used TEXT NOT NULL,
    quality_score REAL NOT NULL DEFAULT 0.0,
    evaluator_feedback TEXT NOT NULL DEFAULT ''
);
";

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DigestArtifactRow {
    pub text: String,
    pub audio_path: String,
    pub sections: serde_json::Map<String, serde_json::Value>,
    pub sources_used: Vec<String>,
    pub generated_at: String,
    pub model_used: String,
    pub voice_used: String,
    #[serde(default)]
    pub quality_score: f64,
    #[serde(default)]
    pub evaluator_feedback: String,
}

fn read_row(r: &rusqlite::Row<'_>) -> rusqlite::Result<DigestArtifactRow> {
    let sections_raw: String = r.get(2)?;
    let sources_raw: String = r.get(3)?;
    Ok(DigestArtifactRow {
        text: r.get(0)?,
        audio_path: r.get(1)?,
        sections: serde_json::from_str(&sections_raw).unwrap_or_default(),
        sources_used: serde_json::from_str(&sources_raw).unwrap_or_default(),
        generated_at: r.get(4)?,
        model_used: r.get(5)?,
        voice_used: r.get(6)?,
        quality_score: r.get(7).unwrap_or(0.0),
        evaluator_feedback: r.get(8).unwrap_or_default(),
    })
}

pub struct DigestStore {
    conn: Mutex<Option<Connection>>,
}

impl DigestStore {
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

        let existing: HashSet<String> = {
            let mut stmt = conn
                .prepare("PRAGMA table_info(digests)")
                .map_err(|e| e.to_string())?;
            let rows = stmt
                .query_map([], |r| r.get::<_, String>(1))
                .map_err(|e| e.to_string())?;
            let cols: HashSet<String> = rows.filter_map(Result::ok).collect();
            cols
        };
        if !existing.contains("quality_score") {
            conn.execute(
                "ALTER TABLE digests ADD COLUMN quality_score REAL NOT NULL DEFAULT 0.0",
                [],
            )
            .map_err(|e| e.to_string())?;
        }
        if !existing.contains("evaluator_feedback") {
            conn.execute(
                "ALTER TABLE digests ADD COLUMN evaluator_feedback TEXT NOT NULL DEFAULT ''",
                [],
            )
            .map_err(|e| e.to_string())?;
        }

        Ok(Self {
            conn: Mutex::new(Some(conn)),
        })
    }

    fn with_conn<T>(&self, f: impl FnOnce(&Connection) -> Result<T, String>) -> Result<T, String> {
        let guard = self.conn.lock();
        let conn = guard
            .as_ref()
            .ok_or_else(|| "DigestStore is closed".to_string())?;
        f(conn)
    }

    pub fn save(&self, row: &DigestArtifactRow) -> Result<(), String> {
        let sections_json =
            serde_json::to_string(&row.sections).unwrap_or_else(|_| "{}".into());
        let sources_json =
            serde_json::to_string(&row.sources_used).unwrap_or_else(|_| "[]".into());
        self.with_conn(|conn| {
            conn.execute(
                "INSERT INTO digests
                    (text, audio_path, sections, sources_used, generated_at,
                     model_used, voice_used, quality_score, evaluator_feedback)
                 VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9)",
                params![
                    row.text,
                    row.audio_path,
                    sections_json,
                    sources_json,
                    row.generated_at,
                    row.model_used,
                    row.voice_used,
                    row.quality_score,
                    row.evaluator_feedback,
                ],
            )
            .map_err(|e| e.to_string())?;
            Ok(())
        })
    }

    pub fn get_latest(&self) -> Result<Option<DigestArtifactRow>, String> {
        self.with_conn(|conn| {
            let mut stmt = conn
                .prepare(
                    "SELECT text, audio_path, sections, sources_used, generated_at,
                            model_used, voice_used, quality_score, evaluator_feedback
                     FROM digests ORDER BY id DESC LIMIT 1",
                )
                .map_err(|e| e.to_string())?;
            let mut rows = stmt.query_map([], read_row).map_err(|e| e.to_string())?;
            match rows.next() {
                Some(Ok(r)) => Ok(Some(r)),
                Some(Err(e)) => Err(e.to_string()),
                None => Ok(None),
            }
        })
    }

    pub fn get_by_date_prefix(&self, date_prefix: &str) -> Result<Option<DigestArtifactRow>, String> {
        let pattern = format!("{date_prefix}%");
        self.with_conn(|conn| {
            let mut stmt = conn
                .prepare(
                    "SELECT text, audio_path, sections, sources_used, generated_at,
                            model_used, voice_used, quality_score, evaluator_feedback
                     FROM digests WHERE generated_at LIKE ?1 ORDER BY id DESC LIMIT 1",
                )
                .map_err(|e| e.to_string())?;
            let mut rows = stmt
                .query_map(params![pattern], read_row)
                .map_err(|e| e.to_string())?;
            match rows.next() {
                Some(Ok(r)) => Ok(Some(r)),
                Some(Err(e)) => Err(e.to_string()),
                None => Ok(None),
            }
        })
    }

    pub fn history(&self, limit: usize) -> Result<Vec<DigestArtifactRow>, String> {
        self.with_conn(|conn| {
            let mut stmt = conn
                .prepare(
                    "SELECT text, audio_path, sections, sources_used, generated_at,
                            model_used, voice_used, quality_score, evaluator_feedback
                     FROM digests ORDER BY id DESC LIMIT ?1",
                )
                .map_err(|e| e.to_string())?;
            let rows = stmt
                .query_map(params![limit as i64], read_row)
                .map_err(|e| e.to_string())?;
            let mut out = Vec::new();
            for r in rows {
                out.push(r.map_err(|e| e.to_string())?);
            }
            Ok(out)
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
    fn test_digest_store_roundtrip() {
        let store = DigestStore::open(Path::new(":memory:")).unwrap();
        let row = DigestArtifactRow {
            text: "Good morning".into(),
            audio_path: "/tmp/d.mp3".into(),
            sections: serde_json::Map::new(),
            sources_used: vec!["gmail".into()],
            generated_at: "2026-04-01T06:00:00".into(),
            model_used: "m".into(),
            voice_used: "v".into(),
            quality_score: 0.9,
            evaluator_feedback: "great".into(),
        };
        store.save(&row).unwrap();
        assert_eq!(store.get_latest().unwrap().unwrap().text, "Good morning");
        assert_eq!(
            store.get_by_date_prefix("2026-04-01").unwrap().unwrap().text,
            "Good morning"
        );
        assert_eq!(store.history(5).unwrap().len(), 1);
    }
}
