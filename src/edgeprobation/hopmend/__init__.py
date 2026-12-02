"""HopMend (PRD r5 ``docs/prd/graph-repair-by-navigation.md``): graph-side code for judgment A and B.

``graph`` holds the FR-01 loaders that turn HippoRAG OpenIE, LightRAG graphml and the loop state into one
in-memory representation. ``acceptance`` checks the loaded counts against the frozen-input manifest.
"""

from .graph import (
    Edge,
    Graph,
    GraphLoadError,
    Node,
    hippo_normalize,
    load_hippo,
    load_lightrag,
    load_loop,
)

__all__ = [
    "Edge",
    "Graph",
    "GraphLoadError",
    "Node",
    "hippo_normalize",
    "load_hippo",
    "load_lightrag",
    "load_loop",
]
