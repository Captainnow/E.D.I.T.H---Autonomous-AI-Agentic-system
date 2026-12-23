//! TelemetryStore — batched SQLite persistence for telemetry & mining records.

use openjarvis_core::{EdithError, TelemetryRecord};
use parking_lot::Mutex;
use rusqlite::{params_from_iter, types::Value as SqlValue, Connection};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value as JsonValue};
use std::path::{Path, PathBuf};
use std::time::{Instant, SystemTime, UNIX_EPOCH};

const CREATE_TABLE: &str = "\
CREATE TABLE IF NOT EXISTS telemetry (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp       REAL    NOT NULL,
    model_id        TEXT    NOT NULL,
    engine          TEXT    NOT NULL DEFAULT '',
    agent           TEXT    NOT NULL DEFAULT '',
    prompt_tokens   INTEGER NOT NULL DEFAULT 0,
    prompt_tokens_evaluated INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens    INTEGER NOT NULL DEFAULT 0,
    latency_seconds REAL    NOT NULL DEFAULT 0.0,
    ttft            REAL    NOT NULL DEFAULT 0.0,
    cost_usd        REAL    NOT NULL DEFAULT 0.0,
    energy_joules   REAL    NOT NULL DEFAULT 0.0,
    power_watts     REAL    NOT NULL DEFAULT 0.0,
    gpu_utilization_pct  REAL NOT NULL DEFAULT 0.0,
    gpu_memory_used_gb   REAL NOT NULL DEFAULT 0.0,
    gpu_temperature_c    REAL NOT NULL DEFAULT 0.0,
    throughput_tok_per_sec REAL NOT NULL DEFAULT 0.0,
    prefill_latency_seconds REAL NOT NULL DEFAULT 0.0,
    decode_latency_seconds  REAL NOT NULL DEFAULT 0.0,
    energy_method   TEXT    NOT NULL DEFAULT '',
    energy_vendor   TEXT    NOT NULL DEFAULT '',
    batch_id        TEXT    NOT NULL DEFAULT '',
    is_warmup       INTEGER NOT NULL DEFAULT 0,
    cpu_energy_joules    REAL NOT NULL DEFAULT 0.0,
    gpu_energy_joules    REAL NOT NULL DEFAULT 0.0,
    dram_energy_joules   REAL NOT NULL DEFAULT 0.0,
    ane_energy_joules    REAL NOT NULL DEFAULT 0.0,
    soc_energy_joules    REAL NOT NULL DEFAULT 0.0,
    energy_basis    TEXT    NOT NULL DEFAULT '',
    tokens_per_joule     REAL NOT NULL DEFAULT 0.0,
    energy_per_output_token_joules REAL NOT NULL DEFAULT 0.0,
    throughput_per_watt  REAL NOT NULL DEFAULT 0.0,
    prefill_energy_joules REAL NOT NULL DEFAULT 0.0,
    decode_energy_joules REAL NOT NULL DEFAULT 0.0,
    mean_itl_ms          REAL NOT NULL DEFAULT 0.0,
    median_itl_ms        REAL NOT NULL DEFAULT 0.0,
    p90_itl_ms           REAL NOT NULL DEFAULT 0.0,
    p95_itl_ms           REAL NOT NULL DEFAULT 0.0,
    p99_itl_ms           REAL NOT NULL DEFAULT 0.0,
    std_itl_ms           REAL NOT NULL DEFAULT 0.0,
    is_streaming         INTEGER NOT NULL DEFAULT 0,
    token_counting_version INTEGER,
    mining_session_id    TEXT,
    metadata        TEXT    NOT NULL DEFAULT '{}'
);";

const CREATE_MINING_STATS_TABLE: &str = "\
CREATE TABLE IF NOT EXISTS mining_stats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recorded_at REAL NOT NULL,
    provider_id TEXT NOT NULL,
    shares_submitted INTEGER NOT NULL DEFAULT 0,
    shares_accepted INTEGER NOT NULL DEFAULT 0,
    blocks_found INTEGER NOT NULL DEFAULT 0,
    hashrate REAL NOT NULL DEFAULT 0,
    uptime_seconds REAL NOT NULL DEFAULT 0,
    last_share_at REAL,
    last_error TEXT,
    payout_target TEXT NOT NULL DEFAULT 'solo',
    fees_owed INTEGER NOT NULL DEFAULT 0
);";

