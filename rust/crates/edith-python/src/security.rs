//! PyO3 bindings for security types.

use pyo3::prelude::*;

#[pyclass(name = "SecretScanner")]
pub struct PySecretScanner {
    inner: openjarvis_security::SecretScanner,
}

#[pymethods]
impl PySecretScanner {
    #[new]
    fn new() -> Self {
        Self {
            inner: openjarvis_security::SecretScanner::new(),
        }
    }

    fn scan(&self, text: &str) -> PyResult<String> {
        let result = self.inner.scan(text);
        Ok(serde_json::to_string(&result).unwrap_or_default())
    }

    fn redact(&self, text: &str) -> String {
        self.inner.redact(text)
    }
}

#[pyclass(name = "PIIScanner")]
pub struct PyPIIScanner {
    inner: openjarvis_security::PIIScanner,
}

#[pymethods]
impl PyPIIScanner {
    #[new]
    fn new() -> Self {
        Self {
            inner: openjarvis_security::PIIScanner::new(),
        }
    }

    fn scan(&self, text: &str) -> PyResult<String> {
        let result = self.inner.scan(text);
        Ok(serde_json::to_string(&result).unwrap_or_default())
    }

    fn redact(&self, text: &str) -> String {
        self.inner.redact(text)
    }
}

#[pyclass(name = "GuardrailsEngine")]
pub struct PyGuardrailsEngine {
    inner: openjarvis_security::GuardrailsEngine<openjarvis_engine::Engine>,
}

#[pymethods]
impl PyGuardrailsEngine {
    #[new]
    #[pyo3(signature = (engine_key="ollama", host="http://localhost:11434", mode="warn", scan_input=true, scan_output=true))]
    fn new(
        engine_key: &str,
        host: &str,
        mode: &str,
        scan_input: bool,
        scan_output: bool,
    ) -> PyResult<Self> {
        let config = openjarvis_core::EdithConfig::default();
        let engine = openjarvis_engine::get_engine_static(&config, Some(engine_key))
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        let redaction_mode = match mode {
            "redact" => openjarvis_security::RedactionMode::Redact,
            "block" => openjarvis_security::RedactionMode::Block,
            _ => openjarvis_security::RedactionMode::Warn,
        };
        Ok(Self {
            inner: openjarvis_security::GuardrailsEngine::new(
                engine,
                redaction_mode,
                scan_input,
                scan_output,
                None,
            ),
        })
    }

    fn engine_id(&self) -> &str {
        use openjarvis_engine::InferenceEngine;
        self.inner.engine_id()
    }
}

#[pyclass(name = "AuditLogger")]
pub struct PyAuditLogger {
    inner: parking_lot::Mutex<openjarvis_security::AuditLogger>,
}

#[pymethods]
impl PyAuditLogger {
    #[new]
    #[pyo3(signature = (path=None))]
    fn new(path: Option<&str>) -> PyResult<Self> {
        let db_path = match path {
            Some(p) => std::path::PathBuf::from(p),
            None => std::path::PathBuf::from(":memory:"),
        };
        let inner = openjarvis_security::AuditLogger::new(&db_path)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(Self {
            inner: parking_lot::Mutex::new(inner),
        })
    }

