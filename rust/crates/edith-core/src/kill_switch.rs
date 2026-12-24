//! Lock-free atomic kill switch, interrupt coordinator, and voice-control matcher.
//!
//! Designed for sub-millisecond reaction across HTTP streams, racing LLM threads,
//! signal files, and desktop/HUD clients without Python GIL contention or coarse
//! wall-clock timer collisions (Windows `time.time()` ~15.6 ms granularity).

use once_cell::sync::Lazy;
use parking_lot::RwLock;
use regex::Regex;
use std::collections::HashMap;
use std::fs;
use std::path::Path;
use std::sync::atomic::{AtomicU64, AtomicU8, Ordering};
use std::sync::{Condvar, Mutex};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

pub const KILL_WHY: &str = "You pressed the kill switch, so I stopped.";
pub const INT_WHY: &str = "You interrupted, so I stopped.";

pub const KIND_NONE: u8 = 0;
pub const KIND_KILL: u8 = 1;
pub const KIND_INTERRUPT: u8 = 2;

static KILL_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?i)^\W*((?:hey|hi|ok|okay)\W+)?(?:edith\W+)?(?:kill switch|emergency stop|stop (?:everything|all|it all|all tasks?|all of it|whatever you'?re doing)|cancel (?:everything|all(?: tasks)?|all of it)|abort(?: everything| all)?)(?:\W+(?:now|please|right now))*\W*$",
    )
    .expect("valid KILL_RE")
});

static STOP_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?i)^\W*(?:(?:hey\s+)?edith[\s,.!]+)?(?:stop|wait|hold on|enough|quiet|shut up|pause|cancel(?: that)?|never ?mind|ruko|bas|chup)(?:[\s,.!]+(?:it|that|please|now|edith))*\W*$",
    )
    .expect("valid STOP_RE")
});

static SLEEP_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?i)^\W*(?:(?:ok(?:ay)?|alright|thanks|thank you|cool)[\s,.!]+)*(?:(?:hey\s+)?edith[\s,.!]+)?(?:go to sleep|sleep(?: now)?|go to standby|standby|that'?s all(?: for now)?|that will be all|that'?s it for now|you can (?:rest|sleep|go)(?: now)?|stop listening|bye(?: bye)?|good ?bye|good ?night|dismissed|see you(?: later)?|talk (?:to you )?later|i'?m done(?: for now)?)(?:[\s,.!]+(?:edith|sir|now|please|for now|thanks|thank you|bye))*\W*$",
    )
    .expect("valid SLEEP_RE")
});

/// Snapshot of the current kill/interrupt state.
#[derive(Debug, Clone)]
pub struct KillSnapshot {
    pub seq: u64,
    pub kind: u8,
    pub kill_at: f64,
    pub interrupt_at: f64,
    pub reason: String,
    pub source: String,
    pub said: String,
}

impl KillSnapshot {
    pub fn kind_name(&self) -> &'static str {
        match self.kind {
            KIND_KILL => "kill",
            KIND_INTERRUPT => "interrupt",
            _ => "none",
        }
    }
}

#[inline]
fn now_ns() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos().min(u64::MAX as u128) as u64)
        .unwrap_or(0)
}

#[inline]
fn ns_to_secs(ns: u64) -> f64 {
    if ns == 0 {
        0.0
    } else {
        ns as f64 / 1_000_000_000.0
    }
}

#[inline]
fn secs_to_ns(s: f64) -> u64 {
    if s <= 0.0 || !s.is_finite() {
        0
    } else {
        (s * 1_000_000_000.0) as u64
    }
}

/// Atomically advance a timestamp counter to at least `candidate` and strictly greater than prev.
#[inline]
fn store_monotonic_ns(slot: &AtomicU64, candidate: u64) -> u64 {
    let mut prev = slot.load(Ordering::Acquire);
    loop {
        let next = if candidate > prev {
            candidate
        } else {
            prev.saturating_add(1)
        };
        match slot.compare_exchange_weak(prev, next, Ordering::SeqCst, Ordering::Acquire) {
            Ok(_) => return next,
            Err(actual) => prev = actual,
        }
    }
}

