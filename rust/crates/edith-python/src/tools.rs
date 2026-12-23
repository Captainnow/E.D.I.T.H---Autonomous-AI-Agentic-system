//! PyO3 bindings for tool types.

use openjarvis_tools::traits::BaseTool;
use pyo3::prelude::*;
use std::sync::Arc;

#[pyclass(name = "ToolExecutor")]
pub struct PyToolExecutor {
    pub inner: Arc<openjarvis_tools::ToolExecutor>,
}

#[pymethods]
impl PyToolExecutor {
    #[new]
    fn new() -> Self {
        Self {
            inner: Arc::new(openjarvis_tools::ToolExecutor::new(None, None)),
        }
    }

    fn list_tools(&self) -> Vec<String> {
        self.inner.list_tools()
    }

    fn execute(&self, tool_name: &str, params_json: &str) -> PyResult<String> {
        let params: serde_json::Value = serde_json::from_str(params_json)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
        let result = self
            .inner
            .execute(tool_name, &params, None, None)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(serde_json::to_string(&result).unwrap_or_default())
    }
}

#[pyclass(name = "CalculatorTool")]
pub struct PyCalculatorTool;

#[pymethods]
impl PyCalculatorTool {
    #[new]
    fn new() -> Self {
        Self
    }

    fn execute(&self, expression: &str) -> PyResult<String> {
        let tool = openjarvis_tools::builtin::calculator::CalculatorTool;
        let params = serde_json::json!({"expression": expression});
        let result = tool
            .execute(&params)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(result.content)
    }
}

#[pyclass(name = "ThinkTool")]
pub struct PyThinkTool;

#[pymethods]
impl PyThinkTool {
    #[new]
    fn new() -> Self {
        Self
    }

    fn execute(&self, thought: &str) -> PyResult<String> {
        let tool = openjarvis_tools::builtin::think::ThinkTool;
        let params = serde_json::json!({"thought": thought});
        let result = tool
            .execute(&params)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(result.content)
    }
}

#[pyclass(name = "FileReadTool")]
pub struct PyFileReadTool;

#[pymethods]
impl PyFileReadTool {
    #[new]
    fn new() -> Self {
        Self
    }

    fn execute(&self, path: &str) -> PyResult<String> {
        let tool = openjarvis_tools::builtin::file_tools::FileReadTool;
        let params = serde_json::json!({"path": path});
        let result = tool
            .execute(&params)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(result.content)
    }
}

#[pyclass(name = "FileWriteTool")]
pub struct PyFileWriteTool;

#[pymethods]
impl PyFileWriteTool {
    #[new]
    fn new() -> Self {
        Self
    }

    fn execute(&self, path: &str, content: &str) -> PyResult<String> {
        let tool = openjarvis_tools::builtin::file_tools::FileWriteTool;
        let params = serde_json::json!({"path": path, "content": content});
        let result = tool
            .execute(&params)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(result.content)
    }
}

#[pyclass(name = "ShellExecTool")]
pub struct PyShellExecTool;

#[pymethods]
impl PyShellExecTool {
    #[new]
    fn new() -> Self {
        Self
    }

    #[pyo3(signature = (command, cwd=None))]
    fn execute(&self, command: &str, cwd: Option<&str>) -> PyResult<String> {
        let tool = openjarvis_tools::builtin::shell::ShellExecTool;
        let mut params = serde_json::json!({"command": command});
        if let Some(cwd) = cwd {
            params["cwd"] = serde_json::Value::String(cwd.to_string());
        }
        let result = tool
            .execute(&params)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(result.content)
    }
}

#[pyclass(name = "HttpRequestTool")]
pub struct PyHttpRequestTool;

#[pymethods]
impl PyHttpRequestTool {
    #[new]
    fn new() -> Self {
        Self
    }

