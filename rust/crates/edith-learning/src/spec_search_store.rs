//! SpecSearchSessionStore — SQLite storage for spec-search LearningSession records.

use parking_lot::Mutex;
use rusqlite::{params, types::Value as SqlValue, params_from_iter, Connection};
use serde::{Deserialize, Serialize};
use std::path::Path;

const CREATE_SESSIONS: &str = "\
CREATE TABLE IF NOT EXISTS learning_sessions (
    id TEXT PRIMARY KEY,
    parent_session_id TEXT,
    trigger TEXT NOT NULL,
    trigger_metadata TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL,
    autonomy_mode TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    diagnosis_path TEXT NOT NULL,
    plan_path TEXT NOT NULL,
    benchmark_before TEXT NOT NULL,
    benchmark_after TEXT,
    git_checkpoint_pre TEXT NOT NULL,
    git_checkpoint_post TEXT,
    teacher_cost_usd REAL NOT NULL DEFAULT 0.0,
    error TEXT,
    FOREIGN KEY (parent_session_id) REFERENCES learning_sessions(id)
);";

const CREATE_OUTCOMES: &str = "\
CREATE TABLE IF NOT EXISTS edit_outcomes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    edit_id TEXT NOT NULL,
    pillar TEXT NOT NULL,
    op TEXT NOT NULL,
    target TEXT NOT NULL,
    risk_tier TEXT NOT NULL,
    status TEXT NOT NULL,
    benchmark_delta REAL,
    cluster_deltas TEXT NOT NULL DEFAULT '{}',
    rationale TEXT NOT NULL DEFAULT '',
    error TEXT,
    applied_at TEXT,
    FOREIGN KEY (session_id) REFERENCES learning_sessions(id)
);";