const INSERT_TELEMETRY: &str = "\
INSERT INTO telemetry (
    timestamp, model_id, engine, agent,
    prompt_tokens, prompt_tokens_evaluated, completion_tokens, total_tokens,
    latency_seconds, ttft, cost_usd, energy_joules, power_watts,
    gpu_utilization_pct, gpu_memory_used_gb, gpu_temperature_c,
    throughput_tok_per_sec, prefill_latency_seconds, decode_latency_seconds,
    energy_method, energy_vendor, batch_id, is_warmup,
    cpu_energy_joules, gpu_energy_joules, dram_energy_joules,
    ane_energy_joules, soc_energy_joules, energy_basis,
    tokens_per_joule,
    energy_per_output_token_joules, throughput_per_watt,
    prefill_energy_joules, decode_energy_joules,
    mean_itl_ms, median_itl_ms, p90_itl_ms, p95_itl_ms, p99_itl_ms, std_itl_ms,
    is_streaming,
    token_counting_version,
    mining_session_id,
    metadata
) VALUES (
    ?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10,
    ?11, ?12, ?13, ?14, ?15, ?16, ?17, ?18, ?19, ?20,
    ?21, ?22, ?23, ?24, ?25, ?26, ?27, ?28, ?29, ?30,
    ?31, ?32, ?33, ?34, ?35, ?36, ?37, ?38, ?39, ?40,
    ?41, ?42, ?43, ?44
)";

const INSERT_MINING: &str = "\
INSERT INTO mining_stats (
    recorded_at, provider_id, shares_submitted, shares_accepted, blocks_found,
    hashrate, uptime_seconds, last_share_at, last_error, payout_target, fees_owed
) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11)";

const MIGRATE_COLUMNS: &[(&str, &str)] = &[
    ("gpu_utilization_pct", "REAL NOT NULL DEFAULT 0.0"),
    ("gpu_memory_used_gb", "REAL NOT NULL DEFAULT 0.0"),
    ("gpu_temperature_c", "REAL NOT NULL DEFAULT 0.0"),
    ("throughput_tok_per_sec", "REAL NOT NULL DEFAULT 0.0"),
    ("prefill_latency_seconds", "REAL NOT NULL DEFAULT 0.0"),
    ("decode_latency_seconds", "REAL NOT NULL DEFAULT 0.0"),
    ("energy_method", "TEXT NOT NULL DEFAULT ''"),
    ("energy_vendor", "TEXT NOT NULL DEFAULT ''"),
    ("batch_id", "TEXT NOT NULL DEFAULT ''"),
    ("is_warmup", "INTEGER NOT NULL DEFAULT 0"),
    ("cpu_energy_joules", "REAL NOT NULL DEFAULT 0.0"),
    ("gpu_energy_joules", "REAL NOT NULL DEFAULT 0.0"),
    ("dram_energy_joules", "REAL NOT NULL DEFAULT 0.0"),
    ("ane_energy_joules", "REAL NOT NULL DEFAULT 0.0"),
    ("soc_energy_joules", "REAL NOT NULL DEFAULT 0.0"),
    ("energy_basis", "TEXT NOT NULL DEFAULT ''"),
    ("tokens_per_joule", "REAL NOT NULL DEFAULT 0.0"),
    ("energy_per_output_token_joules", "REAL NOT NULL DEFAULT 0.0"),
    ("throughput_per_watt", "REAL NOT NULL DEFAULT 0.0"),
    ("prefill_energy_joules", "REAL NOT NULL DEFAULT 0.0"),
    ("decode_energy_joules", "REAL NOT NULL DEFAULT 0.0"),
    ("mean_itl_ms", "REAL NOT NULL DEFAULT 0.0"),
    ("median_itl_ms", "REAL NOT NULL DEFAULT 0.0"),
    ("p90_itl_ms", "REAL NOT NULL DEFAULT 0.0"),
    ("p95_itl_ms", "REAL NOT NULL DEFAULT 0.0"),
    ("p99_itl_ms", "REAL NOT NULL DEFAULT 0.0"),
    ("std_itl_ms", "REAL NOT NULL DEFAULT 0.0"),
    ("is_streaming", "INTEGER NOT NULL DEFAULT 0"),
    ("prompt_tokens_evaluated", "INTEGER NOT NULL DEFAULT 0"),
    ("token_counting_version", "INTEGER"),
    ("mining_session_id", "TEXT"),
];

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MiningStatsRecord {
    pub provider_id: String,
    #[serde(default)]
    pub shares_submitted: i64,
    #[serde(default)]
    pub shares_accepted: i64,
    #[serde(default)]
    pub blocks_found: i64,
    #[serde(default)]
    pub hashrate: f64,
    #[serde(default)]
    pub uptime_seconds: f64,
    #[serde(default)]
    pub last_share_at: Option<f64>,
    #[serde(default)]
    pub last_error: Option<String>,
    #[serde(default = "default_payout_target")]
    pub payout_target: String,
    #[serde(default)]
    pub fees_owed: i64,
}

