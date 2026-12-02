"""Run the canonical cause auditor and reach on the loop State of a sample graph through the existing loop-State path. $0.

State.write -> graph.load_loop -> Auditor.chain -> chain_reach (+ global_alignment): the graph the auditor sees is the one
`load_loop` builds (passage nodes and forms come from the end mentions of State edges), not a conversion made here. Used to
generate the synthetic fixture's chain rows and by the tests that compare the screen-side evaluator with it.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from .audit import Auditor
from .graph import load_loop
from .reach import chain_reach, global_alignment


def loop_graph(graph_view: dict, state):
    """The auditor graph of a State, built by graph.load_loop from the written State files."""
    with tempfile.TemporaryDirectory() as t:
        d = Path(t) / "state"
        state.write(d)
        pp = Path(t) / "passages.jsonl"
        pp.write_text("".join(json.dumps({"passage_id": p["passage_id"], "title": p["title"], "text": p["text"]}) + "\n"
                              for p in graph_view["passages"]), encoding="utf-8")
        return load_loop(d, pp)


class AuditContext:
    """The auditor graph of one State (built once) and the auditor on it; `chain(gold)` scores one gold chain."""

    def __init__(self, graph_view: dict, state):
        self.graph = loop_graph(graph_view, state)
        self.text = {p["passage_id"]: p["text"] for p in graph_view["passages"]}
        self.aud = Auditor(self.graph, self.text, "musique", set())

    def chain(self, gold: dict) -> dict:
        res = self.aud.chain({"qid": gold["qid"], "status": "ok", "hops": gold["hops"], "bridges": gold["bridges"]})
        names = {x for h in gold["hops"] for x in (h["a"], h["b"])}
        res["reach"] = chain_reach(self.graph, res, global_alignment(self.aud, names))
        return res


def audit_chain(graph_view: dict, state, gold: dict) -> dict:
    """gold: {qid, hops: [{id, a, b, passages}], bridges: [{left, right, entity}]} -> auditor row with reach."""
    return AuditContext(graph_view, state).chain(gold)