const CREATE_INDEXES: &str = "\
CREATE INDEX IF NOT EXISTS idx_sessions_started_at ON learning_sessions(started_at);
CREATE INDEX IF NOT EXISTS idx_sessions_status ON learning_sessions(status);
CREATE INDEX IF NOT EXISTS idx_outcomes_session ON edit_outcomes(session_id);
CREATE INDEX IF NOT EXISTS idx_outcomes_op ON edit_outcomes(op);
";

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SpecSearchSessionRow {
    pub id: String,
    pub parent_session_id: Option<String>,
    pub trigger: String,
    pub trigger_metadata_json: String,
    pub status: String,
    pub autonomy_mode: String,
    pub started_at: String,
    pub ended_at: Option<String>,
    pub diagnosis_path: String,
    pub plan_path: String,
    pub benchmark_before_json: String,
    pub benchmark_after_json: Option<String>,
    pub git_checkpoint_pre: String,
    pub git_checkpoint_post: Option<String>,
    pub teacher_cost_usd: f64,
    pub error: Option<String>,
    #[serde(default)]
    pub outcomes: Vec<SpecSearchOutcomeRow>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SpecSearchOutcomeRow {
    pub edit_id: String,
    pub status: String,
    pub benchmark_delta: Option<f64>,
    pub cluster_deltas_json: String,
    pub error: Option<String>,
    pub applied_at: Option<String>,
}

pub struct SpecSearchSessionStore {
    conn: Mutex<Option<Connection>>,
}

fn read_session_row(r: &rusqlite::Row<'_>) -> rusqlite::Result<SpecSearchSessionRow> {
    Ok(SpecSearchSessionRow {
        id: r.get(0)?,
        parent_session_id: r.get(1)?,
        trigger: r.get(2)?,
        trigger_metadata_json: r.get(3)?,
        status: r.get(4)?,
        autonomy_mode: r.get(5)?,
        started_at: r.get(6)?,
        ended_at: r.get(7)?,
        diagnosis_path: r.get(8)?,
        plan_path: r.get(9)?,
        benchmark_before_json: r.get(10)?,
        benchmark_after_json: r.get(11)?,
        git_checkpoint_pre: r.get(12)?,
        git_checkpoint_post: r.get(13)?,
        teacher_cost_usd: r.get(14)?,
        error: r.get(15)?,
        outcomes: Vec::new(),
    })
}

fn load_outcomes(conn: &Connection, session_id: &str) -> Result<Vec<SpecSearchOutcomeRow>, String> {
    let mut stmt = conn
        .prepare(
            "SELECT edit_id, status, benchmark_delta, cluster_deltas, error, applied_at
             FROM edit_outcomes WHERE session_id = ?1 ORDER BY id",
        )
        .map_err(|e| e.to_string())?;
    let rows = stmt
        .query_map(params![session_id], |r| {
            Ok(SpecSearchOutcomeRow {
                edit_id: r.get(0)?,
                status: r.get(1)?,
                benchmark_delta: r.get(2)?,
                cluster_deltas_json: r.get(3)?,
                error: r.get(4)?,
                applied_at: r.get(5)?,
            })
        })
        .map_err(|e| e.to_string())?;
    let mut out = Vec::new();
    for r in rows {
        out.push(r.map_err(|e| e.to_string())?);
    }
    Ok(out)
}

impl SpecSearchSessionStore {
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
        conn.execute_batch("PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON;")
            .map_err(|e| e.to_string())?;
        conn.execute_batch(CREATE_SESSIONS)
            .map_err(|e| e.to_string())?;
        conn.execute_batch(CREATE_OUTCOMES)
            .map_err(|e| e.to_string())?;
        conn.execute_batch(CREATE_INDEXES)
            .map_err(|e| e.to_string())?;
        Ok(Self {
            conn: Mutex::new(Some(conn)),
        })
    }

    fn with_conn<T>(&self, f: impl FnOnce(&Connection) -> Result<T, String>) -> Result<T, String> {
        let guard = self.conn.lock();
        let conn = guard
            .as_ref()
            .ok_or_else(|| "SessionStore is closed".to_string())?;
        f(conn)
    }

    pub fn save_session(&self, s: &SpecSearchSessionRow) -> Result<(), String> {
        self.with_conn(|conn| {
            conn.execute(
                "INSERT OR REPLACE INTO learning_sessions (
                    id, parent_session_id, trigger, trigger_metadata, status, autonomy_mode,
                    started_at, ended_at, diagnosis_path, plan_path,
                    benchmark_before, benchmark_after,
                    git_checkpoint_pre, git_checkpoint_post, teacher_cost_usd, error
                 ) VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10,?11,?12,?13,?14,?15,?16)",
                params![
                    s.id,
                    s.parent_session_id,
                    s.trigger,
                    s.trigger_metadata_json,
                    s.status,
                    s.autonomy_mode,
                    s.started_at,
                    s.ended_at,
                    s.diagnosis_path,
                    s.plan_path,
                    s.benchmark_before_json,
                    s.benchmark_after_json,
                    s.git_checkpoint_pre,
                    s.git_checkpoint_post,
                    s.teacher_cost_usd,
                    s.error,
                ],
            )
            .map_err(|e| e.to_string())?;
            Ok(())
        })
    }

    pub fn get_session(&self, session_id: &str) -> Result<Option<SpecSearchSessionRow>, String> {
        self.with_conn(|conn| {
            let mut stmt = conn
                .prepare(
                    "SELECT id, parent_session_id, trigger, trigger_metadata, status,
                            autonomy_mode, started_at, ended_at, diagnosis_path, plan_path,
                            benchmark_before, benchmark_after, git_checkpoint_pre,
                            git_checkpoint_post, teacher_cost_usd, error
                     FROM learning_sessions WHERE id = ?1",
                )
                .map_err(|e| e.to_string())?;
            let mut rows = stmt
                .query_map(params![session_id], read_session_row)
                .map_err(|e| e.to_string())?;
            let Some(res) = rows.next() else {
                return Ok(None);
            };
            let mut s = res.map_err(|e| e.to_string())?;
            drop(rows);
            drop(stmt);
            s.outcomes = load_outcomes(conn, &s.id)?;
            Ok(Some(s))
        })
    }

    pub fn list_sessions(
        &self,
        status: Option<&str>,
        limit: Option<i64>,
    ) -> Result<Vec<SpecSearchSessionRow>, String> {
        self.with_conn(|conn| {
            let mut sql = String::from(
                "SELECT id, parent_session_id, trigger, trigger_metadata, status,
                        autonomy_mode, started_at, ended_at, diagnosis_path, plan_path,
                        benchmark_before, benchmark_after, git_checkpoint_pre,
                        git_checkpoint_post, teacher_cost_usd, error
                 FROM learning_sessions",
            );
            let mut vals: Vec<SqlValue> = Vec::new();
            if let Some(st) = status {
                sql.push_str(" WHERE status = ?");
                vals.push(SqlValue::Text(st.to_string()));
            }
            sql.push_str(" ORDER BY started_at DESC");
            if let Some(lim) = limit {
                sql.push_str(" LIMIT ?");
                vals.push(SqlValue::Integer(lim));
            }
            let mut stmt = conn.prepare(&sql).map_err(|e| e.to_string())?;
            let rows = stmt
                .query_map(params_from_iter(vals.iter()), read_session_row)
                .map_err(|e| e.to_string())?;
            let mut sessions = Vec::new();
            for r in rows {
                sessions.push(r.map_err(|e| e.to_string())?);
            }
            drop(stmt);
            for s in &mut sessions {
                s.outcomes = load_outcomes(conn, &s.id)?;
            }
            Ok(sessions)
        })
    }

    #[allow(clippy::too_many_arguments)]
    pub fn save_outcome(
        &self,
        session_id: &str,
        edit_id: &str,
        pillar: &str,
        op: &str,
        target: &str,
        risk_tier: &str,
        status: &str,
        benchmark_delta: Option<f64>,
        cluster_deltas_json: &str,
        rationale: &str,
        error: Option<&str>,
        applied_at: Option<&str>,
    ) -> Result<(), String> {
        self.with_conn(|conn| {
            conn.execute(
                "INSERT INTO edit_outcomes (
                    session_id, edit_id, pillar, op, target, risk_tier, status,
                    benchmark_delta, cluster_deltas, rationale, error, applied_at
                 ) VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10,?11,?12)",
                params![
                    session_id,
                    edit_id,
                    pillar,
                    op,
                    target,
                    risk_tier,
                    status,
                    benchmark_delta,
                    cluster_deltas_json,
                    rationale,
                    error,
                    applied_at,
                ],
            )
            .map_err(|e| e.to_string())?;
            Ok(())
        })
    }

    pub fn list_outcomes(&self, session_id: &str) -> Result<Vec<SpecSearchOutcomeRow>, String> {
        self.with_conn(|conn| load_outcomes(conn, session_id))
    }

    pub fn close(&self) {
        self.conn.lock().take();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_spec_search_store_roundtrip() {
        let store = SpecSearchSessionStore::open(Path::new(":memory:")).unwrap();
        let row = SpecSearchSessionRow {
            id: "s1".into(),
            parent_session_id: None,
            trigger: "manual".into(),
            trigger_metadata_json: "{}".into(),
            status: "running".into(),
            autonomy_mode: "supervised".into(),
            started_at: "2026-01-01T00:00:00+00:00".into(),
            ended_at: None,
            diagnosis_path: "d.json".into(),
            plan_path: "p.json".into(),
            benchmark_before_json: "{}".into(),
            benchmark_after_json: None,
            git_checkpoint_pre: "abc".into(),
            git_checkpoint_post: None,
            teacher_cost_usd: 0.1,
            error: None,
            outcomes: vec![],
        };
        store.save_session(&row).unwrap();
        store
            .save_outcome(
                "s1",
                "e1",
                "agent",
                "edit",
                "t",
                "low",
                "applied",
                Some(0.05),
                "{}",
                "why",
                None,
                None,
            )
            .unwrap();
        let loaded = store.get_session("s1").unwrap().unwrap();
        assert_eq!(loaded.outcomes.len(), 1);
        assert_eq!(loaded.outcomes[0].edit_id, "e1");
    }
}