fn default_payout_target() -> String {
    "solo".into()
}

struct StoreInner {
    conn: Option<Connection>,
    telemetry_batch: Vec<TelemetryRecord>,
    mining_batch: Vec<(f64, MiningStatsRecord)>,
    last_flush: Instant,
    batch_size: usize,
    flush_interval_s: f64,
}

pub(crate) fn db_err(e: impl ToString) -> EdithError {
    EdithError::Io(std::io::Error::other(e.to_string()))
}

pub(crate) fn sql_value_to_json(val: rusqlite::types::ValueRef<'_>) -> JsonValue {
    match val {
        rusqlite::types::ValueRef::Null => JsonValue::Null,
        rusqlite::types::ValueRef::Integer(i) => JsonValue::from(i),
        rusqlite::types::ValueRef::Real(f) => JsonValue::from(f),
        rusqlite::types::ValueRef::Text(b) => {
            JsonValue::String(String::from_utf8_lossy(b).into_owned())
        }
        rusqlite::types::ValueRef::Blob(b) => {
            JsonValue::Array(b.iter().map(|x| JsonValue::from(*x)).collect())
        }
    }
}

pub(crate) fn query_rows_as_dicts(
    conn: &Connection,
    sql: &str,
    params: &[SqlValue],
) -> Result<Vec<Map<String, JsonValue>>, EdithError> {
    let mut stmt = conn.prepare(sql).map_err(db_err)?;
    let col_names: Vec<String> = stmt.column_names().map(|s| s.to_string()).collect();
    let rows = stmt
        .query_map(params_from_iter(params.iter()), |row| {
            let mut map = Map::with_capacity(col_names.len());
            for (idx, name) in col_names.iter().enumerate() {
                map.insert(name.clone(), sql_value_to_json(row.get_ref(idx)?));
            }
            Ok(map)
        })
        .map_err(db_err)?;
    let mut out = Vec::new();
    for r in rows {
        out.push(r.map_err(db_err)?);
    }
    Ok(out)
}

fn telemetry_params(rec: &TelemetryRecord) -> [SqlValue; 44] {
    let metadata_json = serde_json::to_string(&rec.metadata).unwrap_or_else(|_| "{}".into());
    [
        SqlValue::Real(rec.timestamp),
        SqlValue::Text(rec.model_id.clone()),
        SqlValue::Text(rec.engine.clone()),
        SqlValue::Text(rec.agent.clone()),
        SqlValue::Integer(rec.prompt_tokens),
        SqlValue::Integer(rec.prompt_tokens_evaluated),
        SqlValue::Integer(rec.completion_tokens),
        SqlValue::Integer(rec.total_tokens),
        SqlValue::Real(rec.latency_seconds),
        SqlValue::Real(rec.ttft),
        SqlValue::Real(rec.cost_usd),
        SqlValue::Real(rec.energy_joules),
        SqlValue::Real(rec.power_watts),
        SqlValue::Real(rec.gpu_utilization_pct),
        SqlValue::Real(rec.gpu_memory_used_gb),
        SqlValue::Real(rec.gpu_temperature_c),
        SqlValue::Real(rec.throughput_tok_per_sec),
        SqlValue::Real(rec.prefill_latency_seconds),
        SqlValue::Real(rec.decode_latency_seconds),
        SqlValue::Text(rec.energy_method.clone()),
        SqlValue::Text(rec.energy_vendor.clone()),
        SqlValue::Text(rec.batch_id.clone()),
        SqlValue::Integer(if rec.is_warmup { 1 } else { 0 }),
        SqlValue::Real(rec.cpu_energy_joules),
        SqlValue::Real(rec.gpu_energy_joules),
        SqlValue::Real(rec.dram_energy_joules),
        SqlValue::Real(rec.ane_energy_joules),
        SqlValue::Real(rec.soc_energy_joules),
        SqlValue::Text(rec.energy_basis.clone()),
        SqlValue::Real(rec.tokens_per_joule),
        SqlValue::Real(rec.energy_per_output_token_joules),
        SqlValue::Real(rec.throughput_per_watt),
        SqlValue::Real(rec.prefill_energy_joules),
        SqlValue::Real(rec.decode_energy_joules),
        SqlValue::Real(rec.mean_itl_ms),
        SqlValue::Real(rec.median_itl_ms),
        SqlValue::Real(rec.p90_itl_ms),
        SqlValue::Real(rec.p95_itl_ms),
        SqlValue::Real(rec.p99_itl_ms),
        SqlValue::Real(rec.std_itl_ms),
        SqlValue::Integer(if rec.is_streaming { 1 } else { 0 }),
        rec.token_counting_version
            .map(SqlValue::Integer)
            .unwrap_or(SqlValue::Null),
        rec.mining_session_id
            .clone()
            .map(SqlValue::Text)
            .unwrap_or(SqlValue::Null),
        SqlValue::Text(metadata_json),
    ]
}

