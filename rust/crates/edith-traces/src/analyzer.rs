//! TraceAnalyzer — compute statistics directly from stored traces in Rust.

use crate::store::TraceStore;
use openjarvis_core::{EdithError, Trace};
use serde::Serialize;
use std::collections::{BTreeMap, HashMap};

#[derive(Debug, Clone, Default, Serialize)]
pub struct TraceStats {
    pub count: usize,
    pub success_count: usize,
    pub failure_count: usize,
    pub avg_latency: f64,
    pub avg_tokens: f64,
    pub success_rate: f64,
}

#[derive(Debug, Clone, Default, Serialize)]
pub struct RouteStats {
    pub model: String,
    pub agent: String,
    pub count: usize,
    pub avg_latency: f64,
    pub avg_tokens: f64,
    pub success_rate: f64,
    pub avg_feedback: Option<f64>,
}

#[derive(Debug, Clone, Default, Serialize)]
pub struct ToolStats {
    pub tool_name: String,
    pub call_count: usize,
    pub avg_latency: f64,
    pub success_rate: f64,
}

#[derive(Debug, Clone, Default, Serialize)]
pub struct StepTypeStats {
    pub count: usize,
    pub avg_duration: f64,
    pub median_duration: f64,
    pub min_duration: f64,
    pub max_duration: f64,
    pub std_duration: f64,
    pub total_energy: f64,
    pub avg_input_tokens: f64,
    pub median_input_tokens: f64,
    pub min_input_tokens: f64,
    pub max_input_tokens: f64,
    pub std_input_tokens: f64,
    pub avg_output_tokens: f64,
    pub median_output_tokens: f64,
    pub min_output_tokens: f64,
    pub max_output_tokens: f64,
    pub std_output_tokens: f64,
}

#[derive(Debug, Clone, Default, Serialize)]
pub struct TraceSummary {
    pub total_traces: usize,
    pub total_steps: usize,
    pub avg_steps_per_trace: f64,
    pub avg_latency: f64,
    pub avg_tokens: f64,
    pub success_rate: f64,
    pub step_type_distribution: HashMap<String, usize>,
    pub total_energy_joules: f64,
    pub total_generate_energy_joules: f64,
    pub step_type_stats: HashMap<String, StepTypeStats>,
}

fn avg(vals: &[f64]) -> f64 {
    if vals.is_empty() {
        0.0
    } else {
        vals.iter().sum::<f64>() / vals.len() as f64
    }
}

fn median(vals: &[f64]) -> f64 {
    if vals.is_empty() {
        return 0.0;
    }
    let mut s = vals.to_vec();
    s.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let n = s.len();
    if n % 2 == 1 {
        s[n / 2]
    } else {
        (s[n / 2 - 1] + s[n / 2]) / 2.0
    }
}

fn sample_std(vals: &[f64]) -> f64 {
    if vals.len() <= 1 {
        return 0.0;
    }
    let m = avg(vals);
    let var = vals.iter().map(|v| (v - m).powi(2)).sum::<f64>() / (vals.len() - 1) as f64;
    var.sqrt()
}

fn min_val(vals: &[f64]) -> f64 {
    vals.iter()
        .copied()
        .reduce(f64::min)
        .unwrap_or(0.0)
}

fn max_val(vals: &[f64]) -> f64 {
    vals.iter()
        .copied()
        .reduce(f64::max)
        .unwrap_or(0.0)
}

fn looks_like_code(text: &str) -> bool {
    const INDICATORS: &[&str] = &[
        "def ",
        "class ",
        "import ",
        "function ",
        "const ",
        "var ",
        "```",
    ];
    INDICATORS.iter().any(|ind| text.contains(ind))
}

pub struct TraceAnalyzer<'a> {
    store: &'a TraceStore,
}

impl<'a> TraceAnalyzer<'a> {
    pub fn new(store: &'a TraceStore) -> Self {
        Self { store }
    }

