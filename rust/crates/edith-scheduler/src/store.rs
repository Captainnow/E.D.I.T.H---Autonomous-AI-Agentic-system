//! Thread-safe SQLite CRUD store for scheduled tasks and run logs.
//!
//! Mirrors `edith.scheduler.store.SchedulerStore` 1:1 (table names, ISO string
//! timestamps, `context_mode`, `agent`, `tools`, JSON `metadata`, and `task_run_logs`).

use rusqlite::{params, Connection};
use serde::{Deserialize, Serialize};
use std::sync::Mutex;

const CREATE_TASKS_TABLE: &str = "
CREATE TABLE IF NOT EXISTS scheduled_tasks (
    id              TEXT PRIMARY KEY,
    prompt          TEXT    NOT NULL,
    schedule_type   TEXT    NOT NULL,
    schedule_value  TEXT    NOT NULL,
    context_mode    TEXT    NOT NULL DEFAULT 'isolated',
    status          TEXT    NOT NULL DEFAULT 'active',
    next_run        TEXT,
    last_run        TEXT,
    agent           TEXT    NOT NULL DEFAULT 'simple',
    tools           TEXT    NOT NULL DEFAULT '',
    metadata        TEXT    NOT NULL DEFAULT '{}'
);";

const CREATE_LOGS_TABLE: &str = "
CREATE TABLE IF NOT EXISTS task_run_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id     TEXT    NOT NULL,
    started_at  TEXT    NOT NULL,
    finished_at TEXT,
    success     INTEGER NOT NULL DEFAULT 0,
    result      TEXT    NOT NULL DEFAULT '',
    error       TEXT    NOT NULL DEFAULT ''
);";

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TaskRecord {
    pub id: String,
    pub prompt: String,
    pub schedule_type: String,
    pub schedule_value: String,
    #[serde(default = "default_context_mode")]
    pub context_mode: String,
    #[serde(default = "default_status")]
    pub status: String,
    #[serde(default)]
    pub next_run: Option<String>,
    #[serde(default)]
    pub last_run: Option<String>,
    #[serde(default = "default_agent")]
    pub agent: String,
    #[serde(default)]
    pub tools: String,
    #[serde(default = "default_metadata")]
    pub metadata: serde_json::Value,
}

fn default_context_mode() -> String {
    "isolated".to_string()
}

fn default_status() -> String {
    "active".to_string()
}

fn default_agent() -> String {
    "simple".to_string()
}

