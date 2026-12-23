//! PyO3 bindings for trace types.

use pyo3::prelude::*;
use std::sync::Arc;

#[pyclass(name = "TraceStore")]
pub struct PyTraceStore {
    pub inner: Arc<openjarvis_traces::TraceStore>,
}

#[pymethods]
impl PyTraceStore {
    #[new]
    #[pyo3(signature = (path=None))]
    fn new(path: Option<&str>) -> PyResult<Self> {
        let inner = match path {
            Some(p) => openjarvis_traces::TraceStore::new(std::path::Path::new(p)),
            None => openjarvis_traces::TraceStore::in_memory(),
        }
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(Self {
            inner: Arc::new(inner),
        })
    }

    fn count(&self) -> PyResult<usize> {
        self.inner
            .count()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    fn save(&self, trace_json: &str) -> PyResult<()> {
        let trace: openjarvis_core::Trace = serde_json::from_str(trace_json)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
        self.inner
            .save(&trace)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    fn get(&self, trace_id: &str) -> PyResult<Option<String>> {
        let trace = self
            .inner
            .get(trace_id)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(trace.map(|t| serde_json::to_string(&t).unwrap_or_else(|_| "{}".into())))
    }

    #[pyo3(signature = (agent=None, model=None, outcome=None, since=None, until=None, limit=100))]
    fn list_traces(
        &self,
        agent: Option<&str>,
        model: Option<&str>,
        outcome: Option<&str>,
        since: Option<f64>,
        until: Option<f64>,
        limit: usize,
    ) -> PyResult<String> {
        let traces = self
            .inner
            .list_traces_filtered(agent, model, outcome, since, until, limit)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(serde_json::to_string(&traces).unwrap_or_else(|_| "[]".into()))
    }

    #[pyo3(signature = (query, agent=None, limit=20))]
    fn search(&self, query: &str, agent: Option<&str>, limit: usize) -> PyResult<String> {
        let hits = self
            .inner
            .search(query, agent, limit)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(serde_json::to_string(&hits).unwrap_or_else(|_| "[]".into()))
    }

    fn update_feedback(&self, trace_id: &str, score: f64) -> PyResult<bool> {
        self.inner
            .update_feedback(trace_id, score)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    fn close(&self) {
        self.inner.close();
    }
}

#[pyclass(name = "TraceCollector")]
pub struct PyTraceCollector {
    inner: openjarvis_traces::TraceCollector,
}

#[pymethods]
impl PyTraceCollector {
    #[new]
    fn new(store: &PyTraceStore) -> Self {
        Self {
            inner: openjarvis_traces::TraceCollector::new(Arc::clone(&store.inner)),
        }
    }

    fn active_count(&self) -> usize {
        self.inner.active_count()
    }
}

/// TraceAnalyzer wraps stats computation over a TraceStore.
/// Since the Rust TraceAnalyzer has a lifetime parameter, we own the store
/// and create the analyzer on each call.
#[pyclass(name = "TraceAnalyzer")]
pub struct PyTraceAnalyzer {
    store: Arc<openjarvis_traces::TraceStore>,
}

#[pymethods]
impl PyTraceAnalyzer {
    #[new]
    fn new(store: &PyTraceStore) -> Self {
        Self {
            store: Arc::clone(&store.inner),
        }
    }

    fn stats(&self) -> PyResult<String> {
        let analyzer = openjarvis_traces::TraceAnalyzer::new(&self.store);
        let stats = analyzer
            .overall_stats()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(serde_json::to_string(&stats).unwrap_or_default())
    }

    fn stats_by_agent(&self) -> PyResult<String> {
        let analyzer = openjarvis_traces::TraceAnalyzer::new(&self.store);
        let stats = analyzer
            .stats_by_agent()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(serde_json::to_string(&stats).unwrap_or_default())
    }

    fn stats_by_model(&self) -> PyResult<String> {
        let analyzer = openjarvis_traces::TraceAnalyzer::new(&self.store);
        let stats = analyzer
            .stats_by_model()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(serde_json::to_string(&stats).unwrap_or_default())
    }

    #[pyo3(signature = (since=None, until=None))]
    fn summary(&self, since: Option<f64>, until: Option<f64>) -> PyResult<String> {
        let analyzer = openjarvis_traces::TraceAnalyzer::new(&self.store);
        let s = analyzer
            .summary(since, until)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(serde_json::to_string(&s).unwrap_or_else(|_| "{}".into()))
    }

    #[pyo3(signature = (since=None, until=None))]
    fn per_route_stats(&self, since: Option<f64>, until: Option<f64>) -> PyResult<String> {
        let analyzer = openjarvis_traces::TraceAnalyzer::new(&self.store);
        let rows = analyzer
            .per_route_stats(since, until)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(serde_json::to_string(&rows).unwrap_or_else(|_| "[]".into()))
    }

    #[pyo3(signature = (since=None, until=None))]
    fn per_tool_stats(&self, since: Option<f64>, until: Option<f64>) -> PyResult<String> {
        let analyzer = openjarvis_traces::TraceAnalyzer::new(&self.store);
        let rows = analyzer
            .per_tool_stats(since, until)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(serde_json::to_string(&rows).unwrap_or_else(|_| "[]".into()))
    }

    #[pyo3(signature = (has_code=false, min_length=None, max_length=None, since=None, until=None))]
    fn traces_for_query_type(
        &self,
        has_code: bool,
        min_length: Option<usize>,
        max_length: Option<usize>,
        since: Option<f64>,
        until: Option<f64>,
    ) -> PyResult<String> {
        let analyzer = openjarvis_traces::TraceAnalyzer::new(&self.store);
        let rows = analyzer
            .traces_for_query_type(has_code, min_length, max_length, since, until)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(serde_json::to_string(&rows).unwrap_or_else(|_| "[]".into()))
    }

    #[pyo3(signature = (since=None, until=None, limit=1000))]
    fn export_traces(
        &self,
        since: Option<f64>,
        until: Option<f64>,
        limit: usize,
    ) -> PyResult<String> {
        let analyzer = openjarvis_traces::TraceAnalyzer::new(&self.store);
        let rows = analyzer
            .export_traces(since, until, limit)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(serde_json::to_string(&rows).unwrap_or_else(|_| "[]".into()))
    }
}
