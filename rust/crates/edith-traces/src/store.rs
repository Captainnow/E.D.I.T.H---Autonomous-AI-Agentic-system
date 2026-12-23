//! TraceStore — SQLite persistence for traces with FTS5 full-text search.

use openjarvis_core::{EdithError, StepType, Trace, TraceStep};
use parking_lot::Mutex;
use rusqlite::{params, Connection};
use serde::Serialize;
use std::collections::HashMap;
use std::path::{Path, PathBuf};

const CREATE_TRACES: &str = "\
CREATE TABLE IF NOT EXISTS traces (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id              TEXT    NOT NULL UNIQUE,
    query                 TEXT    NOT NULL DEFAULT '',
    agent                 TEXT    NOT NULL DEFAULT '',
    model                 TEXT    NOT NULL DEFAULT '',
    engine                TEXT    NOT NULL DEFAULT '',
    result                TEXT    NOT NULL DEFAULT '',
    outcome               TEXT,
    feedback              REAL,
    started_at            REAL    NOT NULL DEFAULT 0.0,
    ended_at              REAL    NOT NULL DEFAULT 0.0,
    total_tokens          INTEGER NOT NULL DEFAULT 0,
    total_latency_seconds REAL    NOT NULL DEFAULT 0.0,
    metadata              TEXT    NOT NULL DEFAULT '{}',
    messages              TEXT    NOT NULL DEFAULT '[]'
);";

const CREATE_STEPS: &str = "\
CREATE TABLE IF NOT EXISTS trace_steps (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id         TEXT    NOT NULL,
    step_index       INTEGER NOT NULL,
    step_type        TEXT    NOT NULL,
    timestamp        REAL    NOT NULL DEFAULT 0.0,
    duration_seconds REAL    NOT NULL DEFAULT 0.0,
    input            TEXT    NOT NULL DEFAULT '{}',
    output           TEXT    NOT NULL DEFAULT '{}',
    metadata         TEXT    NOT NULL DEFAULT '{}',
    FOREIGN KEY (trace_id) REFERENCES traces(trace_id)
);";

const CREATE_FTS: &str = "\
CREATE VIRTUAL TABLE IF NOT EXISTS traces_fts USING fts5(
    trace_id, query, result, agent,
    content='traces',
    content_rowid='rowid',
    tokenize='unicode61'
);";

const FTS_SYNC_INSERT: &str = "\
CREATE TRIGGER IF NOT EXISTS traces_fts_ai AFTER INSERT ON traces BEGIN
    INSERT INTO traces_fts(rowid, trace_id, query, result, agent)
    VALUES (new.rowid, new.trace_id, new.query, new.result, new.agent);
END;";

const FTS_SYNC_DELETE: &str = "\
CREATE TRIGGER IF NOT EXISTS traces_fts_ad AFTER DELETE ON traces BEGIN
    INSERT INTO traces_fts(traces_fts, rowid, trace_id, query, result, agent)
    VALUES ('delete', old.rowid, old.trace_id, old.query, old.result, old.agent);
END;";

const FTS_SYNC_UPDATE: &str = "\
CREATE TRIGGER IF NOT EXISTS traces_fts_au AFTER UPDATE ON traces BEGIN
    INSERT INTO traces_fts(traces_fts, rowid, trace_id, query, result, agent)
    VALUES ('delete', old.rowid, old.trace_id, old.query, old.result, old.agent);
    INSERT INTO traces_fts(rowid, trace_id, query, result, agent)
    VALUES (new.rowid, new.trace_id, new.query, new.result, new.agent);
END;";

const INSERT_TRACE: &str = "\
INSERT INTO traces (
    trace_id, query, agent, model, engine, result,
    outcome, feedback, started_at, ended_at,
    total_tokens, total_latency_seconds, metadata, messages
) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14)";

const INSERT_STEP: &str = "\
INSERT INTO trace_steps (
    trace_id, step_index, step_type, timestamp,
    duration_seconds, input, output, metadata
) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)";

/// Search hit returned by `TraceStore::search`.
#[derive(Debug, Clone, Serialize)]
pub struct TraceSearchResult {
    pub trace_id: String,
    pub query: String,
    pub result: String,
    pub agent: String,
    pub model: String,
    pub outcome: Option<String>,
    pub started_at: f64,
}