    pub fn overall_stats(&self) -> Result<TraceStats, EdithError> {
        let traces = self.store.list_traces(10_000, 0)?;
        if traces.is_empty() {
            return Ok(TraceStats::default());
        }
        let count = traces.len();
        let success_count = traces
            .iter()
            .filter(|t| t.outcome.as_deref() == Some("success"))
            .count();
        let failure_count = traces
            .iter()
            .filter(|t| t.outcome.as_deref() == Some("failure"))
            .count();
        let avg_latency =
            traces.iter().map(|t| t.total_latency_seconds).sum::<f64>() / count as f64;
        let avg_tokens =
            traces.iter().map(|t| t.total_tokens as f64).sum::<f64>() / count as f64;
        Ok(TraceStats {
            count,
            success_count,
            failure_count,
            avg_latency,
            avg_tokens,
            success_rate: success_count as f64 / count as f64,
        })
    }

    pub fn stats_by_agent(&self) -> Result<HashMap<String, TraceStats>, EdithError> {
        let traces = self.store.list_traces(10_000, 0)?;
        let mut by_agent: HashMap<String, Vec<&Trace>> = HashMap::new();
        for t in &traces {
            by_agent.entry(t.agent.clone()).or_default().push(t);
        }
        let mut out = HashMap::new();
        for (agent, group) in by_agent {
            let count = group.len();
            let success_count = group
                .iter()
                .filter(|t| t.outcome.as_deref() == Some("success"))
                .count();
            let failure_count = group
                .iter()
                .filter(|t| t.outcome.as_deref() == Some("failure"))
                .count();
            let avg_latency =
                group.iter().map(|t| t.total_latency_seconds).sum::<f64>() / count as f64;
            let avg_tokens =
                group.iter().map(|t| t.total_tokens as f64).sum::<f64>() / count as f64;
            out.insert(
                agent,
                TraceStats {
                    count,
                    success_count,
                    failure_count,
                    avg_latency,
                    avg_tokens,
                    success_rate: success_count as f64 / count as f64,
                },
            );
        }
        Ok(out)
    }

    pub fn stats_by_model(&self) -> Result<HashMap<String, TraceStats>, EdithError> {
        let traces = self.store.list_traces(10_000, 0)?;
        let mut by_model: HashMap<String, Vec<&Trace>> = HashMap::new();
        for t in &traces {
            by_model.entry(t.model.clone()).or_default().push(t);
        }
        let mut out = HashMap::new();
        for (model, group) in by_model {
            let count = group.len();
            let success_count = group
                .iter()
                .filter(|t| t.outcome.as_deref() == Some("success"))
                .count();
            let avg_latency =
                group.iter().map(|t| t.total_latency_seconds).sum::<f64>() / count as f64;
            let avg_tokens =
                group.iter().map(|t| t.total_tokens as f64).sum::<f64>() / count as f64;
            out.insert(
                model,
                TraceStats {
                    count,
                    success_count,
                    failure_count: count - success_count,
                    avg_latency,
                    avg_tokens,
                    success_rate: success_count as f64 / count as f64,
                },
            );
        }
        Ok(out)
    }

