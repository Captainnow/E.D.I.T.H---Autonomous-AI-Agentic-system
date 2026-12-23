//! Tools primitive — BaseTool trait, ToolExecutor, built-in tools, storage backends.

pub mod approval_store;
pub mod attachment_store;
pub mod builtin;
pub mod digest_store;
pub mod embedding_store;
pub mod executor;
pub mod rig_tools;
pub mod storage;
pub mod sync_state_store;
pub mod traits;

pub use approval_store::{ApprovalStore, PendingAction, PermissionRule};
pub use attachment_store::{AttachmentMetadata, AttachmentStore};
pub use digest_store::{DigestArtifactRow, DigestStore};
pub use embedding_store::EmbeddingIndexStore;
pub use executor::ToolExecutor;
pub use sync_state_store::{SyncCheckpoint, SyncStateStore};
pub use traits::BaseTool;
