"""The canonical adapter from a graph-view to a loop State (spec section 4.6). $0.

Rules (deterministic: the result does not depend on the order of nodes, edges or passage ids in the file):
* every node name and alias is a mention in each passage the node lists, assigned to that node; two different nodes
  claiming the same (passage, surface) mention is an error (no silent last-wins);
* every view edge becomes one EXTRACTED loop edge per passage it lists (one State edge per (view edge, passage)); both end
  mentions must exist in that passage; two view edges that give the same State edge are an error;
* State node ids are the view node ids.
`state_edge_ids` gives the State edge id of every (view edge, passage) so that mapping.json can be checked.
"""
from __future__ import annotations

from ..loop.state import State, extracted_edge_id, mention_id

ADD_EDGE_FIELDS = frozenset({"edge_id", "kind", "s_mention", "p_label", "o_mention", "o_literal", "passage_id"})


class AdapterError(ValueError):
    pass


def state_edge_ids(graph: dict, edge: dict, names: dict[str, str] | None = None) -> dict[str, str]:
    """{passage_id: State edge id} for one view edge. `names` ({node id: name}) may be passed by a caller that loops over many edges."""
    if names is None:
        names = {n["node_id"]: n["name"] for n in graph["nodes"]}
    return {pid: extracted_edge_id(names[edge["s"]], edge["rel"], names[edge["o"]], pid) for pid in sorted(set(edge["passage_ids"]))}


def state_from_graph(graph: dict) -> State:
    st = State()
    names = {n["node_id"]: n["name"] for n in graph["nodes"]}
    listed = {n["node_id"]: set(n["passage_ids"]) for n in graph["nodes"]}   # node ids are unique (contract)
    owner: dict[str, str] = {}
    for n in sorted(graph["nodes"], key=lambda x: x["node_id"]):
        st.nodes[n["node_id"]] = {"label": n["name"], "source_passage_ids": sorted(n["passage_ids"])}
        for pid in sorted(set(n["passage_ids"])):
            for surface in sorted({n["name"], *n["aliases"]}):
                mid = mention_id(pid, surface)
                if mid in owner and owner[mid] != n["node_id"]:
                    raise AdapterError(f"mention ({pid!r}, {surface!r}) belongs to both {owner[mid]!r} and {n['node_id']!r}")
                if mid not in owner:
                    owner[mid] = n["node_id"]
                    st.assignment_log.append({"mention_id": mid, "node_id": n["node_id"], "cause": "LINK"})
    for e in sorted(graph["edges"], key=lambda x: x["edge_id"]):
        for pid, eid in state_edge_ids(graph, e, names).items():
            for end in (e["s"], e["o"]):
                if pid not in listed.get(end, ()):
                    raise AdapterError(f"edge {e['edge_id']!r}: node {end!r} has no mention in passage {pid!r}")
            if eid in st.edges:
                raise AdapterError(f"edge {e['edge_id']!r} repeats a fact that is already in the State")
            row = {"edge_id": eid, "kind": "EXTRACTED", "s_mention": names[e["s"]], "p_label": e["rel"],
                   "o_mention": names[e["o"]], "passage_id": pid, "status": e["status"]}
            st.check_edge(row)
            st.seq += 1
            st.edges[eid] = {**row, "seq": st.seq}
    return st