/// Fast compiled regex check for full kill-switch phrases.
pub fn is_kill(said: &str) -> bool {
    !said.is_empty() && KILL_RE.is_match(said)
}

/// Fast compiled regex check for soft stop/interrupt phrases.
pub fn is_stop(said: &str) -> bool {
    !said.is_empty() && STOP_RE.is_match(said)
}

/// Fast compiled regex check for sleep/standby phrases.
pub fn is_sleep(said: &str) -> bool {
    !said.is_empty() && SLEEP_RE.is_match(said)
}

/// Single-pass classifier returning `"kill"`, `"stop"`, `"sleep"`, or `"none"`.
pub fn classify_voice_control(said: &str) -> &'static str {
    if said.is_empty() {
        return "none";
    }
    if KILL_RE.is_match(said) {
        "kill"
    } else if SLEEP_RE.is_match(said) {
        "sleep"
    } else if STOP_RE.is_match(said) {
        "stop"
    } else {
        "none"
    }
}

/// Lock-free atomic kill-switch and interrupt state machine with condvar wakeup.
pub struct KillSwitchCore {
    seq: AtomicU64,
    kind: AtomicU8,
    kill_at_ns: AtomicU64,
    interrupt_at_ns: AtomicU64,
    seen_signal_mtime_ns: AtomicU64,
    /// Maps conversation id -> (epoch_seq, began_ns) when its latest reply started.
    conv_began: RwLock<HashMap<String, (u64, u64)>>,
    last_reason: RwLock<String>,
    last_source: RwLock<String>,
    last_said: RwLock<String>,
    /// Condvar pair woken instantaneously on every kill or interrupt.
    notify_mu: Mutex<u64>,
    notify_cv: Condvar,
}

impl Default for KillSwitchCore {
    fn default() -> Self {
        Self::new()
    }
}

impl KillSwitchCore {
    pub fn new() -> Self {
        Self {
            seq: AtomicU64::new(0),
            kind: AtomicU8::new(KIND_NONE),
            kill_at_ns: AtomicU64::new(0),
            interrupt_at_ns: AtomicU64::new(0),
            seen_signal_mtime_ns: AtomicU64::new(0),
            conv_began: RwLock::new(HashMap::new()),
            last_reason: RwLock::new(KILL_WHY.to_string()),
            last_source: RwLock::new(String::new()),
            last_said: RwLock::new(String::new()),
            notify_mu: Mutex::new(0),
            notify_cv: Condvar::new(),
        }
    }

    /// Current atomic epoch sequence number (increments on every kill or interrupt).
    #[inline]
    pub fn epoch(&self) -> u64 {
        self.seq.load(Ordering::Acquire)
    }

    /// Record the start of a reply for `conv`. Returns `(epoch_seq, started_at_secs)`.
    pub fn begin(&self, conv: &str) -> (u64, f64) {
        let seq = self.seq.load(Ordering::SeqCst);
        let ts = now_ns();
        self.conv_began.write().insert(conv.to_string(), (seq, ts));
        (seq, ns_to_secs(ts))
    }

    /// Trigger a full kill switch atomically and wake every waiting thread immediately.
    /// Returns `(new_epoch_seq, kill_at_secs)`.
    pub fn fire(&self, source: &str) -> (u64, f64) {
        let ts = store_monotonic_ns(&self.kill_at_ns, now_ns());
        self.kind.store(KIND_KILL, Ordering::SeqCst);
        *self.last_reason.write() = KILL_WHY.to_string();
        *self.last_source.write() = source.to_string();
        let new_seq = self.seq.fetch_add(1, Ordering::SeqCst) + 1;
        {
            let mut guard = self.notify_mu.lock().unwrap_or_else(|e| e.into_inner());
            *guard = new_seq;
        }
        self.notify_cv.notify_all();
        (new_seq, ns_to_secs(ts))
    }

