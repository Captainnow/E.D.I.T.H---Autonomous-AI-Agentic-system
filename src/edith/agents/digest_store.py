"""DigestStore — SQLite-backed storage for pre-computed digest artifacts."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from edith._rust_bridge import get_rust_module
from edith.core.paths import get_config_dir


@dataclass
class DigestArtifact:
    """A pre-computed morning digest ready for delivery."""

    text: str
    audio_path: Path
    sections: Dict[str, str]
    sources_used: List[str]
    generated_at: datetime
    model_used: str
    voice_used: str
    quality_score: float = 0.0
    evaluator_feedback: str = ""


def _dict_to_artifact(data: dict[str, Any]) -> DigestArtifact:
    return DigestArtifact(
        text=data["text"],
        audio_path=Path(data["audio_path"]),
        sections=data.get("sections", {}),
        sources_used=data.get("sources_used", []),
        generated_at=datetime.fromisoformat(data["generated_at"]),
        model_used=data["model_used"],
        voice_used=data["voice_used"],
        quality_score=data.get("quality_score", 0.0),
        evaluator_feedback=data.get("evaluator_feedback", ""),
    )


class DigestStore:
    """SQLite store for digest artifacts (Rust-backed)."""

    def __init__(self, db_path: str = "") -> None:
        if not db_path:
            db_path = str(get_config_dir() / "digest.db")
        self._db_path = db_path
        self._rust = get_rust_module().DigestStore(db_path)

    def save(self, artifact: DigestArtifact) -> None:
        """Save a digest artifact."""
        payload = {
            "text": artifact.text,
            "audio_path": str(artifact.audio_path),
            "sections": artifact.sections,
            "sources_used": artifact.sources_used,
            "generated_at": artifact.generated_at.isoformat(),
            "model_used": artifact.model_used,
            "voice_used": artifact.voice_used,
            "quality_score": artifact.quality_score,
            "evaluator_feedback": artifact.evaluator_feedback,
        }
        self._rust.save(json.dumps(payload))

    def get_latest(self) -> Optional[DigestArtifact]:
        """Return the most recent digest, or None."""
        raw = self._rust.get_latest()
        return _dict_to_artifact(json.loads(raw)) if raw is not None else None

    def get_today(self, timezone_name: str = "UTC") -> Optional[DigestArtifact]:
        """Return today's digest if it exists, or None."""
        try:
            from zoneinfo import ZoneInfo

            today = datetime.now(ZoneInfo(timezone_name)).strftime("%Y-%m-%d")
        except ImportError:
            today = datetime.now().strftime("%Y-%m-%d")

        raw = self._rust.get_by_date_prefix(today)
        return _dict_to_artifact(json.loads(raw)) if raw is not None else None

    def history(self, limit: int = 10) -> List[DigestArtifact]:
        """Return the N most recent digests."""
        return [_dict_to_artifact(d) for d in json.loads(self._rust.history(limit))]

    def close(self) -> None:
        self._rust.close()


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "agents/digest_store.py")
