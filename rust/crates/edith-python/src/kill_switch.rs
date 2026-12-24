//! PyO3 bindings for the lock-free Rust kill switch and voice-control matchers.

use pyo3::prelude::*;
use std::path::Path;
use std::sync::Arc;

#[pyclass(name = "KillSwitchCore")]
pub struct PyKillSwitchCore {
    /// When `None`, delegates to the process-wide `'static` singleton so Python and Rust share state.
    local: Option<Arc<openjarvis_core::KillSwitchCore>>,
}

impl PyKillSwitchCore {
    fn core(&self) -> &openjarvis_core::KillSwitchCore {
        match &self.local {
            Some(arc) => arc.as_ref(),
            None => openjarvis_core::global_kill_switch(),
        }
    }
}

#[pymethods]
impl PyKillSwitchCore {
    #[new]
    #[pyo3(signature = (global=true))]
    fn new(global: bool) -> Self {
        if global {
            Self { local: None }
        } else {
            Self {
                local: Some(Arc::new(openjarvis_core::KillSwitchCore::new())),
            }
        }
    }

    fn epoch(&self) -> u64 {
        self.core().epoch()
    }

    fn begin(&self, conv: &str) -> (u64, f64) {
        self.core().begin(conv)
    }

    #[pyo3(signature = (source="hud"))]
    fn fire(&self, source: &str) -> (u64, f64) {
        self.core().fire(source)
    }

    #[pyo3(signature = (source="hud"))]
    fn interrupt(&self, source: &str) -> (u64, f64) {
        self.core().interrupt(source)
    }

    fn set_said(&self, said: &str) {
        self.core().set_said(said);
    }

    fn is_aborted(&self, started_seq: u64) -> bool {
        self.core().is_aborted(started_seq)
    }

    fn fired_since(&self, t_secs: f64) -> bool {
        self.core().fired_since(t_secs)
    }

    fn killed_for(&self, conv: &str) -> Option<String> {
        self.core().killed_for(conv)
    }

    fn reason(&self) -> String {
        self.core().reason()
    }

    fn kill_at(&self) -> f64 {
        self.core().kill_at()
    }

    fn interrupt_at(&self) -> f64 {
        self.core().interrupt_at()
    }

    fn snapshot(&self) -> (u64, &'static str, f64, f64, String, String, String) {
        let s = self.core().snapshot();
        (
            s.seq,
            s.kind_name(),
            s.kill_at,
            s.interrupt_at,
            s.reason,
            s.source,
            s.said,
        )
    }

    /// Release the Python GIL and wait on the Rust condvar until a kill/interrupt fires or timeout expires.
    #[pyo3(signature = (seen_seq, timeout_ms=25000))]
    fn wait_for_change(
        &self,
        py: Python<'_>,
        seen_seq: u64,
        timeout_ms: u64,
    ) -> (bool, u64, &'static str, f64, f64, String, String, String) {
        let local = self.local.clone();
        let (changed, s) = py.detach(move || match local {
            Some(arc) => arc.wait_for_change(seen_seq, timeout_ms),
            None => openjarvis_core::global_kill_switch().wait_for_change(seen_seq, timeout_ms),
        });
        (
            changed,
            s.seq,
            s.kind_name(),
            s.kill_at,
            s.interrupt_at,
            s.reason,
            s.source,
            s.said,
        )
    }

    #[pyo3(signature = (kill_at=None, interrupt_at=None))]
    fn set_timestamps(&self, kill_at: Option<f64>, interrupt_at: Option<f64>) {
        self.core().set_timestamps(kill_at, interrupt_at);
    }

    fn reset(&self) {
        self.core().reset();
    }

    fn prime_signal_file(&self, path: &str) {
        self.core().prime_signal_file(Path::new(path));
    }

    fn touch_signal_file(&self, path: &str) -> PyResult<f64> {
        self.core()
            .touch_signal_file(Path::new(path))
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyOSError, _>(e.to_string()))
    }

    #[pyo3(signature = (path, max_age_secs=30.0))]
    fn check_signal_file(&self, path: &str, max_age_secs: f64) -> bool {
        self.core()
            .check_signal_file(Path::new(path), max_age_secs)
    }

    fn set_seen_signal_mtime(&self, mtime_secs: f64) {
        self.core().set_seen_signal_mtime(mtime_secs);
    }

    fn seen_signal_mtime(&self) -> f64 {
        self.core().seen_signal_mtime()
    }
}

#[pyfunction]
pub fn is_kill_phrase(said: &str) -> bool {
    openjarvis_core::is_kill(said)
}

#[pyfunction]
pub fn is_stop_phrase(said: &str) -> bool {
    openjarvis_core::is_stop(said)
}

#[pyfunction]
pub fn is_sleep_phrase(said: &str) -> bool {
    openjarvis_core::is_sleep(said)
}

#[pyfunction]
pub fn classify_voice_control(said: &str) -> &'static str {
    openjarvis_core::classify_voice_control(said)
}