fn db_err(e: impl ToString) -> EdithError {
    EdithError::Io(std::io::Error::other(e.to_string()))
}

/// Extract word tokens matching Python's `re.findall(r"\w+", query)`.
fn tokenize_fts_query(query: &str) -> Vec<String> {
    let mut terms = Vec::new();
    let mut current = String::new();
    for ch in query.chars() {
        if ch.is_alphanumeric() || ch == '_' {
            current.push(ch);
        } else if !current.is_empty() {
            terms.push(std::mem::take(&mut current));
        }
    }
    if !current.is_empty() {
        terms.push(current);
    }
    terms
}

pub struct TraceStore {
    conn: Mutex<Option<Connection>>,
    _db_path: PathBuf,
}

impl TraceStore {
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

        conn.execute_batch("PRAGMA journal_mode=WAL; PRAGMA foreign_keys=OFF;")
            .map_err(db_err)?;
        conn.execute_batch(CREATE_TRACES).map_err(db_err)?;
        conn.execute_batch(CREATE_STEPS).map_err(db_err)?;
        conn.execute_batch(CREATE_FTS).map_err(db_err)?;
        conn.execute_batch(FTS_SYNC_INSERT).map_err(db_err)?;

        let needs_fts_rebuild = conn
            .query_row(
                "SELECT 1 FROM sqlite_master WHERE type='trigger' AND name='traces_fts_ad'",
                [],
                |_| Ok(()),
            )
            .is_err();

        conn.execute_batch(FTS_SYNC_DELETE).map_err(db_err)?;
        conn.execute_batch(FTS_SYNC_UPDATE).map_err(db_err)?;

        // Migrate pre-existing databases missing the messages column.
        let _ = conn.execute(
            "ALTER TABLE traces ADD COLUMN messages TEXT NOT NULL DEFAULT '[]'",
            [],
        );

        if needs_fts_rebuild {
            conn.execute("INSERT INTO traces_fts(traces_fts) VALUES('rebuild')", [])
                .map_err(db_err)?;
        }