fn default_metadata() -> serde_json::Value {
    serde_json::json!({})
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TaskRunLog {
    pub id: i64,
    pub task_id: String,
    pub started_at: String,
    pub finished_at: Option<String>,
    pub success: i64,
    pub result: String,
    pub error: String,
}

pub struct TaskStore {
    conn: Mutex<Connection>,
}

impl TaskStore {
    pub fn open(db_path: &str) -> Result<Self, String> {
        let conn = if db_path == ":memory:" {
            Connection::open_in_memory().map_err(|e| e.to_string())?
        } else {
            if let Some(parent) = std::path::Path::new(db_path).parent() {
                if !parent.as_os_str().is_empty() {
                    let _ = std::fs::create_dir_all(parent);
                }
            }
            Connection::open(db_path).map_err(|e| e.to_string())?
        };
        conn.execute_batch(CREATE_TASKS_TABLE)
            .map_err(|e| e.to_string())?;
        conn.execute_batch(CREATE_LOGS_TABLE)
            .map_err(|e| e.to_string())?;
        Ok(Self {
            conn: Mutex::new(conn),
        })
    }

    pub fn save_task(&self, task: &TaskRecord) -> Result<(), String> {
        let meta_json =
            serde_json::to_string(&task.metadata).unwrap_or_else(|_| "{}".to_string());
        let conn = self.conn.lock().map_err(|e| e.to_string())?;
        conn.execute(
            "INSERT OR REPLACE INTO scheduled_tasks
                (id, prompt, schedule_type, schedule_value, context_mode,
                 status, next_run, last_run, agent, tools, metadata)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11)",
            params![
                task.id,
                task.prompt,
                task.schedule_type,
                task.schedule_value,
                task.context_mode,
                task.status,
                task.next_run,
                task.last_run,
                task.agent,
                task.tools,
                meta_json,
            ],
        )
        .map_err(|e| e.to_string())?;
        Ok(())
    }

    fn row_to_task(row: &rusqlite::Row<'_>) -> rusqlite::Result<TaskRecord> {
        let meta_str: String = row.get(10)?;
        let metadata = serde_json::from_str(&meta_str).unwrap_or_else(|_| serde_json::json!({}));
        Ok(TaskRecord {
            id: row.get(0)?,
            prompt: row.get(1)?,
            schedule_type: row.get(2)?,
            schedule_value: row.get(3)?,
            context_mode: row.get(4)?,
            status: row.get(5)?,
            next_run: row.get(6)?,
            last_run: row.get(7)?,
            agent: row.get(8)?,
            tools: row.get(9)?,
            metadata,
        })
    }

    pub fn get_task(&self, task_id: &str) -> Result<Option<TaskRecord>, String> {
        let conn = self.conn.lock().map_err(|e| e.to_string())?;
        let res = conn.query_row(
            "SELECT id, prompt, schedule_type, schedule_value, context_mode,
                    status, next_run, last_run, agent, tools, metadata
             FROM scheduled_tasks WHERE id = ?1",
            params![task_id],
            Self::row_to_task,
        );
        match res {
            Ok(task) => Ok(Some(task)),
            Err(rusqlite::Error::QueryReturnedNoRows) => Ok(None),
            Err(e) => Err(e.to_string()),
        }
    }

    pub fn list_tasks(&self, status: Option<&str>) -> Result<Vec<TaskRecord>, String> {
        let conn = self.conn.lock().map_err(|e| e.to_string())?;
        let mut out = Vec::new();
        if let Some(st) = status {
            let mut stmt = conn
                .prepare(
                    "SELECT id, prompt, schedule_type, schedule_value, context_mode,
                            status, next_run, last_run, agent, tools, metadata
                     FROM scheduled_tasks WHERE status = ?1",
                )
                .map_err(|e| e.to_string())?;
            let rows = stmt
                .query_map(params![st], Self::row_to_task)
                .map_err(|e| e.to_string())?;
            for row in rows {
                out.push(row.map_err(|e| e.to_string())?);
            }
        } else {
            let mut stmt = conn
                .prepare(
                    "SELECT id, prompt, schedule_type, schedule_value, context_mode,
                            status, next_run, last_run, agent, tools, metadata
                     FROM scheduled_tasks",
                )
                .map_err(|e| e.to_string())?;
            let rows = stmt
                .query_map([], Self::row_to_task)
                .map_err(|e| e.to_string())?;
            for row in rows {
                out.push(row.map_err(|e| e.to_string())?);
            }
        }
        Ok(out)
    }

    pub fn get_due_tasks(&self, now_iso: &str) -> Result<Vec<TaskRecord>, String> {
        let conn = self.conn.lock().map_err(|e| e.to_string())?;
        let mut stmt = conn
            .prepare(
                "SELECT id, prompt, schedule_type, schedule_value, context_mode,
                        status, next_run, last_run, agent, tools, metadata
                 FROM scheduled_tasks
                 WHERE status = 'active' AND next_run IS NOT NULL AND next_run <= ?1",
            )
            .map_err(|e| e.to_string())?;
        let rows = stmt
            .query_map(params![now_iso], Self::row_to_task)
            .map_err(|e| e.to_string())?;
        let mut out = Vec::new();
        for row in rows {
            out.push(row.map_err(|e| e.to_string())?);
        }
        Ok(out)
    }

    pub fn delete_task(&self, task_id: &str) -> Result<(), String> {
        let conn = self.conn.lock().map_err(|e| e.to_string())?;
        conn.execute(
            "DELETE FROM scheduled_tasks WHERE id = ?1",
            params![task_id],
        )
        .map_err(|e| e.to_string())?;
        Ok(())
    }

    pub fn log_run(
        &self,
        task_id: &str,
        started_at: &str,
        finished_at: Option<&str>,
        success: bool,
        result: &str,
        error: &str,
    ) -> Result<(), String> {
        let conn = self.conn.lock().map_err(|e| e.to_string())?;
        conn.execute(
            "INSERT INTO task_run_logs (task_id, started_at, finished_at, success, result, error)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
            params![task_id, started_at, finished_at, i64::from(success), result, error],
        )
        .map_err(|e| e.to_string())?;
        Ok(())
    }

    pub fn get_run_logs(&self, task_id: &str, limit: usize) -> Result<Vec<TaskRunLog>, String> {
        let conn = self.conn.lock().map_err(|e| e.to_string())?;
        let mut stmt = conn
            .prepare(
                "SELECT id, task_id, started_at, finished_at, success, result, error
                 FROM task_run_logs WHERE task_id = ?1 ORDER BY id DESC LIMIT ?2",
            )
            .map_err(|e| e.to_string())?;
        let rows = stmt
            .query_map(params![task_id, limit as i64], |row| {
                Ok(TaskRunLog {
                    id: row.get(0)?,
                    task_id: row.get(1)?,
                    started_at: row.get(2)?,
                    finished_at: row.get(3)?,
                    success: row.get(4)?,
                    result: row.get(5)?,
                    error: row.get(6)?,
                })
            })
            .map_err(|e| e.to_string())?;
        let mut out = Vec::new();
        for row in rows {
            out.push(row.map_err(|e| e.to_string())?);
        }
        Ok(out)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample_task(id: &str, status: &str, next_run: Option<&str>) -> TaskRecord {
        TaskRecord {
            id: id.into(),
            prompt: "summarize".into(),
            schedule_type: "interval".into(),
            schedule_value: "3600".into(),
            context_mode: "isolated".into(),
            status: status.into(),
            next_run: next_run.map(str::to_string),
            last_run: None,
            agent: "simple".into(),
            tools: String::new(),
            metadata: serde_json::json!({"k": 1}),
        }
    }

    #[test]
    fn test_crud_and_due_tasks() {
        let store = TaskStore::open(":memory:").unwrap();
        store
            .save_task(&sample_task("t1", "active", Some("2026-01-01T00:00:00+00:00")))
            .unwrap();
        store
            .save_task(&sample_task("t2", "paused", Some("2026-01-01T00:00:00+00:00")))
            .unwrap();
        assert_eq!(store.list_tasks(None).unwrap().len(), 2);
        assert_eq!(store.list_tasks(Some("active")).unwrap().len(), 1);
        let due = store.get_due_tasks("2026-02-01T00:00:00+00:00").unwrap();
        assert_eq!(due.len(), 1);
        assert_eq!(due[0].id, "t1");
        store.delete_task("t1").unwrap();
        assert!(store.get_task("t1").unwrap().is_none());
    }

    #[test]
    fn test_run_logs() {
        let store = TaskStore::open(":memory:").unwrap();
        store
            .save_task(&sample_task("t1", "active", None))
            .unwrap();
        store
            .log_run("t1", "2026-01-01T00:00:00+00:00", Some("2026-01-01T00:01:00+00:00"), true, "ok", "")
            .unwrap();
        let logs = store.get_run_logs("t1", 10).unwrap();
        assert_eq!(logs.len(), 1);
        assert_eq!(logs[0].success, 1);
        assert_eq!(logs[0].result, "ok");
    }
}
