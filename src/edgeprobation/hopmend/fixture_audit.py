"""Run the canonical cause auditor and reach on the loop State of a sample graph through the existing loop-State path. $0.

State.write -> graph.load_loop -> node membership from the view -> audit.Judge: the edges the auditor sees are the ones `load_loop`
builds from the State edges, not a conversion made here. Which passages a node belongs to follows the rule of the audit CLI: a node
is in the passages its view node lists (`passage_ids`), except the ones it is listed in only because a relation from that passage
ends at it (`relation_only_passage_ids`, written by hopmend analyze for LightRAG graphs); a node's entity type comes from the view too
(`type`). Membership travels with the node's name mention, so
after a merge or a relink the passage goes to the node that mention is assigned to now. The scorer is audit.WORKBENCH_SCORER, through
the same entry point (audit.Judge) as the audit CLI. Used by hopmend analyze, the repair service, the sample export and the synthetic
fixture, and by the tests that compare the screen-side evaluator with the audit CLI.
"""
from __future__ import annotations

import json
import tempfile
from collections import defaultdict
from pathlib import Path

from ..loop.state import mention_id
from .audit import WORKBENCH_SCORER, Judge
from .graph import load_loop


def view_membership(graph_view: dict, state) -> dict[str, dict[str, set[str]]]:
    """{passage id: {node id: surfaces}}: the member (node, passage) pairs of the view, each carried to the node that the node's name
    mention in that passage is assigned to in `state` (state_adapter.state_from_graph makes that mention for every listed passage).
    Only the name mention counts, as the relation mentions did before (they are names too): an alias mention that a partial relink
    moves elsewhere does not make its new node a member. A view without relation_only_passage_ids (every sample written before
    2026-12-05) uses all listed passages."""
    cur = state.current_assignments()
    out: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for n in graph_view["nodes"]:
        relation_only = set(n.get("relation_only_passage_ids") or ())
        for pid in set(n["passage_ids"]) - relation_only:
            node = cur.get(mention_id(pid, n["name"]))
            if node is not None:
                out[pid][node].add(n["name"])
    return out


def apply_view_membership(g, graph_view: dict, state) -> None:
    """Set node passages, passage nodes and passage forms of a load_loop graph from view_membership, and node types from the view
    (`type`, written for LightRAG nodes; the scorer's person rule reads it). Edges are not changed."""
    for n in graph_view["nodes"]:
        if n.get("type") and n["node_id"] in g.nodes:
            g.nodes[n["node_id"]].type = n["type"]
    member = view_membership(graph_view, state)
    for n in g.nodes.values():
        n.passages = set()
    g.passage_nodes = {}
    g.passage_forms = {}
    for pid, by_node in member.items():
        g.passage_nodes[pid] = set(by_node)
        g.passage_forms[pid] = {nid: set(f) for nid, f in by_node.items()}
        for nid in by_node:
            g.nodes[nid].passages.add(pid)


def loop_graph(graph_view: dict, state):
    """The auditor graph of a State: graph.load_loop on the written State files, node membership from the view."""
    with tempfile.TemporaryDirectory() as t:
        d = Path(t) / "state"
        state.write(d)
        pp = Path(t) / "passages.jsonl"
        pp.write_text("".join(json.dumps({"passage_id": p["passage_id"], "title": p["title"], "text": p["text"]}) + "\n"
                              for p in graph_view["passages"]), encoding="utf-8")
        g = load_loop(d, pp)
    apply_view_membership(g, graph_view, state)
    return g


class AuditContext:
    """The auditor graph of one State (built once) and the shared scorer on it; `chain(gold)` scores one gold chain."""

    def __init__(self, graph_view: dict, state, version: str = WORKBENCH_SCORER):
        self.graph = loop_graph(graph_view, state)
        self.text = {p["passage_id"]: p["text"] for p in graph_view["passages"]}
        self.judge = Judge(self.graph, self.text, "musique", version)
        self.aud = self.judge.aud

    def chain(self, gold: dict) -> dict:
        """gold: {qid, hops: [{id, a, b, passages}], bridges: [...]} (status "ok" unless given) -> scorer row with reach."""
        return self.judge.chain({"status": "ok", **gold})


def audit_chain(graph_view: dict, state, gold: dict) -> dict:
    """gold: {qid, hops: [{id, a, b, passages}], bridges: [{left, right, entity}]} -> auditor row with reach."""
    return AuditContext(graph_view, state).chain(gold)
