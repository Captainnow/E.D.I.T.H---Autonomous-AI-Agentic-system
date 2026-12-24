"""Knowledge graph storage backend — entity-relation store (Rust SQLite backend)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from edith._rust_bridge import get_rust_module
from edith.core.config import DEFAULT_CONFIG_DIR
from edith.core.registry import MemoryRegistry


@dataclass(slots=True)
class Entity:
    """A node in the knowledge graph."""

    entity_id: str
    entity_type: str
    name: str
    properties: Dict[str, Any] = field(default_factory=dict)
    created_at: float = 0.0


@dataclass(slots=True)
class Relation:
    """An edge between two entities."""

    source_id: str
    target_id: str
    relation_type: str
    weight: float = 1.0
    properties: Dict[str, Any] = field(default_factory=dict)
    created_at: float = 0.0


@dataclass(slots=True)
class GraphQueryResult:
    """Result from a graph pattern query."""

    entities: List[Entity] = field(default_factory=list)
    relations: List[Relation] = field(default_factory=list)


def _entity_from_dict(d: Dict[str, Any]) -> Entity:
    return Entity(
        entity_id=d["entity_id"],
        entity_type=d["entity_type"],
        name=d["name"],
        properties=dict(d.get("properties") or {}),
        created_at=float(d.get("created_at") or 0.0),
    )


def _relation_from_dict(d: Dict[str, Any]) -> Relation:
    return Relation(
        source_id=d["source_id"],
        target_id=d["target_id"],
        relation_type=d["relation_type"],
        weight=float(d.get("weight", 1.0)),
        properties=dict(d.get("properties") or {}),
        created_at=float(d.get("created_at") or 0.0),
    )


@MemoryRegistry.register("knowledge_graph")
class KnowledgeGraphMemory:
    """Rust SQLite-backed knowledge graph implementing MemoryBackend."""

    def __init__(
        self,
        db_path: Union[str, Path] = DEFAULT_CONFIG_DIR / "knowledge_graph.db",
        **kwargs: Any,
    ) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._rust = get_rust_module().KnowledgeGraphStore(str(self._db_path))

    def store(
        self,
        key: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Store content as an entity."""
        meta = metadata or {}
        self.add_entity(
            Entity(
                entity_id=key,
                entity_type=meta.get("entity_type", "document"),
                name=meta.get("name", key),
                properties={"content": content, **(meta.get("properties", {}))},
            )
        )

    def retrieve(self, key: str) -> Optional[str]:
        """Retrieve content by entity_id."""
        entity = self.get_entity(key)
        if entity:
            return entity.properties.get("content", json.dumps(entity.properties))
        return None

    def search(self, query: str, top_k: int = 5, **kwargs: Any) -> List[Dict[str, Any]]:
        """Search entities by name/type/content via Rust."""
        return json.loads(self._rust.search(query, int(top_k)))

    def delete(self, key: str) -> bool:
        """Delete an entity and its relations."""
        return bool(self._rust.delete(key))

    def clear(self) -> None:
        """Remove all entities and relations."""
        self._rust.clear()

    def add_entity(self, entity: Entity) -> None:
        """Add or update an entity."""
        payload = {
            "entity_id": entity.entity_id,
            "entity_type": entity.entity_type,
            "name": entity.name,
            "properties": entity.properties,
            "created_at": entity.created_at,
        }
        self._rust.add_entity(json.dumps(payload))

    def get_entity(self, entity_id: str) -> Optional[Entity]:
        """Get entity by ID."""
        raw = self._rust.get_entity(entity_id)
        return _entity_from_dict(json.loads(raw)) if raw is not None else None

    def add_relation(self, relation: Relation) -> None:
        """Add a relation between two entities."""
        payload = {
            "source_id": relation.source_id,
            "target_id": relation.target_id,
            "relation_type": relation.relation_type,
            "weight": relation.weight,
            "properties": relation.properties,
            "created_at": relation.created_at,
        }
        self._rust.add_relation(json.dumps(payload))

    def neighbors(
        self,
        entity_id: str,
        *,
        relation_type: Optional[str] = None,
        direction: str = "both",
        limit: int = 50,
    ) -> List[Entity]:
        """Get neighboring entities connected by relations."""
        raw = self._rust.neighbors(entity_id, relation_type, direction, int(limit))
        return [_entity_from_dict(d) for d in json.loads(raw)]

    def query_pattern(
        self,
        *,
        entity_type: Optional[str] = None,
        relation_type: Optional[str] = None,
        limit: int = 50,
    ) -> GraphQueryResult:
        """Query entities and relations matching a pattern."""
        raw = self._rust.query_pattern(entity_type, relation_type, int(limit))
        data = json.loads(raw)
        return GraphQueryResult(
            entities=[_entity_from_dict(d) for d in data.get("entities", [])],
            relations=[_relation_from_dict(d) for d in data.get("relations", [])],
        )

    def entity_count(self) -> int:
        return int(self._rust.entity_count())

    def relation_count(self) -> int:
        return int(self._rust.relation_count())

    def close(self) -> None:
        self._rust = None


__all__ = ["Entity", "GraphQueryResult", "KnowledgeGraphMemory", "Relation"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "tools/storage/knowledge_graph.py")