        Ok(Self {
            conn: Mutex::new(Some(conn)),
            _db_path: db_path.to_path_buf(),
        })
    }

    pub fn in_memory() -> Result<Self, EdithError> {
        Self::new(Path::new(":memory:"))
    }

    pub fn close(&self) {
        self.conn.lock().take();
    }

    fn with_conn<T>(
        &self,
        f: impl FnOnce(&Connection) -> Result<T, EdithError>,
    ) -> Result<T, EdithError> {
        let guard = self.conn.lock();
        let conn = guard
            .as_ref()
            .ok_or_else(|| db_err("Cannot operate on a closed database."))?;
        f(conn)
    }

    pub fn save(&self, trace: &Trace) -> Result<(), EdithError> {
        let metadata_json = serde_json::to_string(&trace.metadata).unwrap_or_else(|_| "{}".into());
        let messages_json = serde_json::to_string(&trace.messages).unwrap_or_else(|_| "[]".into());

        self.with_conn(|conn| {
            conn.execute_batch("BEGIN IMMEDIATE").map_err(db_err)?;
            let res = (|| {
                conn.execute(
                    INSERT_TRACE,
                    params![
                        trace.trace_id,
                        trace.query,
                        trace.agent,
                        trace.model,
                        trace.engine,
                        trace.result,
                        trace.outcome,
                        trace.feedback,
                        trace.started_at,
                        trace.ended_at,
                        trace.total_tokens,
                        trace.total_latency_seconds,
                        metadata_json,
                        messages_json,
                    ],
                )
                .map_err(db_err)?;

                for (idx, step) in trace.steps.iter().enumerate() {
                    let input_json =
                        serde_json::to_string(&step.input).unwrap_or_else(|_| "{}".into());
                    let output_json =
                        serde_json::to_string(&step.output).unwrap_or_else(|_| "{}".into());
                    let step_meta_json =
                        serde_json::to_string(&step.metadata).unwrap_or_else(|_| "{}".into());
                    conn.execute(
                        INSERT_STEP,
                        params![
                            trace.trace_id,
                            idx as i64,
                            step.step_type.to_string(),
                            step.timestamp,
                            step.duration_seconds,
                            input_json,
                            output_json,
                            step_meta_json,
                        ],
                    )
                    .map_err(db_err)?;
                }
                conn.execute_batch("COMMIT").map_err(db_err)?;
                Ok(())
            })();
            if res.is_err() {
                let _ = conn.execute_batch("ROLLBACK");
            }
            res
        })
    }

    pub fn get(&self, trace_id: &str) -> Result<Option<Trace>, EdithError> {
        self.with_conn(|conn| {
            let mut stmt = conn
                .prepare(
                    "SELECT trace_id, query, agent, model, engine, result, outcome, feedback,
                            started_at, ended_at, total_tokens, total_latency_seconds,
                            metadata, messages
                     FROM traces WHERE trace_id = ?1",
                )
                .map_err(db_err)?;

            let mut rows = stmt
                .query_map(params![trace_id], read_trace_row)
                .map_err(db_err)?;

            let Some(row_res) = rows.next() else {
                return Ok(None);
            };
            let mut trace = row_res.map_err(db_err)?;
            drop(rows);
            drop(stmt);
            trace.steps = load_steps(conn, &trace.trace_id)?;
            Ok(Some(trace))
        })
    }

    pub fn list_traces(&self, limit: usize, offset: usize) -> Result<Vec<Trace>, EdithError> {
        self.with_conn(|conn| {
            let mut stmt = conn
                .prepare(
                    "SELECT trace_id, query, agent, model, engine, result, outcome, feedback,
                            started_at, ended_at, total_tokens, total_latency_seconds,
                            metadata, messages
                     FROM traces ORDER BY started_at DESC LIMIT ?1 OFFSET ?2",
                )
                .map_err(db_err)?;

            let rows = stmt
                .query_map(params![limit as i64, offset as i64], read_trace_row)
                .map_err(db_err)?;
            let mut traces: Vec<Trace> = rows.filter_map(Result::ok).collect();
            drop(stmt);
            for trace in &mut traces {
                trace.steps = load_steps(conn, &trace.trace_id)?;
            }
            Ok(traces)
        })
    }

    #[allow(clippy::too_many_arguments)]
    pub fn list_traces_filtered(
        &self,
        agent: Option<&str>,
        model: Option<&str>,
        outcome: Option<&str>,
        since: Option<f64>,
        until: Option<f64>,
        limit: usize,
    ) -> Result<Vec<Trace>, EdithError> {
        self.with_conn(|conn| {
            let mut clauses: Vec<&str> = Vec::new();
            let mut values: Vec<Box<dyn rusqlite::types::ToSql>> = Vec::new();

            if let Some(v) = agent {
                clauses.push("agent = ?");
                values.push(Box::new(v.to_string()));
            }
            if let Some(v) = model {
                clauses.push("model = ?");
                values.push(Box::new(v.to_string()));
            }
            if let Some(v) = outcome {
                clauses.push("outcome = ?");
                values.push(Box::new(v.to_string()));
            }
            if let Some(v) = since {
                clauses.push("started_at >= ?");
                values.push(Box::new(v));
            }
            if let Some(v) = until {
                clauses.push("started_at <= ?");
                values.push(Box::new(v));
            }

            let where_sql = if clauses.is_empty() {
                "1=1".to_string()
            } else {
                clauses.join(" AND ")
            };
            let sql = format!(
                "SELECT trace_id, query, agent, model, engine, result, outcome, feedback,
                        started_at, ended_at, total_tokens, total_latency_seconds,
                        metadata, messages
                 FROM traces WHERE {where_sql} ORDER BY started_at DESC LIMIT ?"
            );
            values.push(Box::new(limit as i64));
            let refs: Vec<&dyn rusqlite::types::ToSql> =
                values.iter().map(|v| v.as_ref()).collect();

            let mut stmt = conn.prepare(&sql).map_err(db_err)?;
            let rows = stmt.query_map(refs.as_slice(), read_trace_row).map_err(db_err)?;
            let mut traces: Vec<Trace> = rows.filter_map(Result::ok).collect();
            drop(stmt);
            for trace in &mut traces {
                trace.steps = load_steps(conn, &trace.trace_id)?;
            }
            Ok(traces)
        })
    }

    pub fn search(
        &self,
        query: &str,
        agent: Option<&str>,
        limit: usize,
    ) -> Result<Vec<TraceSearchResult>, EdithError> {
        let terms = tokenize_fts_query(query);
        if terms.is_empty() {
            return Ok(Vec::new());
        }
        let fts_query = terms
            .iter()
            .map(|t| format!("\"{t}\""))
            .collect::<Vec<_>>()
            .join(" OR ");

        self.with_conn(|conn| {
            let mut sql = String::from(
                "SELECT t.trace_id, t.query, t.result, t.agent, t.model, t.outcome, t.started_at
                 FROM traces_fts f JOIN traces t ON f.rowid = t.rowid
                 WHERE traces_fts MATCH ?",
            );
            let mut values: Vec<Box<dyn rusqlite::types::ToSql>> =
                vec![Box::new(fts_query)];
            if let Some(a) = agent {
                if !a.is_empty() {
                    sql.push_str(" AND t.agent = ?");
                    values.push(Box::new(a.to_string()));
                }
            }
            sql.push_str(" ORDER BY rank LIMIT ?");
            values.push(Box::new(limit as i64));

            let refs: Vec<&dyn rusqlite::types::ToSql> =
                values.iter().map(|v| v.as_ref()).collect();

            let mut stmt = conn.prepare(&sql).map_err(db_err)?;
            let rows = stmt
                .query_map(refs.as_slice(), |row| {
                    Ok(TraceSearchResult {
                        trace_id: row.get(0)?,
                        query: row.get(1)?,
                        result: row.get(2)?,
                        agent: row.get(3)?,
                        model: row.get(4)?,
                        outcome: row.get(5)?,
                        started_at: row.get(6)?,
                    })
                })
                .map_err(db_err)?;

            let mut results = Vec::new();
            for r in rows {
                results.push(r.map_err(db_err)?);
            }
            Ok(results)
        })
    }

    pub fn update_feedback(&self, trace_id: &str, score: f64) -> Result<bool, EdithError> {
        self.with_conn(|conn| {
            let updated = conn
                .execute(
                    "UPDATE traces SET feedback = ?1 WHERE trace_id = ?2",
                    params![score, trace_id],
                )
                .map_err(db_err)?;
            Ok(updated > 0)
        })
    }

    pub fn count(&self) -> Result<usize, EdithError> {
        self.with_conn(|conn| {
            let count: i64 = conn
                .query_row("SELECT COUNT(*) FROM traces", [], |row| row.get(0))
                .map_err(db_err)?;
            Ok(count as usize)
        })
    }
}