    #[pyo3(signature = (url, method="GET", body=None))]
    fn execute(&self, url: &str, method: &str, body: Option<&str>) -> PyResult<String> {
        let tool = openjarvis_tools::builtin::http_tools::HttpRequestTool;
        let mut params = serde_json::json!({"url": url, "method": method});
        if let Some(body) = body {
            params["body"] = serde_json::Value::String(body.to_string());
        }
        let result = tool
            .execute(&params)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(result.content)
    }
}

#[pyclass(name = "GitStatusTool")]
pub struct PyGitStatusTool;

#[pymethods]
impl PyGitStatusTool {
    #[new]
    fn new() -> Self {
        Self
    }

    #[pyo3(signature = (cwd=None))]
    fn execute(&self, cwd: Option<&str>) -> PyResult<String> {
        let tool = openjarvis_tools::builtin::git_tools::GitStatusTool;
        let mut params = serde_json::json!({});
        if let Some(cwd) = cwd {
            params["cwd"] = serde_json::Value::String(cwd.to_string());
        }
        let result = tool
            .execute(&params)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(result.content)
    }
}

#[pyclass(name = "GitDiffTool")]
pub struct PyGitDiffTool;

#[pymethods]
impl PyGitDiffTool {
    #[new]
    fn new() -> Self {
        Self
    }

    #[pyo3(signature = (cwd=None))]
    fn execute(&self, cwd: Option<&str>) -> PyResult<String> {
        let tool = openjarvis_tools::builtin::git_tools::GitDiffTool;
        let mut params = serde_json::json!({});
        if let Some(cwd) = cwd {
            params["cwd"] = serde_json::Value::String(cwd.to_string());
        }
        let result = tool
            .execute(&params)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(result.content)
    }
}

#[pyclass(name = "GitLogTool")]
pub struct PyGitLogTool;

#[pymethods]
impl PyGitLogTool {
    #[new]
    fn new() -> Self {
        Self
    }

    #[pyo3(signature = (cwd=None, count=None))]
    fn execute(&self, cwd: Option<&str>, count: Option<u32>) -> PyResult<String> {
        let tool = openjarvis_tools::builtin::git_tools::GitLogTool;
        let mut params = serde_json::json!({});
        if let Some(cwd) = cwd {
            params["cwd"] = serde_json::Value::String(cwd.to_string());
        }
        if let Some(count) = count {
            params["count"] = serde_json::Value::Number(count.into());
        }
        let result = tool
            .execute(&params)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(result.content)
    }
}

#[pyfunction]
pub fn parse_patch(patch_text: &str) -> PyResult<String> {
    let parsed = openjarvis_tools::builtin::parse_patch(patch_text)
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e))?;
    serde_json::to_string(&parsed)
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
}

#[pyfunction]
#[pyo3(signature = (original, hunks_json, eol=None))]
pub fn apply_patch_hunks(original: &str, hunks_json: &str, eol: Option<&str>) -> PyResult<String> {
    let hunks: Vec<openjarvis_tools::builtin::PatchHunk> = serde_json::from_str(hunks_json)
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
    openjarvis_tools::builtin::apply_hunks(original, &hunks, eol)
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e))
}

#[pyclass(name = "ApprovalStore")]
pub struct PyApprovalStore {
    inner: openjarvis_tools::ApprovalStore,
}