    /// Trigger a soft interrupt atomically and wake every waiting thread immediately.
    /// Returns `(new_epoch_seq, interrupt_at_secs)`.
    pub fn interrupt(&self, source: &str) -> (u64, f64) {
        let ts = store_monotonic_ns(&self.interrupt_at_ns, now_ns());
        self.kind.store(KIND_INTERRUPT, Ordering::SeqCst);
        *self.last_reason.write() = INT_WHY.to_string();
        *self.last_source.write() = source.to_string();
        let new_seq = self.seq.fetch_add(1, Ordering::SeqCst) + 1;
        {
            let mut guard = self.notify_mu.lock().unwrap_or_else(|e| e.into_inner());
            *guard = new_seq;
        }
        self.notify_cv.notify_all();
        (new_seq, ns_to_secs(ts))
    }

    /// Record the spoken summary of the latest kill/interrupt.
    pub fn set_said(&self, said: &str) {
        *self.last_said.write() = said.to_string();
    }

    /// Check if `epoch_seq` has been superseded by a kill or interrupt (single atomic load).
    #[inline]
    pub fn is_aborted(&self, started_seq: u64) -> bool {
        self.seq.load(Ordering::Acquire) > started_seq
    }

    /// Check whether a kill or interrupt has fired at or after wall-clock `t_secs`.
    #[inline]
    pub fn fired_since(&self, t_secs: f64) -> bool {
        if t_secs <= 0.0 {
            return false;
        }
        let target = secs_to_ns(t_secs);
        let k = self.kill_at_ns.load(Ordering::Acquire);
        let i = self.interrupt_at_ns.load(Ordering::Acquire);
        (k > 0 && k >= target) || (i > 0 && i >= target)
    }

    /// Return the stop reason if `conv`'s current reply was stopped by kill or interrupt.
    /// Uses the atomic sequence counter so same-millisecond restart commands are never falsely killed.
    pub fn killed_for(&self, conv: &str) -> Option<String> {
        let began = {
            let map = self.conv_began.read();
            map.get(conv).copied()
        }?;
        if self.seq.load(Ordering::Acquire) > began.0 {
            Some(self.last_reason.read().clone())
        } else {
            None
        }
    }

    /// Return the latest stop reason string.
    pub fn reason(&self) -> String {
        self.last_reason.read().clone()
    }

    /// Current kill timestamp in seconds (0.0 if never fired).
    #[inline]
    pub fn kill_at(&self) -> f64 {
        ns_to_secs(self.kill_at_ns.load(Ordering::Acquire))
    }

    /// Current interrupt timestamp in seconds (0.0 if never fired).
    #[inline]
    pub fn interrupt_at(&self) -> f64 {
        ns_to_secs(self.interrupt_at_ns.load(Ordering::Acquire))
    }

    /// Snapshot of all current state fields.
    pub fn snapshot(&self) -> KillSnapshot {
        KillSnapshot {
            seq: self.seq.load(Ordering::Acquire),
            kind: self.kind.load(Ordering::Acquire),
            kill_at: self.kill_at(),
            interrupt_at: self.interrupt_at(),
            reason: self.last_reason.read().clone(),
            source: self.last_source.read().clone(),
            said: self.last_said.read().clone(),
        }
    }

    /// Block until `epoch() > seen_seq` or `timeout_ms` elapses.
    /// Returns `(changed, snapshot)` — wakes up in microseconds on kill/interrupt.
    pub fn wait_for_change(&self, seen_seq: u64, timeout_ms: u64) -> (bool, KillSnapshot) {
        if self.seq.load(Ordering::Acquire) > seen_seq {
            return (true, self.snapshot());
        }
        let deadline = Duration::from_millis(timeout_ms);
        let guard = self.notify_mu.lock().unwrap_or_else(|e| e.into_inner());
        if *guard > seen_seq {
            return (true, self.snapshot());
        }
        let (guard, _timeout) = self
            .notify_cv
            .wait_timeout_while(guard, deadline, |s| *s <= seen_seq)
            .unwrap_or_else(|e| e.into_inner());
        let changed = *guard > seen_seq || self.seq.load(Ordering::Acquire) > seen_seq;
        drop(guard);
        (changed, self.snapshot())
    }