    fn log(&self, event_json: &str) -> PyResult<()> {
        let event: openjarvis_security::types::SecurityEvent = serde_json::from_str(event_json)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
        self.inner
            .lock()
            .log(&event)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    #[pyo3(signature = (event_type=None, since=None, limit=100))]
    fn query(
        &self,
        event_type: Option<&str>,
        since: Option<f64>,
        limit: usize,
    ) -> PyResult<String> {
        let events = self
            .inner
            .lock()
            .query(event_type, since, limit)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(serde_json::to_string(&events).unwrap_or_else(|_| "[]".into()))
    }

    fn count(&self) -> i64 {
        self.inner.lock().count()
    }

    fn verify_chain(&self) -> PyResult<(bool, Option<i64>)> {
        self.inner
            .lock()
            .verify_chain()
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    fn tail_hash(&self) -> String {
        self.inner.lock().tail_hash()
    }

    fn close(&self) {
        self.inner.lock().close();
    }
}

#[pyclass(name = "CapabilityPolicy")]
pub struct PyCapabilityPolicy {
    inner: openjarvis_security::CapabilityPolicy,
}

#[pymethods]
impl PyCapabilityPolicy {
    #[new]
    #[pyo3(signature = (default_deny=true))]
    fn new(default_deny: bool) -> Self {
        Self {
            inner: openjarvis_security::CapabilityPolicy::new(default_deny),
        }
    }

    fn check(&self, agent_id: &str, capability: &str, resource: &str) -> bool {
        self.inner.check(agent_id, capability, resource)
    }

    fn grant(&mut self, agent_id: &str, capability: &str, pattern: &str) {
        self.inner.grant(agent_id, capability, pattern);
    }

    fn deny(&mut self, agent_id: &str, capability: &str) {
        self.inner.deny(agent_id, capability);
    }

    fn list_agents(&self) -> Vec<String> {
        self.inner.list_agents()
    }
}

#[pyclass(name = "InjectionScanner")]
pub struct PyInjectionScanner {
    inner: openjarvis_security::InjectionScanner,
}

#[pymethods]
impl PyInjectionScanner {
    #[new]
    fn new() -> Self {
        Self {
            inner: openjarvis_security::InjectionScanner::new(),
        }
    }

    fn scan(&self, text: &str) -> PyResult<String> {
        let result = self.inner.scan(text);
        serde_json::to_string(&result)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }
}

#[pyclass(name = "RateLimiter")]
pub struct PyRateLimiter {
    inner: openjarvis_security::RateLimiter,
}

#[pymethods]
impl PyRateLimiter {
    #[new]
    #[pyo3(signature = (requests_per_minute=60, burst_size=10))]
    fn new(requests_per_minute: u32, burst_size: u32) -> Self {
        Self {
            inner: openjarvis_security::RateLimiter::new(
                openjarvis_security::RateLimitConfig {
                    requests_per_minute,
                    burst_size,
                    enabled: true,
                },
            ),
        }
    }

    /// Returns (allowed, wait_seconds).
    fn check(&self, key: &str) -> (bool, f64) {
        self.inner.check(key)
    }

    #[pyo3(signature = (key=None))]
    fn reset(&self, key: Option<&str>) {
        self.inner.reset(key);
    }
}

#[pyclass(name = "TaintSet")]
pub struct PyTaintSet {
    inner: openjarvis_security::TaintSet,
}

#[pymethods]
impl PyTaintSet {
    #[new]
    fn new() -> Self {
        Self {
            inner: openjarvis_security::TaintSet::new(),
        }
    }

    fn add(&mut self, label: &str) {
        let taint_label = match label {
            "pii" => openjarvis_security::TaintLabel::Pii,
            "secret" => openjarvis_security::TaintLabel::Secret,
            "user_private" => openjarvis_security::TaintLabel::UserPrivate,
            "external" => openjarvis_security::TaintLabel::External,
            _ => openjarvis_security::TaintLabel::External,
        };
        // TaintSet is immutable-style; union with a single-label set.
        self.inner = self.inner.union(
            &openjarvis_security::TaintSet::from_labels(&[taint_label]),
        );
    }

    fn has(&self, label: &str) -> bool {
        let taint_label = match label {
            "pii" => openjarvis_security::TaintLabel::Pii,
            "secret" => openjarvis_security::TaintLabel::Secret,
            "user_private" => openjarvis_security::TaintLabel::UserPrivate,
            "external" => openjarvis_security::TaintLabel::External,
            _ => return false,
        };
        self.inner.has(taint_label)
    }

    fn is_empty(&self) -> bool {
        self.inner.is_empty()
    }
}

#[pyfunction]
pub fn looks_like_pii(s: &str) -> bool {
    openjarvis_security::looks_like_pii(s)
}

#[pyfunction]
#[pyo3(signature = (s, max_len=200))]
pub fn should_drop_string(s: &str, max_len: usize) -> bool {
    openjarvis_security::should_drop_string(s, max_len)
}

#[pyfunction]
pub fn hash_id(s: &str) -> String {
    openjarvis_security::hash_id(s)
}

#[pyfunction]
pub fn strip_credentials(text: &str) -> String {
    openjarvis_security::strip_credentials(text)
}

#[pyfunction]
pub fn safety_redact(text: &str, env_secrets: Vec<String>) -> String {
    openjarvis_security::safety_redact(text, &env_secrets)
}

fn parse_taint_label(label: &str) -> Option<openjarvis_security::TaintLabel> {
    match label {
        "pii" => Some(openjarvis_security::TaintLabel::Pii),
        "secret" => Some(openjarvis_security::TaintLabel::Secret),
        "user_private" => Some(openjarvis_security::TaintLabel::UserPrivate),
        "external" => Some(openjarvis_security::TaintLabel::External),
        _ => None,
    }
}

#[pyfunction]
pub fn auto_detect_taint_labels(text: &str) -> Vec<String> {
    let set = openjarvis_security::taint::auto_detect_taint(text);
    let mut out: Vec<String> = set.labels().iter().map(|l| l.to_string()).collect();
    out.sort();
    out
}

#[pyfunction]
pub fn check_taint_labels(tool_name: &str, labels: Vec<String>) -> Option<String> {
    let parsed: Vec<openjarvis_security::TaintLabel> = labels
        .iter()
        .filter_map(|s| parse_taint_label(s))
        .collect();
    let set = openjarvis_security::TaintSet::from_labels(&parsed);
    openjarvis_security::check_taint(tool_name, &set)
}