#[pymethods]
impl PyApprovalStore {
    #[new]
    fn new(path: &str) -> PyResult<Self> {
        let inner = openjarvis_tools::ApprovalStore::open(std::path::Path::new(path))
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)?;
        Ok(Self { inner })
    }

    fn save_action(&self, action_json: &str) -> PyResult<()> {
        let action: openjarvis_tools::PendingAction = serde_json::from_str(action_json)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
        self.inner
            .save_action(&action)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    fn get_action(&self, action_id: &str) -> PyResult<Option<String>> {
        let act = self
            .inner
            .get_action(action_id)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)?;
        Ok(act.map(|a| serde_json::to_string(&a).unwrap_or_else(|_| "{}".into())))
    }

    fn list_pending(&self, now_iso: &str) -> PyResult<String> {
        let rows = self
            .inner
            .list_pending(now_iso)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)?;
        Ok(serde_json::to_string(&rows).unwrap_or_else(|_| "[]".into()))
    }

    fn list_approved(&self) -> PyResult<String> {
        let rows = self
            .inner
            .list_approved()
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)?;
        Ok(serde_json::to_string(&rows).unwrap_or_else(|_| "[]".into()))
    }

    #[pyo3(signature = (action_id, status, decision_at, notification_sent=None))]
    fn update_status(
        &self,
        action_id: &str,
        status: &str,
        decision_at: &str,
        notification_sent: Option<bool>,
    ) -> PyResult<()> {
        self.inner
            .update_status(action_id, status, decision_at, notification_sent)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    fn expire_stale(&self, now_iso: &str) -> PyResult<usize> {
        self.inner
            .expire_stale(now_iso)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    fn get_permission(&self, permission_key: &str) -> PyResult<Option<String>> {
        let rule = self
            .inner
            .get_permission(permission_key)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)?;
        Ok(rule.map(|r| serde_json::to_string(&r).unwrap_or_else(|_| "{}".into())))
    }

    #[pyo3(signature = (permission_key, decision, approved, now_iso, notes=""))]
    fn set_permission(
        &self,
        permission_key: &str,
        decision: &str,
        approved: bool,
        now_iso: &str,
        notes: &str,
    ) -> PyResult<()> {
        self.inner
            .set_permission(permission_key, decision, approved, now_iso, notes)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    fn clear_permission(&self, permission_key: &str) -> PyResult<()> {
        self.inner
            .clear_permission(permission_key)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    fn list_permissions(&self) -> PyResult<String> {
        let rows = self
            .inner
            .list_permissions()
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)?;
        Ok(serde_json::to_string(&rows).unwrap_or_else(|_| "[]".into()))
    }

    fn get_seen_ids(&self) -> PyResult<Vec<String>> {
        self.inner
            .get_seen_ids()
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    fn close(&self) {
        self.inner.close();
    }
}

#[pyclass(name = "DigestStore")]
pub struct PyDigestStore {
    inner: openjarvis_tools::DigestStore,
}

#[pymethods]
impl PyDigestStore {
    #[new]
    fn new(db_path: &str) -> PyResult<Self> {
        let inner = openjarvis_tools::DigestStore::open(std::path::Path::new(db_path))
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)?;
        Ok(Self { inner })
    }

    fn save(&self, row_json: &str) -> PyResult<()> {
        let row: openjarvis_tools::DigestArtifactRow = serde_json::from_str(row_json)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
        self.inner
            .save(&row)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    fn get_latest(&self) -> PyResult<Option<String>> {
        let row = self
            .inner
            .get_latest()
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)?;
        Ok(row.map(|r| serde_json::to_string(&r).unwrap_or_else(|_| "{}".into())))
    }

    fn get_by_date_prefix(&self, date_prefix: &str) -> PyResult<Option<String>> {
        let row = self
            .inner
            .get_by_date_prefix(date_prefix)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)?;
        Ok(row.map(|r| serde_json::to_string(&r).unwrap_or_else(|_| "{}".into())))
    }

    #[pyo3(signature = (limit=10))]
    fn history(&self, limit: usize) -> PyResult<String> {
        let rows = self
            .inner
            .history(limit)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)?;
        Ok(serde_json::to_string(&rows).unwrap_or_else(|_| "[]".into()))
    }

    fn close(&self) {
        self.inner.close();
    }
}

#[pyclass(name = "AttachmentStore")]
pub struct PyAttachmentStore {
    inner: openjarvis_tools::AttachmentStore,
}