fn flush_inner(inner: &mut StoreInner) -> Result<(), EdithError> {
    let conn = inner
        .conn
        .as_ref()
        .ok_or_else(|| db_err("TelemetryStore is closed"))?;
    if !inner.telemetry_batch.is_empty() || !inner.mining_batch.is_empty() {
        conn.execute_batch("BEGIN IMMEDIATE").map_err(db_err)?;
        let res = (|| {
            if !inner.telemetry_batch.is_empty() {
                let mut stmt = conn.prepare_cached(INSERT_TELEMETRY).map_err(db_err)?;
                for rec in inner.telemetry_batch.drain(..) {
                    let vals = telemetry_params(&rec);
                    stmt.execute(params_from_iter(vals.iter())).map_err(db_err)?;
                }
            }
            if !inner.mining_batch.is_empty() {
                let mut stmt = conn.prepare_cached(INSERT_MINING).map_err(db_err)?;
                for (recorded_at, stats) in inner.mining_batch.drain(..) {
                    stmt.execute(rusqlite::params![
                        recorded_at,
                        stats.provider_id,
                        stats.shares_submitted,
                        stats.shares_accepted,
                        stats.blocks_found,
                        stats.hashrate,
                        stats.uptime_seconds,
                        stats.last_share_at,
                        stats.last_error,
                        stats.payout_target,
                        stats.fees_owed,
                    ])
                    .map_err(db_err)?;
                }
            }
            conn.execute_batch("COMMIT").map_err(db_err)?;
            // Checkpoint committed WAL frames into the main DB file so separate
            // connections using Python's system libsqlite3 on Linux observe
            // flushed rows immediately without relying on cross-library -shm locks.
            let _ = conn.query_row("PRAGMA wal_checkpoint(TRUNCATE)", [], |_| Ok(()));
            Ok(())
        })();
        if res.is_err() {
            let _ = conn.execute_batch("ROLLBACK");
            return res;
        }
    }
    inner.last_flush = Instant::now();
    Ok(())
}

pub struct TelemetryStore {
    inner: Mutex<StoreInner>,
    _db_path: PathBuf,
}

impl TelemetryStore {
    /// Open or create a store with default immediate flush (`batch_size=1`).
    pub fn new(db_path: &Path) -> Result<Self, EdithError> {
        Self::with_batching(db_path, 1, 0.0)
    }

    /// Open or create a store with explicit batching configuration.
    pub fn with_batching(
        db_path: &Path,
        batch_size: usize,
        flush_interval_s: f64,
    ) -> Result<Self, EdithError> {
        if batch_size < 1 {
            return Err(db_err("batch_size must be >= 1"));
        }
        if flush_interval_s < 0.0 {
            return Err(db_err("flush_interval_seconds must be >= 0"));
        }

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
            "PRAGMA journal_mode=WAL;
             PRAGMA synchronous=NORMAL;
             PRAGMA busy_timeout=5000;",
        )
        .map_err(db_err)?;
        conn.execute_batch(CREATE_TABLE).map_err(db_err)?;
        conn.execute_batch(CREATE_MINING_STATS_TABLE).map_err(db_err)?;