    /// Override wall-clock timestamps explicitly (primarily for tests & cross-process sync).
    pub fn set_timestamps(&self, kill_at: Option<f64>, interrupt_at: Option<f64>) {
        if let Some(k) = kill_at {
            self.kill_at_ns.store(secs_to_ns(k), Ordering::SeqCst);
        }
        if let Some(i) = interrupt_at {
            self.interrupt_at_ns.store(secs_to_ns(i), Ordering::SeqCst);
        }
    }

    /// Clear all state (for deterministic unit tests).
    pub fn reset(&self) {
        self.seq.store(0, Ordering::SeqCst);
        self.kind.store(KIND_NONE, Ordering::SeqCst);
        self.kill_at_ns.store(0, Ordering::SeqCst);
        self.interrupt_at_ns.store(0, Ordering::SeqCst);
        self.seen_signal_mtime_ns.store(0, Ordering::SeqCst);
        self.conv_began.write().clear();
        *self.last_reason.write() = KILL_WHY.to_string();
        self.last_source.write().clear();
        self.last_said.write().clear();
        let mut guard = self.notify_mu.lock().unwrap_or_else(|e| e.into_inner());
        *guard = 0;
        drop(guard);
        self.notify_cv.notify_all();
    }

    /// Prime the seen signal-file mtime so pre-existing files do not trigger on startup.
    pub fn prime_signal_file(&self, path: &Path) {
        if let Ok(mtime_ns) = file_mtime_ns(path) {
            self.seen_signal_mtime_ns.store(mtime_ns, Ordering::SeqCst);
        } else {
            self.seen_signal_mtime_ns.store(0, Ordering::SeqCst);
        }
    }

    /// Atomically write the signal file and update seen mtime so this process ignores its own press.
    pub fn touch_signal_file(&self, path: &Path) -> std::io::Result<f64> {
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent)?;
        }
        let ts = ns_to_secs(now_ns());
        fs::write(path, format!("{ts:.6}"))?;
        if let Ok(mtime_ns) = file_mtime_ns(path) {
            self.seen_signal_mtime_ns.store(mtime_ns, Ordering::SeqCst);
        }
        Ok(ts)
    }

    /// Check whether another process updated the signal file within `max_age_secs`.
    /// If so, atomically fire the kill switch and return `true`.
    pub fn check_signal_file(&self, path: &Path, max_age_secs: f64) -> bool {
        let Ok(mtime_ns) = file_mtime_ns(path) else {
            return false;
        };
        let prev = self.seen_signal_mtime_ns.load(Ordering::Acquire);
        if mtime_ns <= prev {
            return false;
        }
        if self
            .seen_signal_mtime_ns
            .compare_exchange(prev, mtime_ns, Ordering::SeqCst, Ordering::Acquire)
            .is_err()
        {
            return false;
        }
        let age_ns = now_ns().saturating_sub(mtime_ns);
        let max_age_ns = secs_to_ns(max_age_secs);
        if age_ns < max_age_ns {
            self.fire("signal");
            true
        } else {
            false
        }
    }

    /// Set seen signal mtime explicitly (for tests).
    pub fn set_seen_signal_mtime(&self, mtime_secs: f64) {
        self.seen_signal_mtime_ns
            .store(secs_to_ns(mtime_secs), Ordering::SeqCst);
    }

    /// Get seen signal mtime in seconds.
    pub fn seen_signal_mtime(&self) -> f64 {
        ns_to_secs(self.seen_signal_mtime_ns.load(Ordering::Acquire))
    }
}

fn file_mtime_ns(path: &Path) -> std::io::Result<u64> {
    let meta = fs::metadata(path)?;
    let modified = meta.modified()?;
    let ns = modified
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos().min(u64::MAX as u128) as u64)
        .unwrap_or(0);
    Ok(ns)
}

static GLOBAL_KILL_SWITCH: Lazy<KillSwitchCore> = Lazy::new(KillSwitchCore::new);

