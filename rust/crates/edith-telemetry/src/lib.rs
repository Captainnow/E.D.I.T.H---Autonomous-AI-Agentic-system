//! Telemetry — InstrumentedEngine, TelemetryStore, energy monitoring.

pub mod aggregator;
pub mod energy;
pub mod flops;
pub mod instrumented;
pub mod itl;
pub mod phase;
pub mod session;
pub mod stats;
pub mod store;

pub use aggregator::{AggregatedStats, BatchStats, EngineStats, ModelStats, TelemetryAggregator, TelemetryAggregatorDb};
pub use instrumented::InstrumentedEngine;
pub use stats::{compute_stats, percentile_sorted, SummaryStats};
pub use store::{MiningStatsRecord, TelemetryStore};