    pub fn summary(
        &self,
        since: Option<f64>,
        until: Option<f64>,
    ) -> Result<TraceSummary, EdithError> {
        let traces = self
            .store
            .list_traces_filtered(None, None, None, since, until, 10_000)?;
        if traces.is_empty() {
            return Ok(TraceSummary::default());
        }
        let total_steps: usize = traces.iter().map(|t| t.steps.len()).sum();
        let evaluated = traces.iter().filter(|t| t.outcome.is_some()).count();
        let successes = traces
            .iter()
            .filter(|t| t.outcome.as_deref() == Some("success"))
            .count();

        let mut step_dist: HashMap<String, usize> = HashMap::new();
        let mut total_energy = 0.0;
        let mut generate_energy = 0.0;
        #[derive(Default)]
        struct Acc {
            durations: Vec<f64>,
            energies: Vec<f64>,
            in_tok: Vec<f64>,
            out_tok: Vec<f64>,
        }
        let mut step_data: HashMap<String, Acc> = HashMap::new();

        for t in &traces {
            for s in &t.steps {
                let key = s.step_type.to_string();
                *step_dist.entry(key.clone()).or_insert(0) += 1;
                let energy = s
                    .metadata
                    .get("energy_joules")
                    .and_then(|v| v.as_f64())
                    .unwrap_or(0.0);
                total_energy += energy;
                if key == "generate" {
                    generate_energy += energy;
                }
                let acc = step_data.entry(key).or_default();
                acc.durations.push(s.duration_seconds);
                acc.energies.push(energy);
                acc.in_tok.push(
                    s.output
                        .get("prompt_tokens")
                        .and_then(|v| v.as_f64())
                        .unwrap_or(0.0),
                );
                acc.out_tok.push(
                    s.output
                        .get("completion_tokens")
                        .and_then(|v| v.as_f64())
                        .unwrap_or(0.0),
                );
            }
        }

        let mut step_type_stats = HashMap::new();
        for (key, acc) in step_data {
            step_type_stats.insert(
                key,
                StepTypeStats {
                    count: acc.durations.len(),
                    avg_duration: avg(&acc.durations),
                    median_duration: median(&acc.durations),
                    min_duration: min_val(&acc.durations),
                    max_duration: max_val(&acc.durations),
                    std_duration: sample_std(&acc.durations),
                    total_energy: acc.energies.iter().sum(),
                    avg_input_tokens: avg(&acc.in_tok),
                    median_input_tokens: median(&acc.in_tok),
                    min_input_tokens: min_val(&acc.in_tok),
                    max_input_tokens: max_val(&acc.in_tok),
                    std_input_tokens: sample_std(&acc.in_tok),
                    avg_output_tokens: avg(&acc.out_tok),
                    median_output_tokens: median(&acc.out_tok),
                    min_output_tokens: min_val(&acc.out_tok),
                    max_output_tokens: max_val(&acc.out_tok),
                    std_output_tokens: sample_std(&acc.out_tok),
                },
            );
        }

        let latencies: Vec<f64> = traces.iter().map(|t| t.total_latency_seconds).collect();
        let tokens: Vec<f64> = traces.iter().map(|t| t.total_tokens as f64).collect();

        Ok(TraceSummary {
            total_traces: traces.len(),
            total_steps,
            avg_steps_per_trace: total_steps as f64 / traces.len() as f64,
            avg_latency: avg(&latencies),
            avg_tokens: avg(&tokens),
            success_rate: if evaluated > 0 {
                successes as f64 / evaluated as f64
            } else {
                0.0
            },
            step_type_distribution: step_dist,
            total_energy_joules: total_energy,
            total_generate_energy_joules: generate_energy,
            step_type_stats,
        })
    }

    pub fn per_route_stats(
        &self,
        since: Option<f64>,
        until: Option<f64>,
    ) -> Result<Vec<RouteStats>, EdithError> {
        let traces = self
            .store
            .list_traces_filtered(None, None, None, since, until, 10_000)?;
        let mut groups: BTreeMap<(String, String), Vec<&Trace>> = BTreeMap::new();
        for t in &traces {
            groups
                .entry((t.model.clone(), t.agent.clone()))
                .or_default()
                .push(t);
        }
        Ok(groups
            .into_iter()
            .map(|((model, agent), group)| {
                let evaluated = group.iter().filter(|t| t.outcome.is_some()).count();
                let successes = group
                    .iter()
                    .filter(|t| t.outcome.as_deref() == Some("success"))
                    .count();
                let feedbacks: Vec<f64> = group.iter().filter_map(|t| t.feedback).collect();
                let latencies: Vec<f64> = group.iter().map(|t| t.total_latency_seconds).collect();
                let tokens: Vec<f64> = group.iter().map(|t| t.total_tokens as f64).collect();
                RouteStats {
                    model,
                    agent,
                    count: group.len(),
                    avg_latency: avg(&latencies),
                    avg_tokens: avg(&tokens),
                    success_rate: if evaluated > 0 {
                        successes as f64 / evaluated as f64
                    } else {
                        0.0
                    },
                    avg_feedback: if feedbacks.is_empty() {
                        None
                    } else {
                        Some(avg(&feedbacks))
                    },
                }
            })
            .collect())
    }