fn read_trace_row(row: &rusqlite::Row<'_>) -> rusqlite::Result<Trace> {
    let metadata_raw: String = row.get(12)?;
    let messages_raw: String = row.get(13)?;
    Ok(Trace {
        trace_id: row.get(0)?,
        query: row.get(1)?,
        agent: row.get(2)?,
        model: row.get(3)?,
        engine: row.get(4)?,
        result: row.get(5)?,
        outcome: row.get(6)?,
        feedback: row.get(7)?,
        started_at: row.get(8)?,
        ended_at: row.get(9)?,
        total_tokens: row.get(10)?,
        total_latency_seconds: row.get(11)?,
        steps: Vec::new(),
        metadata: serde_json::from_str(&metadata_raw).unwrap_or_default(),
        messages: serde_json::from_str(&messages_raw).unwrap_or_default(),
    })
}

fn load_steps(conn: &Connection, trace_id: &str) -> Result<Vec<TraceStep>, EdithError> {
    let mut stmt = conn
        .prepare(
            "SELECT step_type, timestamp, duration_seconds, input, output, metadata
             FROM trace_steps WHERE trace_id = ?1 ORDER BY step_index",
        )
        .map_err(db_err)?;
    let rows = stmt
        .query_map(params![trace_id], |row| {
            let st_raw: String = row.get(0)?;
            let step_type = st_raw.parse::<StepType>().unwrap_or(StepType::Generate);
            let input_raw: String = row.get(3)?;
            let output_raw: String = row.get(4)?;
            let meta_raw: String = row.get(5)?;
            Ok(TraceStep {
                step_type,
                timestamp: row.get(1)?,
                duration_seconds: row.get(2)?,
                input: serde_json::from_str::<HashMap<String, serde_json::Value>>(&input_raw)
                    .unwrap_or_default(),
                output: serde_json::from_str::<HashMap<String, serde_json::Value>>(&output_raw)
                    .unwrap_or_default(),
                metadata: serde_json::from_str::<HashMap<String, serde_json::Value>>(&meta_raw)
                    .unwrap_or_default(),
            })
        })
        .map_err(db_err)?;
    let mut steps = Vec::new();
    for r in rows {
        steps.push(r.map_err(db_err)?);
    }
    Ok(steps)
}

