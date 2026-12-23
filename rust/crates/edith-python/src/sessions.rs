//! PyO3 bindings for session management.

use pyo3::prelude::*;

#[pyclass(name = "SessionStore", unsendable)]
pub struct PySessionStore {
    inner: openjarvis_sessions::SessionStore,
}

#[pymethods]
impl PySessionStore {
    #[new]
    #[pyo3(signature = (db_path=":memory:", max_age_hours=24.0, consolidation_threshold=100))]
    fn new(db_path: &str, max_age_hours: f64, consolidation_threshold: usize) -> Self {
        Self {
            inner: openjarvis_sessions::SessionStore::new(
                db_path,
                max_age_hours,
                consolidation_threshold,
            ),
        }
    }

    fn get_or_create(
        &self,
        user_id: &str,
        channel: &str,
        channel_user_id: &str,
        display_name: &str,
    ) -> String {
        let session = self
            .inner
            .get_or_create(user_id, channel, channel_user_id, display_name);
        serde_json::to_string(&session).unwrap_or_default()
    }

    fn save_message(
        &self,
        session_id: &str,
        role: &str,
        content: &str,
        channel: &str,
    ) -> PyResult<()> {
        self.inner
            .save_message(session_id, role, content, channel)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    #[pyo3(signature = (session_id, role, content, channel="", metadata_json="{}", auto_consolidate=false))]
    fn save_message_ext(
        &self,
        session_id: &str,
        role: &str,
        content: &str,
        channel: &str,
        metadata_json: &str,
        auto_consolidate: bool,
    ) -> PyResult<()> {
        self.inner
            .save_message_ext(
                session_id,
                role,
                content,
                channel,
                metadata_json,
                auto_consolidate,
            )
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))
    }

    fn consolidate(&self, session_id: &str) {
        self.inner.consolidate(session_id);
    }

    fn link_channel(&self, session_id: &str, channel: &str, channel_user_id: &str) {
        self.inner.link_channel(session_id, channel, channel_user_id);
    }

    fn list_sessions(&self, active_only: bool, limit: usize) -> String {
        let sessions = self.inner.list_sessions(active_only, limit);
        serde_json::to_string(&sessions).unwrap_or_default()
    }

    #[pyo3(signature = (max_age_hours=None))]
    fn decay(&self, max_age_hours: Option<f64>) -> usize {
        self.inner.decay(max_age_hours)
    }
}

#[pyclass(name = "ChannelSessionStore")]
pub struct PyChannelSessionStore {
    inner: openjarvis_sessions::ChannelSessionStore,
}

#[pymethods]
impl PyChannelSessionStore {
    #[new]
    fn new(db_path: &str) -> PyResult<Self> {
        let inner = openjarvis_sessions::ChannelSessionStore::open(std::path::Path::new(db_path))
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)?;
        Ok(Self { inner })
    }

    fn get_or_create(&self, sender_id: &str, channel_type: &str) -> PyResult<String> {
        let s = self
            .inner
            .get_or_create(sender_id, channel_type)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)?;
        Ok(serde_json::to_string(&s).unwrap_or_else(|_| "{}".into()))
    }

    fn append_message(
        &self,
        sender_id: &str,
        channel_type: &str,
        role: &str,
        content: &str,
    ) -> PyResult<()> {
        self.inner
            .append_message(sender_id, channel_type, role, content)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    fn set_notification_preference(
        &self,
        sender_id: &str,
        channel_type: &str,
        preferred: &str,
    ) -> PyResult<()> {
        self.inner
            .set_notification_preference(sender_id, channel_type, preferred)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    #[pyo3(signature = (sender_id, channel_type, response=None))]
    fn set_pending_response(
        &self,
        sender_id: &str,
        channel_type: &str,
        response: Option<&str>,
    ) -> PyResult<()> {
        self.inner
            .set_pending_response(sender_id, channel_type, response)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    #[pyo3(signature = (max_age_hours=24))]
    fn expire_sessions(&self, max_age_hours: i64) -> PyResult<usize> {
        self.inner
            .expire_sessions(max_age_hours)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    fn get_last_active_channel(&self, sender_id: &str) -> PyResult<Option<String>> {
        self.inner
            .get_last_active_channel(sender_id)
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)
    }

    fn get_notification_targets(&self) -> PyResult<String> {
        let rows = self
            .inner
            .get_notification_targets()
            .map_err(PyErr::new::<pyo3::exceptions::PyRuntimeError, _>)?;
        Ok(serde_json::to_string(&rows).unwrap_or_else(|_| "[]".into()))
    }

    fn close(&self) {
        self.inner.close();
    }
}
