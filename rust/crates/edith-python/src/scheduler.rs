//! PyO3 bindings for task scheduler.

use pyo3::prelude::*;

#[pyclass(name = "SchedulerStore", unsendable)]
pub struct PySchedulerStore {
    inner: openjarvis_scheduler::SchedulerStore,
}

#[pymethods]
impl PySchedulerStore {
    #[new]
    #[pyo3(signature = (db_path=":memory:"))]
    fn new(db_path: &str) -> Self {
        Self {
            inner: openjarvis_scheduler::SchedulerStore::new(db_path),
        }
    }

    fn create_task(&self, name: &str, schedule_type: &str, schedule_value: &str) -> PyResult<String> {
        let st = openjarvis_scheduler::ScheduleType::parse(schedule_type).ok_or_else(|| {
            PyErr::new::<pyo3::exceptions::PyValueError, _>(format!(
                "invalid schedule_type '{schedule_type}', expected cron/interval/once"
            ))
        })?;
        let task = self.inner.create_task(name, st, schedule_value);
        Ok(serde_json::to_string(&task).unwrap_or_default())
    }

    fn get_task(&self, id: &str) -> Option<String> {
        self.inner
            .get_task(id)
            .map(|t| serde_json::to_string(&t).unwrap_or_default())
    }

    fn list_tasks(&self) -> String {
        serde_json::to_string(&self.inner.list_tasks()).unwrap_or_default()
    }

    fn update_status(&self, id: &str, status: &str) -> PyResult<bool> {
        let s = openjarvis_scheduler::TaskStatus::parse(status).ok_or_else(|| {
            PyErr::new::<pyo3::exceptions::PyValueError, _>(format!(
                "invalid status '{status}', expected active/paused/cancelled/completed"
            ))
        })?;
        Ok(self.inner.update_status(id, s))
    }

    fn record_run(&self, id: &str, timestamp: f64) -> bool {
        self.inner.record_run(id, timestamp)
    }

    fn delete_task(&self, id: &str) -> bool {
        self.inner.delete_task(id)
    }
}

#[pyfunction]
pub fn parse_cron_next(expr: &str, after: f64) -> Option<f64> {
    openjarvis_scheduler::parse_cron_next(expr, after)
}

#[pyclass(name = "TaskStore")]
pub struct PyTaskStore {
    inner: openjarvis_scheduler::TaskStore,
}

#[pymethods]
impl PyTaskStore {
    #[new]
    #[pyo3(signature = (db_path=":memory:"))]
    fn new(db_path: &str) -> PyResult<Self> {
        let inner = openjarvis_scheduler::TaskStore::open(db_path)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))?;
        Ok(Self { inner })
    }

    fn save_task(&self, task_json: &str) -> PyResult<()> {
        let task: openjarvis_scheduler::TaskRecord = serde_json::from_str(task_json)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
        self.inner
            .save_task(&task)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))
    }

    fn get_task(&self, task_id: &str) -> PyResult<Option<String>> {
        let task = self
            .inner
            .get_task(task_id)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))?;
        Ok(task.map(|t| serde_json::to_string(&t).unwrap_or_default()))
    }

    #[pyo3(signature = (status=None))]
    fn list_tasks(&self, status: Option<&str>) -> PyResult<String> {
        let tasks = self
            .inner
            .list_tasks(status)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))?;
        serde_json::to_string(&tasks)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    fn get_due_tasks(&self, now_iso: &str) -> PyResult<String> {
        let tasks = self
            .inner
            .get_due_tasks(now_iso)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))?;
        serde_json::to_string(&tasks)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }

    fn delete_task(&self, task_id: &str) -> PyResult<()> {
        self.inner
            .delete_task(task_id)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))
    }

    #[pyo3(signature = (task_id, started_at, finished_at, success, result="", error=""))]
    fn log_run(
        &self,
        task_id: &str,
        started_at: &str,
        finished_at: Option<&str>,
        success: bool,
        result: &str,
        error: &str,
    ) -> PyResult<()> {
        self.inner
            .log_run(task_id, started_at, finished_at, success, result, error)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))
    }

    #[pyo3(signature = (task_id, limit=10))]
    fn get_run_logs(&self, task_id: &str, limit: usize) -> PyResult<String> {
        let logs = self
            .inner
            .get_run_logs(task_id, limit)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e))?;
        serde_json::to_string(&logs)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))
    }
}
