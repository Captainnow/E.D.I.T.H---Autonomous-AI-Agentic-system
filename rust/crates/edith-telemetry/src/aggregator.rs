//! TelemetryAggregator — read-only SQL aggregation queries over telemetry DBs.

use crate::store::{db_err, query_rows_as_dicts, TelemetryStore};
use openjarvis_core::EdithError;
use parking_lot::Mutex;
use rusqlite::{params_from_iter, types::Value as SqlValue, Connection};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value as JsonValue};
use std::path::Path;

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct AggregateStats {
    pub total_requests: usize,
    pub total_tokens: i64,
    pub avg_latency: f64,
    pub avg_throughput: f64,
    pub total_cost: f64,
    pub total_energy: f64,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct ModelStats {
    pub model_id: String,
    pub call_count: i64,
    pub total_tokens: i64,
    pub prompt_tokens: i64,
    pub prompt_tokens_evaluated: i64,
    pub completion_tokens: i64,
    pub total_latency: f64,
    pub avg_latency: f64,
    pub total_cost: f64,
    pub avg_ttft: f64,
    pub total_energy_joules: f64,
    pub avg_gpu_utilization_pct: f64,
    pub avg_throughput_tok_per_sec: f64,
    pub avg_tokens_per_joule: f64,
    pub avg_energy_per_output_token_joules: f64,
    pub avg_throughput_per_watt: f64,
    pub total_prefill_energy_joules: f64,
    pub total_decode_energy_joules: f64,
    pub total_ane_energy_joules: f64,
    pub total_soc_energy_joules: f64,
    pub avg_mean_itl_ms: f64,
    pub avg_median_itl_ms: f64,
    pub avg_p95_itl_ms: f64,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct EngineStats {
    pub engine: String,
    pub call_count: i64,
    pub total_tokens: i64,
    pub total_latency: f64,
    pub avg_latency: f64,
    pub total_cost: f64,
    pub avg_ttft: f64,
    pub total_energy_joules: f64,
    pub avg_gpu_utilization_pct: f64,
    pub avg_throughput_tok_per_sec: f64,
    pub avg_tokens_per_joule: f64,
    pub avg_energy_per_output_token_joules: f64,
    pub avg_throughput_per_watt: f64,
    pub total_prefill_energy_joules: f64,
    pub total_decode_energy_joules: f64,
    pub total_ane_energy_joules: f64,
    pub total_soc_energy_joules: f64,
    pub avg_mean_itl_ms: f64,
    pub avg_median_itl_ms: f64,
    pub avg_p95_itl_ms: f64,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct AggregatedStats {
    pub total_calls: i64,
    pub total_tokens: i64,
    pub total_cost: f64,
    pub total_latency: f64,
    pub total_energy_joules: f64,
    pub avg_throughput_tok_per_sec: f64,
    pub avg_gpu_utilization_pct: f64,
    pub avg_energy_per_output_token_joules: f64,
    pub avg_throughput_per_watt: f64,
    pub total_prefill_energy_joules: f64,
    pub total_decode_energy_joules: f64,
    pub total_ane_energy_joules: f64,
    pub total_soc_energy_joules: f64,
    pub avg_mean_itl_ms: f64,
    pub avg_median_itl_ms: f64,
    pub avg_p95_itl_ms: f64,
    pub per_model: Vec<ModelStats>,
    pub per_engine: Vec<EngineStats>,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct BatchStats {
    pub batch_id: String,
    pub total_requests: i64,
    pub total_tokens: i64,
    pub total_energy_joules: f64,
    pub energy_per_token_joules: f64,
}

pub struct TelemetryAggregator;

impl TelemetryAggregator {
    pub fn stats(store: &TelemetryStore) -> Result<AggregateStats, EdithError> {
        let (total_requests, total_tokens, avg_latency, avg_throughput, total_cost, total_energy) =
            store.query_summary_totals()?;
        Ok(AggregateStats {
            total_requests,
            total_tokens,
            avg_latency,
            avg_throughput,
            total_cost,
            total_energy,
        })
    }
}

/// Persistent SQLite reader matching Python `edith.telemetry.aggregator.TelemetryAggregator`.
pub struct TelemetryAggregatorDb {
    conn: Mutex<Option<Connection>>,
}

fn safe_col(conn: &Connection, col_name: &str) -> bool {
    conn.prepare(&format!("SELECT {col_name} FROM telemetry LIMIT 0"))
        .is_ok()
}

fn time_filter(
    conn: &Connection,
    since: Option<f64>,
    until: Option<f64>,
    methodology_version: Option<i64>,
) -> (String, Vec<SqlValue>) {
    let mut clauses = Vec::new();
    let mut params = Vec::new();
    if let Some(s) = since {
        clauses.push("timestamp >= ?");
        params.push(SqlValue::Real(s));
    }
    if let Some(u) = until {
        clauses.push("timestamp <= ?");
        params.push(SqlValue::Real(u));
    }
    if let Some(ver) = methodology_version {
        if safe_col(conn, "token_counting_version") {
            clauses.push("token_counting_version = ?");
            params.push(SqlValue::Integer(ver));
        }
    }
    if clauses.is_empty() {
        (String::new(), params)
    } else {
        (format!(" WHERE {}", clauses.join(" AND ")), params)
    }
}

impl TelemetryAggregatorDb {
    pub fn open(db_path: &Path) -> Result<Self, EdithError> {
        let conn = if db_path.as_os_str() == ":memory:" {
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
        Ok(Self {
            conn: Mutex::new(Some(conn)),
        })
    }

    fn with_conn<T>(
        &self,
        f: impl FnOnce(&Connection) -> Result<T, EdithError>,
    ) -> Result<T, EdithError> {
        let guard = self.conn.lock();
        let conn = guard
            .as_ref()
            .ok_or_else(|| db_err("TelemetryAggregator is closed"))?;
        f(conn)
    }

    pub fn pragmas(&self) -> Result<(String, i64, i64), EdithError> {
        self.with_conn(|conn| {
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
        })
    }

    pub fn per_model_stats(
        &self,
        since: Option<f64>,
        until: Option<f64>,
        methodology_version: Option<i64>,
    ) -> Result<Vec<ModelStats>, EdithError> {
        self.with_conn(|conn| {
            let (where_sql, params) = time_filter(conn, since, until, methodology_version);
            let has_pte = safe_col(conn, "prompt_tokens_evaluated");
            let has_tpj = safe_col(conn, "tokens_per_joule");
            let has_derived = safe_col(conn, "energy_per_output_token_joules");
            let has_phase = safe_col(conn, "prefill_energy_joules");
            let has_itl = safe_col(conn, "mean_itl_ms");
            let has_rails = safe_col(conn, "ane_energy_joules");

            let mut extra = String::new();
            extra.push_str(if has_pte {
                ", COALESCE(SUM(prompt_tokens_evaluated), 0)"
            } else {
                ", 0"
            });
            extra.push_str(if has_tpj {
                ", COALESCE(AVG(tokens_per_joule), 0.0)"
            } else {
                ", 0.0"
            });
            extra.push_str(if has_derived {
                ", COALESCE(AVG(energy_per_output_token_joules), 0.0), COALESCE(AVG(throughput_per_watt), 0.0)"
            } else {
                ", 0.0, 0.0"
            });
            extra.push_str(if has_phase {
                ", COALESCE(SUM(prefill_energy_joules), 0.0), COALESCE(SUM(decode_energy_joules), 0.0)"
            } else {
                ", 0.0, 0.0"
            });
            extra.push_str(if has_itl {
                ", COALESCE(AVG(mean_itl_ms), 0.0), COALESCE(AVG(median_itl_ms), 0.0), COALESCE(AVG(p95_itl_ms), 0.0)"
            } else {
                ", 0.0, 0.0, 0.0"
            });
            extra.push_str(if has_rails {
                ", COALESCE(SUM(ane_energy_joules), 0.0), COALESCE(SUM(soc_energy_joules), 0.0)"
            } else {
                ", 0.0, 0.0"
            });

            let sql = format!(
                "SELECT model_id, COUNT(*), COALESCE(SUM(total_tokens), 0),
                        COALESCE(SUM(prompt_tokens), 0), COALESCE(SUM(completion_tokens), 0),
                        COALESCE(SUM(latency_seconds), 0.0), COALESCE(AVG(latency_seconds), 0.0),
                        COALESCE(SUM(cost_usd), 0.0), COALESCE(AVG(ttft), 0.0),
                        COALESCE(SUM(energy_joules), 0.0), COALESCE(AVG(gpu_utilization_pct), 0.0),
                        COALESCE(AVG(throughput_tok_per_sec), 0.0){extra}
                 FROM telemetry{where_sql}
                 GROUP BY model_id ORDER BY COUNT(*) DESC"
            );

            let mut stmt = conn.prepare(&sql).map_err(db_err)?;
            let rows = stmt
                .query_map(params_from_iter(params.iter()), |r| {
                    Ok(ModelStats {
                        model_id: r.get(0)?,
                        call_count: r.get(1)?,
                        total_tokens: r.get(2)?,
                        prompt_tokens: r.get(3)?,
                        completion_tokens: r.get(4)?,
                        total_latency: r.get(5)?,
                        avg_latency: r.get(6)?,
                        total_cost: r.get(7)?,
                        avg_ttft: r.get(8)?,
                        total_energy_joules: r.get(9)?,
                        avg_gpu_utilization_pct: r.get(10)?,
                        avg_throughput_tok_per_sec: r.get(11)?,
                        prompt_tokens_evaluated: r.get(12)?,
                        avg_tokens_per_joule: r.get(13)?,
                        avg_energy_per_output_token_joules: r.get(14)?,
                        avg_throughput_per_watt: r.get(15)?,
                        total_prefill_energy_joules: r.get(16)?,
                        total_decode_energy_joules: r.get(17)?,
                        avg_mean_itl_ms: r.get(18)?,
                        avg_median_itl_ms: r.get(19)?,
                        avg_p95_itl_ms: r.get(20)?,
                        total_ane_energy_joules: r.get(21)?,
                        total_soc_energy_joules: r.get(22)?,
                    })
                })
                .map_err(db_err)?;
            let mut out = Vec::new();
            for row in rows {
                out.push(row.map_err(db_err)?);
            }
            Ok(out)
        })
    }

    pub fn per_engine_stats(
        &self,
        since: Option<f64>,
        until: Option<f64>,
        methodology_version: Option<i64>,
    ) -> Result<Vec<EngineStats>, EdithError> {
        self.with_conn(|conn| {
            let (where_sql, params) = time_filter(conn, since, until, methodology_version);
            let has_tpj = safe_col(conn, "tokens_per_joule");
            let has_derived = safe_col(conn, "energy_per_output_token_joules");
            let has_phase = safe_col(conn, "prefill_energy_joules");
            let has_itl = safe_col(conn, "mean_itl_ms");
            let has_rails = safe_col(conn, "ane_energy_joules");

            let mut extra = String::new();
            extra.push_str(if has_tpj {
                ", COALESCE(AVG(tokens_per_joule), 0.0)"
            } else {
                ", 0.0"
            });
            extra.push_str(if has_derived {
                ", COALESCE(AVG(energy_per_output_token_joules), 0.0), COALESCE(AVG(throughput_per_watt), 0.0)"
            } else {
                ", 0.0, 0.0"
            });
            extra.push_str(if has_phase {
                ", COALESCE(SUM(prefill_energy_joules), 0.0), COALESCE(SUM(decode_energy_joules), 0.0)"
            } else {
                ", 0.0, 0.0"
            });
            extra.push_str(if has_itl {
                ", COALESCE(AVG(mean_itl_ms), 0.0), COALESCE(AVG(median_itl_ms), 0.0), COALESCE(AVG(p95_itl_ms), 0.0)"
            } else {
                ", 0.0, 0.0, 0.0"
            });
            extra.push_str(if has_rails {
                ", COALESCE(SUM(ane_energy_joules), 0.0), COALESCE(SUM(soc_energy_joules), 0.0)"
            } else {
                ", 0.0, 0.0"
            });

            let sql = format!(
                "SELECT engine, COUNT(*), COALESCE(SUM(total_tokens), 0),
                        COALESCE(SUM(latency_seconds), 0.0), COALESCE(AVG(latency_seconds), 0.0),
                        COALESCE(SUM(cost_usd), 0.0), COALESCE(AVG(ttft), 0.0),
                        COALESCE(SUM(energy_joules), 0.0), COALESCE(AVG(gpu_utilization_pct), 0.0),
                        COALESCE(AVG(throughput_tok_per_sec), 0.0){extra}
                 FROM telemetry{where_sql}
                 GROUP BY engine ORDER BY COUNT(*) DESC"
            );

            let mut stmt = conn.prepare(&sql).map_err(db_err)?;
            let rows = stmt
                .query_map(params_from_iter(params.iter()), |r| {
                    Ok(EngineStats {
                        engine: r.get(0)?,
                        call_count: r.get(1)?,
                        total_tokens: r.get(2)?,
                        total_latency: r.get(3)?,
                        avg_latency: r.get(4)?,
                        total_cost: r.get(5)?,
                        avg_ttft: r.get(6)?,
                        total_energy_joules: r.get(7)?,
                        avg_gpu_utilization_pct: r.get(8)?,
                        avg_throughput_tok_per_sec: r.get(9)?,
                        avg_tokens_per_joule: r.get(10)?,
                        avg_energy_per_output_token_joules: r.get(11)?,
                        avg_throughput_per_watt: r.get(12)?,
                        total_prefill_energy_joules: r.get(13)?,
                        total_decode_energy_joules: r.get(14)?,
                        avg_mean_itl_ms: r.get(15)?,
                        avg_median_itl_ms: r.get(16)?,
                        avg_p95_itl_ms: r.get(17)?,
                        total_ane_energy_joules: r.get(18)?,
                        total_soc_energy_joules: r.get(19)?,
                    })
                })
                .map_err(db_err)?;
            let mut out = Vec::new();
            for row in rows {
                out.push(row.map_err(db_err)?);
            }
            Ok(out)
        })
    }

    pub fn summary(
        &self,
        since: Option<f64>,
        until: Option<f64>,
        methodology_version: Option<i64>,
    ) -> Result<AggregatedStats, EdithError> {
        let model_stats = self.per_model_stats(since, until, methodology_version)?;
        let engine_stats = self.per_engine_stats(since, until, methodology_version)?;
        let total_calls: i64 = model_stats.iter().map(|m| m.call_count).sum();
        let wavg = |f: fn(&ModelStats) -> f64| -> f64 {
            if total_calls == 0 {
                0.0
            } else {
                model_stats
                    .iter()
                    .map(|m| f(m) * m.call_count as f64)
                    .sum::<f64>()
                    / total_calls as f64
            }
        };
        Ok(AggregatedStats {
            total_calls,
            total_tokens: model_stats.iter().map(|m| m.total_tokens).sum(),
            total_cost: model_stats.iter().map(|m| m.total_cost).sum(),
            total_latency: model_stats.iter().map(|m| m.total_latency).sum(),
            total_energy_joules: model_stats.iter().map(|m| m.total_energy_joules).sum(),
            avg_throughput_tok_per_sec: wavg(|m| m.avg_throughput_tok_per_sec),
            avg_gpu_utilization_pct: wavg(|m| m.avg_gpu_utilization_pct),
            avg_energy_per_output_token_joules: wavg(|m| m.avg_energy_per_output_token_joules),
            avg_throughput_per_watt: wavg(|m| m.avg_throughput_per_watt),
            total_prefill_energy_joules: model_stats
                .iter()
                .map(|m| m.total_prefill_energy_joules)
                .sum(),
            total_decode_energy_joules: model_stats
                .iter()
                .map(|m| m.total_decode_energy_joules)
                .sum(),
            total_ane_energy_joules: model_stats
                .iter()
                .map(|m| m.total_ane_energy_joules)
                .sum(),
            total_soc_energy_joules: model_stats
                .iter()
                .map(|m| m.total_soc_energy_joules)
                .sum(),
            avg_mean_itl_ms: wavg(|m| m.avg_mean_itl_ms),
            avg_median_itl_ms: wavg(|m| m.avg_median_itl_ms),
            avg_p95_itl_ms: wavg(|m| m.avg_p95_itl_ms),
            per_model: model_stats,
            per_engine: engine_stats,
        })
    }

    pub fn per_batch_stats(
        &self,
        since: Option<f64>,
        until: Option<f64>,
        exclude_warmup: bool,
    ) -> Result<Vec<BatchStats>, EdithError> {
        self.with_conn(|conn| {
            let mut clauses = vec!["batch_id != ''"];
            let mut params = Vec::new();
            if let Some(s) = since {
                clauses.push("timestamp >= ?");
                params.push(SqlValue::Real(s));
            }
            if let Some(u) = until {
                clauses.push("timestamp <= ?");
                params.push(SqlValue::Real(u));
            }
            if exclude_warmup {
                clauses.push("is_warmup = 0");
            }
            let sql = format!(
                "SELECT batch_id, COUNT(*), COALESCE(SUM(prompt_tokens + completion_tokens), 0),
                        COALESCE(SUM(energy_joules), 0.0)
                 FROM telemetry WHERE {}
                 GROUP BY batch_id ORDER BY COUNT(*) DESC",
                clauses.join(" AND ")
            );
            let mut stmt = conn.prepare(&sql).map_err(db_err)?;
            let rows = stmt
                .query_map(params_from_iter(params.iter()), |r| {
                    let total_tokens: i64 = r.get(2)?;
                    let total_energy: f64 = r.get(3)?;
                    Ok(BatchStats {
                        batch_id: r.get(0)?,
                        total_requests: r.get(1)?,
                        total_tokens,
                        total_energy_joules: total_energy,
                        energy_per_token_joules: if total_tokens > 0 {
                            total_energy / total_tokens as f64
                        } else {
                            0.0
                        },
                    })
                })
                .map_err(db_err)?;
            let mut out = Vec::new();
            for row in rows {
                out.push(row.map_err(db_err)?);
            }
            Ok(out)
        })
    }

    pub fn export_records(
        &self,
        since: Option<f64>,
        until: Option<f64>,
    ) -> Result<Vec<Map<String, JsonValue>>, EdithError> {
        self.with_conn(|conn| {
            let (where_sql, params) = time_filter(conn, since, until, None);
            let sql = format!("SELECT * FROM telemetry{where_sql} ORDER BY timestamp");
            query_rows_as_dicts(conn, &sql, &params)
        })
    }

    pub fn record_count(&self) -> Result<i64, EdithError> {
        self.with_conn(|conn| {
            conn.query_row("SELECT COUNT(*) FROM telemetry", [], |r| r.get(0))
                .map_err(db_err)
        })
    }

    pub fn clear(&self) -> Result<i64, EdithError> {
        self.with_conn(|conn| {
            let count: i64 = conn
                .query_row("SELECT COUNT(*) FROM telemetry", [], |r| r.get(0))
                .map_err(db_err)?;
            conn.execute("DELETE FROM telemetry", []).map_err(db_err)?;
            Ok(count)
        })
    }

    pub fn close(&self) {
        self.conn.lock().take();
    }
}
