"""Synthetic scaffold sample (spec section 5, `source: synthetic-fixture`). $0, deterministic.

Four chains: syn-001 is broken by one missing relation (K5) and its R2 proposal makes it connected; syn-002 is already
connected; syn-003 is split by two nodes for one entity (K2) and its R1 merge makes it connected; syn-004 has two broken
hops, so its one R2 proposal repairs a hop but not the chain.
The research summary file is present with an empty metric list: the synthetic sample carries no research figure, invented or
measured. The base state hash is the hash of the State built by the canonical adapter. Chain rows come from the existing loop-State path
(State.write -> graph.load_loop -> Auditor -> reach); two extra facts (e6, e7) mention the end nodes of the K5 hops without joining them.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import contracts as C

SEED = 20261121
TOOL_COMMIT = "synthetic"
ADAPTER = "synthetic-fixture/2"

P = {  # passage id -> (title, text)
    "p1": ("Alma Vale", "Alma Vale is a village in Norland. The village lies on the River Teth. The River Teth empties into the Whale Sea. It was founded in 1850."),
    "p2": ("River Teth", "The River Teth flows into Lake Orren. Lake Orren is the largest lake in Norland. Norland borders the Whale Sea."),
    "p3": ("Norland", "Norland is a country in the north. Its capital is Brightmoor."),
    "p4": ("Brightmoor", "Brightmoor city hosts the Royal Library. The capital is also home to the Royal Library."),
    "p5": ("Royal Library", "The Royal Library houses the Teth Archive."),
}
N = {  # node id -> (name, aliases, passages); every name and alias is a mention in each listed passage
    "n_alma": ("Alma Vale", [], ["p1"]), "n_norland": ("Norland", [], ["p1", "p2", "p3"]),
    "n_teth": ("River Teth", [], ["p1", "p2"]), "n_orren": ("Lake Orren", [], ["p2"]),
    "n_bright": ("Brightmoor", [], ["p3"]), "n_bright2": ("Brightmoor city", ["the capital"], ["p4"]),
    "n_lib": ("Royal Library", [], ["p4", "p5"]), "n_archive": ("Teth Archive", [], ["p5"]),
    "n_sea": ("Whale Sea", [], ["p1", "p2"]),
}
E_ = [  # edge id, s, o, rel, passages (one State edge per listed passage)
    ("e1", "n_alma", "n_norland", "village in", ["p1"]), ("e2", "n_teth", "n_orren", "flows into", ["p2"]),
    ("e3", "n_norland", "n_bright", "capital", ["p3"]), ("e4", "n_lib", "n_archive", "houses", ["p5"]),
    ("e5", "n_bright2", "n_lib", "hosts", ["p4"]),
    ("e6", "n_teth", "n_sea", "empties into", ["p1"]), ("e7", "n_norland", "n_sea", "borders", ["p2"]),
]


def mention_id(passage_id, surface):
    from edgeprobation.loop.state import mention_id as mid
    return mid(passage_id, surface)


def add_edit(s_mention, rel, o_mention, passage_id):
    from edgeprobation.loop.state import extracted_edge_id
    return {"op": "ADD", "edge": {"edge_id": extracted_edge_id(s_mention, rel, o_mention, passage_id), "kind": "EXTRACTED",
                                  "s_mention": s_mention, "p_label": rel, "o_mention": o_mention, "passage_id": passage_id}}


def _gen(name, version, method):
    g = {"name": name, "version": version, "method": method, "input_sha256": "0" * 64, "params_sha256": "0" * 64}
    return {**g, "generator_id": C.generator_id(g)}


GOLD = [  # the gold chain skeletons: hop end names and passages only; every other value is computed by the canonical auditor
    {"qid": "syn-001", "question": "Which lake does the river near Alma Vale flow into?",
     "hops": [{"id": "h1", "a": "Alma Vale", "b": "River Teth", "passages": ["p1"]},
              {"id": "h2", "a": "River Teth", "b": "Lake Orren", "passages": ["p2"]}],
     "bridges": [{"left": "h1", "right": "h2", "entity": "River Teth"}]},
    {"qid": "syn-002", "question": "What is the capital of the country where Alma Vale is?",
     "hops": [{"id": "h1", "a": "Alma Vale", "b": "Norland", "passages": ["p1"]},
              {"id": "h2", "a": "Norland", "b": "Brightmoor", "passages": ["p3"]}],
     "bridges": [{"left": "h1", "right": "h2", "entity": "Norland"}]},
    {"qid": "syn-003", "question": "Which archive does the library in the capital of Norland house?",
     "hops": [{"id": "h1", "a": "Norland", "b": "Brightmoor", "passages": ["p3"]},
              {"id": "h2", "a": "Brightmoor city", "b": "Royal Library", "passages": ["p4"]},
              {"id": "h3", "a": "Royal Library", "b": "Teth Archive", "passages": ["p5"]}],
     "bridges": [{"left": "h1", "right": "h2", "entity": "Brightmoor"}, {"left": "h2", "right": "h3", "entity": "Royal Library"}]},
    {"qid": "syn-004", "question": "Which lake in Norland is linked to the Royal Library?",
     "hops": [{"id": "h1", "a": "Alma Vale", "b": "Norland", "passages": ["p1"]},
              {"id": "h2", "a": "Norland", "b": "Lake Orren", "passages": ["p2"]},
              {"id": "h3", "a": "Lake Orren", "b": "Royal Library", "passages": ["p2", "p5"]}],
     "bridges": [{"left": "h1", "right": "h2", "entity": "Norland"}, {"left": "h2", "right": "h3", "entity": "Lake Orren"}]},
]


def view_graph(run_id):
    return {"schema": C.SCHEMA_GRAPH, "run_id": run_id,
            "nodes": [{"node_id": k, "name": v[0], "aliases": v[1], "passage_ids": v[2]} for k, v in N.items()],
            "edges": [{"edge_id": e[0], "s": e[1], "o": e[2], "rel": e[3], "passage_ids": e[4], "status": "MAIN"} for e in E_],
            "passages": [{"passage_id": k, "title": v[0], "text": v[1]} for k, v in P.items()]}


def chain_rows(run_id, graph, state):
    """Chain rows computed by the canonical auditor and reach on the State (nothing here is typed in by hand)."""
    from .fixture_audit import audit_chain
    rows = []
    for gold in GOLD:
        res = audit_chain(graph, state, gold)
        rows.append({"schema": C.SCHEMA_CHAIN, "run_id": run_id, "qid": gold["qid"], "question": gold["question"],
                     "split": "synthetic", "status": "ok", "excluded_reason": None, "connected": res["connected"],
                     "need": res["need"], "primary": res["primary"],
                     "hops": [{"hop_id": h["id"], "a": h["a"], "b": h["b"], "a_status": h["a_status"], "b_status": h["b_status"],
                               "a_nodes": h["a_nodes"], "b_nodes": h["b_nodes"], "passage_ids": h["passages"],
                               "fact": h["fact"], "tags": h["tags"]} for h in res["hops"]],
                     "bridges": [{k: b[k] for k in ("left", "right", "entity", "state")} for b in res["bridges"]],
                     "reach": res["reach"], "reach_basis": "computed"})
    return rows


def _proposals(run_id, base_hash):
    gate = {"status": "HUMAN_ONLY", "p3": {"state": "unknown", "source": "none", "generator_id": None,
                                         "scope": {"sample_key_sha256": None, "repair_kind": None, "analysis": "additional"},
                                         "evidence": None, "per_labeler": []}}
    gen = _gen("synthetic", "1", "synthetic")
    ap = {"run_id": run_id, "base_state_hash": base_hash}
    common = {"schema": C.SCHEMA_PROPOSAL, "run_id": run_id, "gate": gate, "generator": gen, "applies_to": ap}
    mids = sorted([mention_id("p4", "Brightmoor city"), mention_id("p4", "the capital")])
    return [
        {**common, "proposal_id": "pr-r2-001", "kind": "R2_ADD", "targets": [{"qid": "syn-001", "hop_id": "h1"}],
         "evidence": [{"passage_id": "p1", "sentence_index": 1, "text_span": "The village lies on the River Teth."}],
         "fact": {"s_mention": "Alma Vale", "rel": "lies on", "o_mention": "River Teth"}, "merge": None,
         "edits": [add_edit("Alma Vale", "lies on", "River Teth", "p1")]},
        {**common, "proposal_id": "pr-r2-002", "kind": "R2_ADD", "targets": [{"qid": "syn-004", "hop_id": "h2"}],
         "evidence": [{"passage_id": "p2", "sentence_index": 1, "text_span": "Lake Orren is the largest lake in Norland."}],
         "fact": {"s_mention": "Lake Orren", "rel": "lies in", "o_mention": "Norland"}, "merge": None,
         "edits": [add_edit("Lake Orren", "lies in", "Norland", "p2")]},
        {**common, "proposal_id": "pr-r1-001", "kind": "R1_MERGE", "targets": [{"qid": "syn-003", "hop_id": "h2"}],
         "evidence": [{"passage_id": "p4", "sentence_index": 1, "text_span": "The capital is also home to the Royal Library."}],
         "fact": None, "merge": {"keep_node_id": "n_bright", "drop_node_id": "n_bright2", "mention_ids": mids},
         "edits": [{"op": "RELINK", "mention_id": m, "node_id": "n_bright"} for m in mids]},
    ]


def _summary(run_id):
    # no metric rows: a research summary is injected from measured results only (spec 4.4b), and the synthetic sample has none to show
    return {"schema": C.SCHEMA_SUMMARY, "run_id": run_id, "summary_revision": 1, "metrics": []}


def registry():
    return [_gen("synthetic", "1", "synthetic"), _gen("s2_anchor_reread", "2026-10-27", "s2_anchor_reread")]


def build(out: str | Path) -> dict:
    from .state_adapter import state_edge_ids, state_from_graph
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    inputs = []
    sgh = C.source_graph_hash(inputs)
    run_id = C.compute_run_id(sgh, ADAPTER, SEED, TOOL_COMMIT)
    graph = view_graph(run_id)
    state = state_from_graph(graph)
    base_hash = state.state_hash()
    mapping = {"schema": C.SCHEMA_MAPPING, "run_id": run_id,
               "nodes": [{"source_id": f"src:{k}", "view_id": k, "state_node_id": k} for k in N],
               "edges": [{"source_fact_id": f"src:{e['edge_id']}", "view_edge_id": e["edge_id"], "passage_id": pid, "state_edge_id": eid}
                         for e in graph["edges"] for pid, eid in state_edge_ids(graph, e).items()]}
    chains, proposals, summary = chain_rows(run_id, graph, state), _proposals(run_id, base_hash), _summary(run_id)
    def jl(rows): return "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows)
    texts = {"graph-view.json": json.dumps(graph, sort_keys=True, ensure_ascii=False, indent=1) + "\n",
             "chains.jsonl": jl(chains), "proposals.jsonl": jl(proposals),
             "mapping.json": json.dumps(mapping, sort_keys=True, ensure_ascii=False, indent=1) + "\n",
             "research-summary.json": json.dumps(summary, sort_keys=True, ensure_ascii=False, indent=1) + "\n"}
    counts = {"graph-view.json": len(graph["nodes"]) + len(graph["edges"]) + len(graph["passages"]), "chains.jsonl": len(chains),
              "proposals.jsonl": len(proposals), "mapping.json": len(mapping["nodes"]) + len(mapping["edges"]),
              "research-summary.json": len(summary["metrics"])}
    files = {}
    for name, text in texts.items():
        (out / name).write_text(text, encoding="utf-8")
        files[name] = {"unit": C.CONTRACT_FILES[name][0], "count": counts[name], "sha256": C.sha256_hex(text.encode("utf-8"))}
    manifest = {"schema": C.SCHEMA_MANIFEST, "run_id": run_id, "source_graph_hash": sgh, "adapter_version": ADAPTER,
                "base_state_hash": base_hash, "sample": True, "synthetic": True, "source": "synthetic-fixture", "judgment_scope": "full-graph",
                "generators": registry(),
                "provenance": {"inputs": inputs, "dev_qids_sha256": None, "tool_commit": TOOL_COMMIT, "selection_seed": SEED},
                "files": files}
    (out / "manifest.json").write_text(json.dumps(manifest, sort_keys=True, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return manifest
