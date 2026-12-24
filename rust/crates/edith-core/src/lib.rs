//! EDITH Core — foundation types, registry, config, and event bus.
//!
//! This crate provides the shared data types, configuration loading,
//! component registry, and event bus used by all other EDITH crates.

pub mod config;
pub mod error;
pub mod events;
pub mod hardware;
pub mod kill_switch;
pub mod model_catalog;
pub mod registry;
pub mod types;

pub use config::{load_config, EdithConfig};
pub use error::EdithError;
pub use events::{Event, EventBus, EventType};
pub use kill_switch::{
    classify_voice_control, global_kill_switch, is_kill, is_sleep, is_stop, KillSnapshot,
    KillSwitchCore, INT_WHY, KILL_WHY, KIND_INTERRUPT, KIND_KILL, KIND_NONE,
};
pub use model_catalog::{merge_discovered_models, register_builtin_models, BUILTIN_MODELS};
pub use registry::TypedRegistry;
pub use types::*;