/// Process-wide singleton `KillSwitchCore` shared across Rust and Python.
pub fn global_kill_switch() -> &'static KillSwitchCore {
    &GLOBAL_KILL_SWITCH
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Arc;
    use std::thread;
    use std::time::Instant;

    #[test]
    fn test_voice_control_classification() {
        for s in [
            "stop everything",
            "Edith, stop everything!",
            "hey edith stop all tasks",
            "kill switch",
            "emergency stop now",
            "cancel everything",
            "cancel all tasks please",
            "abort",
            "stop whatever you're doing",
        ] {
            assert!(is_kill(s), "expected kill: {s}");
            assert_eq!(classify_voice_control(s), "kill", "expected kill: {s}");
        }
        for s in [
            "stop",
            "wait",
            "hold on",
            "quiet",
            "ruko",
            "bas",
            "Edith, cancel that",
        ] {
            assert!(!is_kill(s), "should not be kill: {s}");
            assert!(is_stop(s), "expected stop: {s}");
            assert_eq!(classify_voice_control(s), "stop", "expected stop: {s}");
        }
        for s in ["go to sleep", "that's all for now", "bye edith", "standby"] {
            assert!(is_sleep(s), "expected sleep: {s}");
            assert_eq!(classify_voice_control(s), "sleep", "expected sleep: {s}");
        }
        for s in [
            "stop the music",
            "stop recording",
            "can you stop everything later",
            "edith",
            "what's the weather",
        ] {
            assert_eq!(classify_voice_control(s), "none", "expected none: {s}");
        }
    }

    #[test]
    fn test_atomic_epoch_avoids_same_ms_collision() {
        let ks = KillSwitchCore::new();
        let (s1, _t1) = ks.begin("c");
        assert!(!ks.is_aborted(s1));
        assert!(ks.killed_for("c").is_none());

        // Immediately fire with zero sleep — sequence counter MUST distinguish before vs after.
        let (kill_seq, kill_at) = ks.fire("test");
        assert_eq!(kill_seq, s1 + 1);
        assert!(kill_at > 0.0);
        assert!(ks.is_aborted(s1));
        assert_eq!(ks.killed_for("c").as_deref(), Some(KILL_WHY));

        // Immediately begin a new reply with zero sleep — MUST NOT be killed.
        let (s2, _t2) = ks.begin("c");
        assert_eq!(s2, kill_seq);
        assert!(!ks.is_aborted(s2));
        assert!(ks.killed_for("c").is_none());

        // Interrupt updates reason and bumps seq again.
        let (int_seq, int_at) = ks.interrupt("hud");
        assert_eq!(int_seq, kill_seq + 1);
        assert!(int_at > 0.0);
        assert!(ks.is_aborted(s2));
        assert_eq!(ks.killed_for("c").as_deref(), Some(INT_WHY));
    }

    #[test]
    fn test_wait_for_change_wakes_immediately() {
        let ks = Arc::new(KillSwitchCore::new());
        let ks_bg = Arc::clone(&ks);
        let seen = ks.epoch();
        let start = Instant::now();
        let handle = thread::spawn(move || {
            thread::sleep(Duration::from_millis(25));
            ks_bg.fire("hotkey");
        });
        let (changed, snap) = ks.wait_for_change(seen, 5000);
        handle.join().unwrap();
        let elapsed = start.elapsed();
        assert!(changed);
        assert_eq!(snap.kind_name(), "kill");
        assert_eq!(snap.source, "hotkey");
        assert!(
            elapsed < Duration::from_millis(500),
            "expected instant wake, took {elapsed:?}"
        );
    }

    #[test]
    fn test_signal_file_fresh_vs_stale() {
        let dir = tempfile::tempdir().unwrap();
        let sig = dir.path().join("kill.signal");
        let ks = KillSwitchCore::new();

        ks.touch_signal_file(&sig).unwrap();
        // Our own touch must not trigger.
        assert!(!ks.check_signal_file(&sig, 30.0));
        assert_eq!(ks.epoch(), 0);

        // Simulate external process writing a fresh file with reset seen mtime.
        ks.set_seen_signal_mtime(0.0);
        fs::write(&sig, "press").unwrap();
        assert!(ks.check_signal_file(&sig, 30.0));
        assert_eq!(ks.epoch(), 1);
        // Second check without modification must not re-fire.
        assert!(!ks.check_signal_file(&sig, 30.0));
        assert_eq!(ks.epoch(), 1);
    }
}