        for (col_name, col_def) in MIGRATE_COLUMNS {
            let sql = format!("ALTER TABLE telemetry ADD COLUMN {col_name} {col_def}");
            let _ = conn.execute(&sql, []);
        }

        Ok(Self {
            inner: Mutex::new(StoreInner {
                conn: Some(conn),
                telemetry_batch: Vec::new(),
                mining_batch: Vec::new(),
                last_flush: Instant::now(),
                batch_size,
                flush_interval_s,
            }),
            _db_path: db_path.to_path_buf(),
        })
    }

    pub fn in_memory() -> Result<Self, EdithError> {
        Self::new(Path::new(":memory:"))
    }

    pub fn record(&self, rec: &TelemetryRecord) -> Result<(), EdithError> {
        let mut inner = self.inner.lock();
        if inner.conn.is_none() {
            return Err(db_err("TelemetryStore is closed"));
        }
        inner.telemetry_batch.push(rec.clone());
        let batch_full = inner.telemetry_batch.len() >= inner.batch_size
            || inner.mining_batch.len() >= inner.batch_size;
        let stale = inner.flush_interval_s > 0.0
            && inner.last_flush.elapsed().as_secs_f64() >= inner.flush_interval_s;
        if batch_full || stale {
            flush_inner(&mut inner)?;
        }
        Ok(())
    }

    pub fn record_mining_stats(&self, stats: &MiningStatsRecord) -> Result<(), EdithError> {
        let mut inner = self.inner.lock();
        if inner.conn.is_none() {
            return Err(db_err("TelemetryStore is closed"));
        }
        let now = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_secs_f64();
        inner.mining_batch.push((now, stats.clone()));
        let batch_full = inner.telemetry_batch.len() >= inner.batch_size
            || inner.mining_batch.len() >= inner.batch_size;
        let stale = inner.flush_interval_s > 0.0
            && inner.last_flush.elapsed().as_secs_f64() >= inner.flush_interval_s;
        if batch_full || stale {
            flush_inner(&mut inner)?;
        }
        Ok(())
    }

    pub fn flush(&self) -> Result<(), EdithError> {
        let mut inner = self.inner.lock();
        if inner.conn.is_none() {
            return Ok(());
        }
        flush_inner(&mut inner)
    }

    pub fn list_recent(&self, limit: usize) -> Result<Vec<Map<String, JsonValue>>, EdithError> {
        let mut inner = self.inner.lock();
        flush_inner(&mut inner)?;
        let conn = inner
            .conn
            .as_ref()
            .ok_or_else(|| db_err("TelemetryStore is closed"))?;
        query_rows_as_dicts(
            conn,
            "SELECT * FROM telemetry ORDER BY timestamp DESC LIMIT ?1",
            &[SqlValue::Integer(limit as i64)],
        )
    }

    pub fn list_recent_mining_stats(
        &self,
        limit: usize,
    ) -> Result<Vec<Map<String, JsonValue>>, EdithError> {
        let mut inner = self.inner.lock();
        flush_inner(&mut inner)?;
        let conn = inner
            .conn
            .as_ref()
            .ok_or_else(|| db_err("TelemetryStore is closed"))?;
        query_rows_as_dicts(
            conn,
            "SELECT * FROM mining_stats ORDER BY recorded_at DESC LIMIT ?1",
            &[SqlValue::Integer(limit as i64)],
        )
    }

    pub fn fetchall_raw(&self, sql: &str) -> Result<Vec<Vec<JsonValue>>, EdithError> {
        let mut inner = self.inner.lock();
        flush_inner(&mut inner)?;
        let conn = inner
            .conn
            .as_ref()
            .ok_or_else(|| db_err("TelemetryStore is closed"))?;
        let mut stmt = conn.prepare(sql).map_err(db_err)?;
        let col_count = stmt.column_count();
        let rows = stmt
            .query_map([], |row| {
                let mut vals = Vec::with_capacity(col_count);
                for i in 0..col_count {
                    vals.push(sql_value_to_json(row.get_ref(i)?));
                }
                Ok(vals)
            })
            .map_err(db_err)?;
        let mut out = Vec::new();
        for r in rows {
            out.push(r.map_err(db_err)?);
        }
        Ok(out)
    }

    pub fn pragmas(&self) -> Result<(String, i64, i64), EdithError> {
        let inner = self.inner.lock();
        let conn = inner
            .conn
            .as_ref()
            .ok_or_else(|| db_err("TelemetryStore is closed"))?;
        let jm: String = conn
            .query_row("PRAGMA journal_mode", [], |r| r.get(0))
            .map_err(db_err)?;
        let sync: i64 = conn
            .query_row("PRAGMA synchronous", [], |r| r.get(0))
            .map_err(db_err)?;
        let bt: i64 = conn
            .query_row("PRAGMA busy_timeout", [], |r| r.get(0))
            .map_err(db_err)?;
        Ok((jm, sync, bt))
    }

    pub fn count(&self) -> Result<usize, EdithError> {
        let mut inner = self.inner.lock();
        flush_inner(&mut inner)?;
        let conn = inner
            .conn
            .as_ref()
            .ok_or_else(|| db_err("TelemetryStore is closed"))?;
        let count: i64 = conn
            .query_row("SELECT COUNT(*) FROM telemetry", [], |row| row.get(0))
            .map_err(db_err)?;
        Ok(count as usize)
    }

    pub fn clear(&self) -> Result<(), EdithError> {
        let mut inner = self.inner.lock();
        inner.telemetry_batch.clear();
        inner.mining_batch.clear();
        let conn = inner
            .conn
            .as_ref()
            .ok_or_else(|| db_err("TelemetryStore is closed"))?;
        conn.execute("DELETE FROM telemetry", []).map_err(db_err)?;
        Ok(())
    }

    pub fn close(&self) -> Result<(), EdithError> {
        let mut inner = self.inner.lock();
        if inner.conn.is_none() {
            return Ok(());
        }
        let res = flush_inner(&mut inner);
        inner.conn.take();
        res
    }

    pub(crate) fn query_summary_totals(&self) -> Result<(usize, i64, f64, f64, f64, f64), EdithError> {
        let mut inner = self.inner.lock();
        flush_inner(&mut inner)?;
        let conn = inner
            .conn
            .as_ref()
            .ok_or_else(|| db_err("TelemetryStore is closed"))?;
        conn.query_row(
            "SELECT COUNT(*), COALESCE(SUM(total_tokens), 0), COALESCE(AVG(latency_seconds), 0.0),
                    COALESCE(AVG(throughput_tok_per_sec), 0.0), COALESCE(SUM(cost_usd), 0.0),
                    COALESCE(SUM(energy_joules), 0.0)
             FROM telemetry",
            [],
            |r| {
                Ok((
                    r.get::<_, i64>(0)? as usize,
                    r.get(1)?,
                    r.get(2)?,
                    r.get(3)?,
                    r.get(4)?,
                    r.get(5)?,
                ))
            },
        )
        .map_err(db_err)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_telemetry_store() {
        let store = TelemetryStore::in_memory().unwrap();
        let rec = TelemetryRecord {
            timestamp: 1000.0,
            model_id: "qwen3:8b".into(),
            prompt_tokens: 10,
            completion_tokens: 20,
            total_tokens: 30,
            latency_seconds: 0.5,
            ..Default::default()
        };
        store.record(&rec).unwrap();
        assert_eq!(store.count().unwrap(), 1);
    }

    #[test]
    fn test_telemetry_batching_and_close() {
        let dir = std::env::temp_dir().join(format!(
            "edith_tel_batch_{}.db",
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        let _ = std::fs::remove_file(&dir);
        let store = TelemetryStore::with_batching(&dir, 2, 0.0).unwrap();
        let rec = TelemetryRecord {
            timestamp: 1000.0,
            model_id: "m1".into(),
            ..Default::default()
        };
        store.record(&rec).unwrap();
        {
            let check = Connection::open(&dir).unwrap();
            let c: i64 = check
                .query_row("SELECT COUNT(*) FROM telemetry", [], |r| r.get(0))
                .unwrap();
            assert_eq!(c, 0);
        }
        store.record(&rec).unwrap();
        {
            let check = Connection::open(&dir).unwrap();
            let c: i64 = check
                .query_row("SELECT COUNT(*) FROM telemetry", [], |r| r.get(0))
                .unwrap();
            assert_eq!(c, 2);
        }
        store.close().unwrap();
        store.close().unwrap();
        let _ = std::fs::remove_file(&dir);
    }
}
