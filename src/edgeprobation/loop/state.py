"""Loop KG state (PRD §5.2, FR-007(d), FR-011).

Three tables:

* edges: ``loop-edge/v1``. EXTRACTED edges carry mentions and a passage, never
  nodes; INFERRED edges carry nodes, a rule and evidence edge ids.
* assignments: mention -> node, append-only history; the current node of a
  mention is its latest row (cause LINK | SPLIT_ENTITY | RELINK).
* nodes: ``loop-node/v1``.

Status meaning (FR-011): MAIN feeds rule learning, inference and few-shot;
PROBATION is visible but excluded from those inputs; DEPRECATED is excluded.
No weights.

Hashes: every edge has a hash over its own row *and its resolved endpoints*,
so a RELINK or SPLIT_ENTITY changes exactly the edges whose endpoints move.
The state hash covers all edge hashes, all current assignments and all nodes.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

MAIN, PROBATION, DEPRECATED = "MAIN", "PROBATION", "DEPRECATED"
STATUSES = frozenset({MAIN, PROBATION, DEPRECATED})
EXTRACTED, INFERRED = "EXTRACTED", "INFERRED"
CAUSES = frozenset({"LINK", "SPLIT_ENTITY", "RELINK"})


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha(value: Any) -> str:
    return hashlib.sha256((value if isinstance(value, str) else _canon(value)).encode("utf-8")).hexdigest()


def mention_id(passage_id: str, mention: str) -> str:
    """FR-007(d): sha256(passage_id, mention string)."""
    return sha(["mention", passage_id, mention])


def extracted_edge_id(s_mention: str, p_label: str, o: str, passage_id: str) -> str:
    """FR-007(d): sha256(s_mention, p_label, o_mention, passage_id). Mention-level identity."""
    return sha(["extracted", s_mention, p_label, o, passage_id])


def inferred_edge_id(s_node: str, pid: str, o_node: str, rule_id: str, evidence: Iterable[str]) -> str:
    """FR-007(f): sha256(s_node, pid, o_node, rule_id, sorted(evidence_edge_ids))."""
    return sha(["inferred", s_node, pid, o_node, rule_id, sorted(evidence)])


class StateError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


@dataclass
class State:
    edges: dict[str, dict[str, Any]] = field(default_factory=dict)
    assignment_log: list[dict[str, Any]] = field(default_factory=list)
    nodes: dict[str, dict[str, Any]] = field(default_factory=dict)
    seq: int = 0  # edit sequence; an edge's ``seq`` is the sequence of its latest status change

    # ---------- reads ----------
    def current_assignments(self) -> dict[str, str]:
        cur: dict[str, str] = {}
        for row in self.assignment_log:
            cur[row["mention_id"]] = row["node_id"]
        return cur

    def endpoints(self, edge: dict[str, Any], assign: dict[str, str] | None = None) -> tuple[str | None, str | None]:
        """(s_node, o_node) of an edge; o_node is None for a literal object."""
        if edge["kind"] == INFERRED:
            return edge["s_node"], edge["o_node"]
        assign = self.current_assignments() if assign is None else assign
        s = assign.get(mention_id(edge["passage_id"], edge["s_mention"]))
        o = None if edge.get("o_literal") is not None else assign.get(mention_id(edge["passage_id"], edge["o_mention"]))
        return s, o

    def fact_key(self, edge: dict[str, Any], assign: dict[str, str] | None = None) -> tuple | None:
        """(s_node, pid, o_node | literal). None while an endpoint is unassigned or the PID is unmapped."""
        s, o = self.endpoints(edge, assign)
        if s is None or edge.get("pid") is None:
            return None
        if edge.get("o_literal") is not None:
            return (s, edge["pid"], "literal:" + str(edge["o_literal"]))
        return None if o is None else (s, edge["pid"], o)

    def edge_hash(self, edge_id: str, assign: dict[str, str] | None = None) -> str:
        e = self.edges[edge_id]
        row = {k: v for k, v in e.items() if k != "seq"}
        return sha({"edge": row, "endpoints": list(self.endpoints(e, assign))})

    def edge_hashes(self) -> dict[str, str]:
        assign = self.current_assignments()
        return {i: self.edge_hash(i, assign) for i in sorted(self.edges)}

    def state_hash(self) -> str:
        return sha({"edges": self.edge_hashes(), "assignments": sorted(self.current_assignments().items()),
                    "nodes": {k: self.nodes[k] for k in sorted(self.nodes)}})

    def fact_status(self) -> dict[tuple, str]:
        """FR-007(d): a fact key takes the status of its edge with the latest edit.

        Edges never edited share seq 0; among those MAIN > PROBATION > DEPRECATED (a fact
        that one passage supports stays MAIN), then edge id, so the result is deterministic."""
        assign = self.current_assignments()
        rank = {DEPRECATED: 0, PROBATION: 1, MAIN: 2}
        best: dict[tuple, tuple[int, int, str, str]] = {}
        for i, e in self.edges.items():
            k = self.fact_key(e, assign)
            if k is None:
                continue
            cand = (e.get("seq", 0), rank[e["status"]], i, e["status"])
            if k not in best or cand[:3] > best[k][:3]:
                best[k] = cand
        return {k: v[3] for k, v in best.items()}

    def main_facts(self) -> set[tuple]:
        return {k for k, st in self.fact_status().items() if st == MAIN}

    # ---------- validation ----------
    def check_edge(self, e: dict[str, Any]) -> None:
        if e.get("status") not in STATUSES:
            raise StateError("BAD_STATUS", f"{e.get('status')!r}")
        if e.get("kind") == EXTRACTED:
            for k in ("s_mention", "passage_id", "p_label"):
                if not e.get(k):
                    raise StateError("BAD_EDGE", f"extracted edge without {k}")
            if (e.get("o_mention") is None) == (e.get("o_literal") is None):
                raise StateError("BAD_EDGE", "extracted edge needs exactly one of o_mention / o_literal")
            want = extracted_edge_id(e["s_mention"], e["p_label"], e.get("o_mention") or str(e["o_literal"]), e["passage_id"])
        elif e.get("kind") == INFERRED:
            for k in ("s_node", "o_node", "pid", "rule_id"):
                if not e.get(k):
                    raise StateError("BAD_EDGE", f"inferred edge without {k}")
            want = inferred_edge_id(e["s_node"], e["pid"], e["o_node"], e["rule_id"], e.get("evidence_edge_ids", []))
        else:
            raise StateError("BAD_EDGE", f"kind {e.get('kind')!r}")
        if e.get("edge_id") != want:
            raise StateError("BAD_EDGE_ID", f"{e.get('edge_id')} != {want}")

    # ---------- files ----------
    def copy(self) -> "State":
        return copy.deepcopy(self)

    def write(self, directory: Path) -> None:
        from ..contracts import write_new_jsonl

        directory = Path(directory)
        write_new_jsonl(directory / "edges.jsonl",
                        [{"schema_version": "loop-edge/v1", **self.edges[i]} for i in sorted(self.edges)])
        write_new_jsonl(directory / "assignments.jsonl",
                        [{"schema_version": "loop-assignment/v1", **r} for r in self.assignment_log])
        write_new_jsonl(directory / "nodes.jsonl",
                        [{"schema_version": "loop-node/v1", "node_id": k, **self.nodes[k]} for k in sorted(self.nodes)])

    @classmethod
    def read(cls, directory: Path) -> "State":
        directory = Path(directory)

        def rows(name: str) -> list[dict[str, Any]]:
            p = directory / name
            return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []

        st = cls()
        for r in rows("edges.jsonl"):
            r.pop("schema_version", None)
            st.edges[r["edge_id"]] = r
            st.seq = max(st.seq, r.get("seq", 0))
        for r in rows("assignments.jsonl"):
            r.pop("schema_version", None)
            st.assignment_log.append(r)
        for r in rows("nodes.jsonl"):
            r.pop("schema_version", None)
            st.nodes[r.pop("node_id")] = r
        return st