    pub fn per_tool_stats(
        &self,
        since: Option<f64>,
        until: Option<f64>,
    ) -> Result<Vec<ToolStats>, EdithError> {
        let traces = self
            .store
            .list_traces_filtered(None, None, None, since, until, 10_000)?;
        let mut tools: BTreeMap<String, (usize, Vec<f64>, usize)> = BTreeMap::new();
        for t in &traces {
            for s in &t.steps {
                if s.step_type.to_string() != "tool_call" {
                    continue;
                }
                let name = s
                    .input
                    .get("tool")
                    .and_then(|v| v.as_str())
                    .unwrap_or("unknown")
                    .to_string();
                let entry = tools.entry(name).or_insert((0, Vec::new(), 0));
                entry.0 += 1;
                entry.1.push(s.duration_seconds);
                let ok = match s.output.get("success") {
                    Some(serde_json::Value::Bool(b)) => *b,
                    Some(serde_json::Value::Number(n)) => n.as_f64().unwrap_or(0.0) != 0.0,
                    Some(serde_json::Value::String(st)) => !st.is_empty(),
                    _ => false,
                };
                if ok {
                    entry.2 += 1;
                }
            }
        }
        Ok(tools
            .into_iter()
            .map(|(tool_name, (count, latencies, successes))| ToolStats {
                tool_name,
                call_count: count,
                avg_latency: avg(&latencies),
                success_rate: if count > 0 {
                    successes as f64 / count as f64
                } else {
                    0.0
                },
            })
            .collect())
    }

    pub fn traces_for_query_type(
        &self,
        has_code: bool,
        min_length: Option<usize>,
        max_length: Option<usize>,
        since: Option<f64>,
        until: Option<f64>,
    ) -> Result<Vec<Trace>, EdithError> {
        let traces = self
            .store
            .list_traces_filtered(None, None, None, since, until, 10_000)?;
        Ok(traces
            .into_iter()
            .filter(|t| {
                if has_code && !looks_like_code(&t.query) {
                    return false;
                }
                let len = t.query.chars().count();
                if let Some(mn) = min_length {
                    if len < mn {
                        return false;
                    }
                }
                if let Some(mx) = max_length {
                    if len > mx {
                        return false;
                    }
                }
                true
            })
            .collect())
    }

    pub fn export_traces(
        &self,
        since: Option<f64>,
        until: Option<f64>,
        limit: usize,
    ) -> Result<Vec<Trace>, EdithError> {
        self.store
            .list_traces_filtered(None, None, None, since, until, limit)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use openjarvis_core::{StepType, TraceStep};

    #[test]
    fn test_analyzer_summary_and_stats() {
        let store = TraceStore::in_memory().unwrap();
        let mut meta = HashMap::new();
        meta.insert("energy_joules".into(), serde_json::json!(10.0));
        let mut out = HashMap::new();
        out.insert("prompt_tokens".into(), serde_json::json!(50));
        out.insert("completion_tokens".into(), serde_json::json!(25));
        store
            .save(&Trace {
                trace_id: "t1".into(),
                query: "def foo(): pass".into(),
                agent: "coder".into(),
                model: "m1".into(),
                outcome: Some("success".into()),
                feedback: Some(0.9),
                total_tokens: 75,
                total_latency_seconds: 1.5,
                steps: vec![TraceStep {
                    step_type: StepType::Generate,
                    timestamp: 1.0,
                    duration_seconds: 1.5,
                    input: HashMap::new(),
                    output: out,
                    metadata: meta,
                }],
                ..Default::default()
            })
            .unwrap();
        let analyzer = TraceAnalyzer::new(&store);
        let s = analyzer.summary(None, None).unwrap();
        assert_eq!(s.total_traces, 1);
        assert!((s.total_energy_joules - 10.0).abs() < 1e-9);
        assert_eq!(s.step_type_stats["generate"].count, 1);
        assert_eq!(analyzer.per_route_stats(None, None).unwrap().len(), 1);
        assert_eq!(
            analyzer
                .traces_for_query_type(true, None, None, None, None)
                .unwrap()
                .len(),
            1
        );
    }
}
