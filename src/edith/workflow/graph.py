"""WorkflowGraph — DAG with Rust-backed validation, topological sort, and stages."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from edith._rust_bridge import get_rust_module
from edith.workflow.types import WorkflowEdge, WorkflowNode


class WorkflowGraph:
    """Directed acyclic graph of workflow nodes backed by Rust ``WorkflowGraph``."""

    def __init__(self, name: str = "") -> None:
        self.name = name
        self._nodes: Dict[str, WorkflowNode] = {}
        self._edges: List[WorkflowEdge] = []
        self._rust = get_rust_module().WorkflowGraph(name)

    def add_node(self, node: WorkflowNode) -> None:
        node_type = getattr(node.node_type, "value", str(node.node_type))
        self._rust.add_node(node.id, node_type, node.agent, list(node.tools))
        self._nodes[node.id] = node

    def add_edge(self, edge: WorkflowEdge) -> None:
        self._rust.add_edge(edge.source, edge.target)
        self._edges.append(edge)

    def get_node(self, node_id: str) -> Optional[WorkflowNode]:
        return self._nodes.get(node_id)

    @property
    def nodes(self) -> List[WorkflowNode]:
        return list(self._nodes.values())

    @property
    def edges(self) -> List[WorkflowEdge]:
        return list(self._edges)

    def validate(self) -> Tuple[bool, str]:
        """Validate the graph: check for cycles via Rust DFS."""
        return self._rust.validate()

    def topological_sort(self) -> List[str]:
        """Return node IDs in topological order via Rust Kahn's algorithm."""
        return list(self._rust.topological_sort())

    def execution_stages(self) -> List[List[str]]:
        """Group nodes into parallel execution stages via Rust."""
        return [list(stage) for stage in self._rust.execution_stages()]

    def predecessors(self, node_id: str) -> List[str]:
        return list(self._rust.predecessors(node_id))

    def successors(self, node_id: str) -> List[str]:
        return list(self._rust.successors(node_id))


__all__ = ["WorkflowGraph"]


# No Rust extension (not built here, or broken by a Python update): the original
# pure-Python implementation takes over, so EDITH keeps working. See edith/_py.
from edith._rust_bridge import RUST_AVAILABLE as _RUST_OK  # noqa: E402

if not _RUST_OK:
    from edith._py import fallback as _fallback  # noqa: E402

    _fallback(globals(), "workflow/graph.py")