#[pymethods]
impl PyAttachmentStore {
    #[new]
    fn new(base_dir: &str) -> PyResult<Self> {
        let inner = openjarvis_tools::AttachmentStore::open(std::path::Path::new(base_dir))
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)?;
        Ok(Self { inner })
    }

    #[pyo3(signature = (content, filename, mime_type="", source_doc_id=""))]
    fn store(
        &self,
        content: &[u8],
        filename: &str,
        mime_type: &str,
        source_doc_id: &str,
    ) -> PyResult<String> {
        self.inner
            .store(content, filename, mime_type, source_doc_id)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    fn get_metadata(&self, sha: &str) -> PyResult<Option<String>> {
        let meta = self
            .inner
            .get_metadata(sha)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)?;
        Ok(meta.map(|m| serde_json::to_string(&m).unwrap_or_else(|_| "{}".into())))
    }

    fn get_content(&self, py: Python<'_>, sha: &str) -> PyResult<Option<Py<pyo3::types::PyBytes>>> {
        let bytes = self
            .inner
            .get_content(sha)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)?;
        Ok(bytes.map(|b| pyo3::types::PyBytes::new(py, &b).into()))
    }

    fn close(&self) {
        self.inner.close();
    }
}

#[pyclass(name = "EmbeddingIndexStore")]
pub struct PyEmbeddingIndexStore {
    inner: openjarvis_tools::EmbeddingIndexStore,
}

#[pymethods]
impl PyEmbeddingIndexStore {
    #[new]
    fn new(db_path: &str) -> PyResult<Self> {
        let inner = openjarvis_tools::EmbeddingIndexStore::open(std::path::Path::new(db_path))
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)?;
        Ok(Self { inner })
    }

    fn put(&self, chunk_id: &str, filename: &str) -> PyResult<()> {
        self.inner
            .put(chunk_id, filename)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    fn get_filename(&self, chunk_id: &str) -> PyResult<Option<String>> {
        self.inner
            .get_filename(chunk_id)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    fn has(&self, chunk_id: &str) -> PyResult<bool> {
        self.inner
            .has(chunk_id)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    fn count(&self) -> PyResult<i64> {
        self.inner
            .count()
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    fn delete(&self, chunk_id: &str) -> PyResult<bool> {
        self.inner
            .delete(chunk_id)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    fn close(&self) {
        self.inner.close();
    }
}

#[pyclass(name = "SyncStateStore")]
pub struct PySyncStateStore {
    inner: openjarvis_tools::SyncStateStore,
}

#[pymethods]
impl PySyncStateStore {
    #[new]
    fn new(db_path: &str) -> PyResult<Self> {
        let inner = openjarvis_tools::SyncStateStore::open(std::path::Path::new(db_path))
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)?;
        Ok(Self { inner })
    }

    fn get_checkpoint(&self, connector_id: &str) -> PyResult<Option<String>> {
        let cp = self
            .inner
            .get_checkpoint(connector_id)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)?;
        Ok(cp.map(|c| serde_json::to_string(&c).unwrap_or_else(|_| "{}".into())))
    }

    #[pyo3(signature = (connector_id, items_synced, cursor=None, error=None, last_sync=None))]
    fn save_checkpoint(
        &self,
        connector_id: &str,
        items_synced: i64,
        cursor: Option<&str>,
        error: Option<&str>,
        last_sync: Option<&str>,
    ) -> PyResult<()> {
        self.inner
            .save_checkpoint(connector_id, items_synced, cursor, error, last_sync)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    #[pyo3(signature = (connector_id, checkpoint_json=None))]
    fn restore_checkpoint(
        &self,
        connector_id: &str,
        checkpoint_json: Option<&str>,
    ) -> PyResult<()> {
        let cp: Option<openjarvis_tools::SyncCheckpoint> = match checkpoint_json {
            Some(raw) => Some(
                serde_json::from_str(raw)
                    .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?,
            ),
            None => None,
        };
        self.inner
            .restore_checkpoint(connector_id, cp.as_ref())
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    fn reset_checkpoint(&self, connector_id: &str) -> PyResult<()> {
        self.inner
            .reset_checkpoint(connector_id)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    fn close(&self) {
        self.inner.close();
    }
}