#[cfg(test)]
impl TraceStore {
    fn open_for_test(path: &Path) -> Self {
        Self::new(path).unwrap()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_trace_store_save_and_get() {
        let store = TraceStore::in_memory().unwrap();
        let trace = Trace {
            trace_id: "test123".into(),
            query: "What is 2+2?".into(),
            agent: "simple".into(),
            model: "qwen3:8b".into(),
            result: "4".into(),
            steps: vec![TraceStep {
                step_type: StepType::Generate,
                timestamp: 10.0,
                duration_seconds: 0.5,
                input: HashMap::new(),
                output: HashMap::new(),
                metadata: HashMap::new(),
            }],
            ..Default::default()
        };

        store.save(&trace).unwrap();
        let retrieved = store.get("test123").unwrap().unwrap();
        assert_eq!(retrieved.query, "What is 2+2?");
        assert_eq!(retrieved.result, "4");
        assert_eq!(retrieved.steps.len(), 1);
        assert_eq!(retrieved.steps[0].step_type, StepType::Generate);
    }

    #[test]
    fn test_trace_store_duplicate_id_errors() {
        let store = TraceStore::in_memory().unwrap();
        let trace = Trace {
            trace_id: "dup".into(),
            query: "first".into(),
            ..Default::default()
        };
        store.save(&trace).unwrap();
        let err = store.save(&trace).unwrap_err().to_string();
        assert!(err.contains("UNIQUE constraint"), "unexpected error: {err}");
    }

    #[test]
    fn test_trace_store_fts_search_and_feedback() {
        let store = TraceStore::in_memory().unwrap();
        store
            .save(&Trace {
                trace_id: "t1".into(),
                query: "investigate Alice's error in task-101".into(),
                agent: "debugger".into(),
                result: "fixed by fix-traces-fts".into(),
                ..Default::default()
            })
            .unwrap();
        let hits = store.search("task-101", Some("debugger"), 10).unwrap();
        assert_eq!(hits.len(), 1);
        assert_eq!(hits[0].trace_id, "t1");
        assert!(store.search("???", None, 10).unwrap().is_empty());
        assert!(store.update_feedback("t1", 0.9).unwrap());
        assert!(!store.update_feedback("missing", 0.1).unwrap());
    }

    #[test]
    fn test_trace_store_list() {
        let store = TraceStore::in_memory().unwrap();
        for i in 0..5 {
            let trace = Trace {
                trace_id: format!("t{i}"),
                query: format!("query {i}"),
                ..Default::default()
            };
            store.save(&trace).unwrap();
        }
        assert_eq!(store.count().unwrap(), 5);
        let list = store.list_traces(3, 0).unwrap();
        assert_eq!(list.len(), 3);
    }

    #[test]
    fn test_trace_store_rebuilds_legacy_fts_index() {
        let dir = tempfile::tempdir().unwrap();
        let db = dir.path().join("legacy.db");
        {
            let conn = Connection::open(&db).unwrap();
            conn.execute_batch(CREATE_TRACES).unwrap();
            conn.execute_batch(CREATE_STEPS).unwrap();
            conn.execute_batch(CREATE_FTS).unwrap();
            conn.execute_batch(FTS_SYNC_INSERT).unwrap();
            conn.execute(
                "INSERT INTO traces (trace_id, query, agent, result) VALUES ('old', 'leftover secret', 'a', 'r')",
                [],
            )
            .unwrap();
            conn.execute("DELETE FROM traces", []).unwrap();
        }
        let store = TraceStore::open_for_test(&db);
        store.close();
        let conn = Connection::open(&db).unwrap();
        let count: i64 = conn
            .query_row(
                "SELECT COUNT(*) FROM traces_fts WHERE traces_fts MATCH 'leftover'",
                [],
                |r| r.get(0),
            )
            .unwrap();
        assert_eq!(count, 0);
    }
}
