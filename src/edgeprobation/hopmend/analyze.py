"""Make a workbench sample from your own files: a graph you already built, its passages, and chains you wrote down. $0, no network, no model.

    hopmend analyze --graph <LightRAG working dir | row jsonl> --builder lightrag|hippo|kggen --passages <passages.jsonl>
                    --chains <chains.json> [--proposals <proposals.json>] [--scope full|chain-passages] --out <new sample dir>
    hopmend --sample <sample dir> --operator-out <new dir>          # then open the printed address

It reads only the files you name and writes one new directory. It never writes to your graph files, calls no model and makes no
repair proposal of its own: the proposals shown on the screens are the ones you give with --proposals.

The cause scorer is the one the workbench uses everywhere. People checked it on three of five graph builds (the About screen has the
table). On any other data, yours included, the causes it reports are unverified: read them as a first sorting, not as a result.

Inputs
  --graph, --builder  as for `hopmend diagnose`: a LightRAG working directory (graph_chunk_entity_relation.graphml), or a jsonl with one
                      row per passage: {"passage_id", "entities": [...], "triples": [[subject, relation, object], ...]} (hippo, kggen).
  --passages          jsonl, one row per passage: {"passage_id", "text", "title" (optional)}.
  --chains            the chains to judge, written by you. JSON: a list, or {"chains": [...]}; a .jsonl file holds one chain per line.
                        {"id": "q1", "question": "Which lake does the river near Alma Vale flow into?",
                         "hops": [{"start": "Alma Vale", "answer": "River Teth", "passages": ["p1"]},
                                  {"start": "River Teth", "answer": "Lake Orren", "passages": ["p2"]}]}
                      A hop says: in these passages, the start entity leads to the answer entity. Chains are linear: hop n+1 starts at
                      the entity hop n answers. When the two names differ, hop n+1 must say "same_entity_as_previous_answer": true.
                      One name per hop end (no alias list): the sample contract carries one name. Branching chains are not supported.
  --proposals         optional repairs to try, written by you. JSON: a list, or {"proposals": [...]}.
                        {"id": "add-1", "kind": "add_relation", "subject": "Alma Vale", "relation": "lies on", "object": "River Teth",
                         "evidence": {"passage": "p1", "text": "The village lies on the River Teth."},
                         "targets": [{"chain": "q1", "hop": 1}]}
                        {"id": "merge-1", "kind": "merge_nodes", "keep": "Brightmoor", "drop": "Brightmoor city",
                         "evidence": {"passage": "p4", "text": "The capital is also home to the Royal Library."},
                         "targets": [{"chain": "q3", "hop": 2}]}
                      The evidence text must occur in that passage. Subject and object must be nodes the graph has in the evidence
                      passage; keep and drop are node names (or node ids) of the graph. Hops are counted from 1.
  --scope             full (default): the whole graph goes into the sample. chain-passages: only the part of the graph that lives in
                      the passages the chains and proposals cite; the screens then say the chains were judged on a smaller graph.

What is checked. Errors stop the run, name the file, the chain and the hop, and leave no output directory: a missing or mistyped field,
an unknown field, a repeated chain id, a chain without hops, a passage id that the passages file does not have, a chain that is not
linear, an existing --out. A hop passage from which the graph holds nothing is a warning, not an error: the hop is then judged with
both ends absent, which is a finding about the graph.

How the graph is read. The workbench judges on its own state of the graph, built from relations: a node counts as present in a passage
when a relation extracted from that passage has it as an end. Self-loops are left out. The run prints how many node-passage pairs,
relations and passage references this changed, and writes the same counts to README.md in the sample.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import uuid
from collections import Counter
from pathlib import Path

from . import contracts as C
from . import detect as D
from . import diagnose as DG
from .audit import fold
from .fixture_audit import AuditContext
from .state_adapter import AdapterError, state_edge_ids, state_from_graph
from ..loop.state import extracted_edge_id

ADAPTER = "analyze-%s/1"
TOOL = "analyze/1"
SOURCE = "user-sample"
SPLIT = "user"
GENERATOR_NAME = "user-supplied"
NO_REL = "(unnamed relation)"
CHAIN_FIELDS = {"id", "question", "hops"}
HOP_FIELDS = {"start", "answer", "passages", "same_entity_as_previous_answer"}
ADD_FIELDS = {"id", "kind", "subject", "relation", "object", "evidence", "targets"}
MERGE_FIELDS = {"id", "kind", "keep", "drop", "evidence", "targets"}
SCORER_NOTE = ("The cause scorer was checked against people on three of five graph builds (see the About screen). "
               "On other data the causes it reports are unverified.")


class AnalyzeError(ValueError):
    pass


# the names the screens use for the cause codes (demo/src/hopmend/labels.js)
CAUSE_NAMES = {"K5": "missing relation", "K2": "entity split", "K4": "mention boundary error", "K1u": "partial alignment",
               "K1a": "entity not extracted", "K0": "data defect", "K10": "passage not extracted"}

def _dedup(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"repeated member name {k!r}")
        out[k] = v
    return out


def _loads(text: str, where: str):
    try:
        return json.loads(text, object_pairs_hook=_dedup)
    except ValueError as e:
        raise AnalyzeError(f"{where}: not valid JSON ({e})")


def _read_text(path: Path, what: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise AnalyzeError(f"{what} file {str(path)!r} could not be read ({type(e).__name__})")


def _items(path: Path, what: str, member: str) -> list:
    """The list of a chains or proposals file: a JSON list, {member: [...]}, or (.jsonl) one object per line."""
    text, name = _read_text(path, what), Path(path).name
    if Path(path).suffix.lower() == ".jsonl":
        return [_loads(line, f"{name} line {i}") for i, line in enumerate(text.splitlines(), 1) if line.strip()]
    doc = _loads(text, name)
    if isinstance(doc, dict) and set(doc) == {member} and isinstance(doc[member], list):
        return doc[member]
    if isinstance(doc, list):
        return doc
    raise AnalyzeError(f"{name}: expected a list, or an object with the one member {member!r} holding a list")


def _str(v) -> bool:
    return isinstance(v, str) and bool(v.strip())


def read_passages(path: Path) -> dict[str, tuple[str, str]]:
    """{passage id: (title, text)}; every row is checked and a repeated id is an error."""
    name, out = Path(path).name, {}
    for i, line in enumerate(_read_text(path, "passages").splitlines(), 1):
        if not line.strip():
            continue
        r = _loads(line, f"{name} line {i}")
        if not isinstance(r, dict) or not _str(r.get("passage_id")) or not isinstance(r.get("text"), str) or not isinstance(r.get("title", ""), str):
            raise AnalyzeError(f"{name} line {i}: needs passage_id (string), text (string) and optionally title (string)")
        if r["passage_id"] in out:
            raise AnalyzeError(f"{name} line {i}: passage_id {r['passage_id']!r} is repeated")
        out[r["passage_id"]] = (r.get("title", ""), r["text"])
    if not out:
        raise AnalyzeError(f"{name}: no passage rows")
    return out


def read_chains(path: Path, passages: dict) -> list[dict]:
    """Chains in the scorer's input form: {qid, question, hops: [{id, a, b, passages}], bridges: [{left, right, entity}]}."""
    name, out, seen = Path(path).name, [], set()
    rows = _items(path, "chains", "chains")
    if not rows:
        raise AnalyzeError(f"{name}: no chains")
    for n, c in enumerate(rows, 1):
        if not isinstance(c, dict):
            raise AnalyzeError(f"{name}: chain number {n} is not an object")
        cid = c.get("id")
        if not _str(cid):
            raise AnalyzeError(f"{name}: chain number {n}: field 'id' is missing or not a non-empty string")
        where = f"{name}: chain {cid!r}"
        if cid in seen:
            raise AnalyzeError(f"{where}: the id is used by more than one chain")
        seen.add(cid)
        if set(c) - CHAIN_FIELDS:
            raise AnalyzeError(f"{where}: unknown field(s) {sorted(set(c) - CHAIN_FIELDS)} (allowed: {sorted(CHAIN_FIELDS)})")
        if not _str(c.get("question")):
            raise AnalyzeError(f"{where}: field 'question' is missing or not a non-empty string")
        if not isinstance(c.get("hops"), list):
            raise AnalyzeError(f"{where}: field 'hops' is missing or not a list")
        if not c["hops"]:
            raise AnalyzeError(f"{where}: the chain has no hops")
        hops = []
        for i, h in enumerate(c["hops"], 1):
            hw = f"{where}, hop {i}"
            if not isinstance(h, dict):
                raise AnalyzeError(f"{hw}: not an object")
            if set(h) - HOP_FIELDS:
                raise AnalyzeError(f"{hw}: unknown field(s) {sorted(set(h) - HOP_FIELDS)} (allowed: {sorted(HOP_FIELDS)})")
            for f in ("start", "answer"):
                if not _str(h.get(f)):
                    raise AnalyzeError(f"{hw}: field {f!r} is missing or not a non-empty string")
            ps = h.get("passages")
            if not isinstance(ps, list) or not ps or not all(_str(p) for p in ps) or len(set(ps)) != len(ps):
                raise AnalyzeError(f"{hw}: field 'passages' must be a non-empty list of distinct passage ids")
            for p in ps:
                if p not in passages:
                    raise AnalyzeError(f"{hw}: passage {p!r} is not in the passages file")
            same = h.get("same_entity_as_previous_answer", False)
            if not isinstance(same, bool) or (same and i == 1):
                raise AnalyzeError(f"{hw}: field 'same_entity_as_previous_answer' must be true or false, and the first hop cannot set it")
            if i > 1 and not same and fold(h["start"]) != fold(hops[-1]["b"]):
                raise AnalyzeError(f"{hw}: the chain is not linear: this hop starts at {h['start']!r} but hop {i - 1} answers {hops[-1]['b']!r}. "
                                   "If both name one entity, set \"same_entity_as_previous_answer\": true; branching chains are not supported")
            hops.append({"id": f"h{i}", "a": h["start"], "b": h["answer"], "passages": list(ps)})
        bridges = [{"left": x["id"], "right": y["id"], "entity": x["b"]} for x, y in zip(hops, hops[1:])]
        out.append({"qid": cid, "question": c["question"], "hops": hops, "bridges": bridges})
    return out


def _edge_id(s: str, rel: str, o: str) -> str:
    return "e" + hashlib.sha256(json.dumps([s, rel, o], ensure_ascii=False).encode("utf-8")).hexdigest()[:14]


def graph_view(g, passages: dict, keep: set | None, notes: Counter) -> tuple[list, list, dict]:
    """View nodes and edges of a loaded graph, and {view edge id: [subject id, relation, object id]} for the mapping.

    keep: None for the whole graph, or the passage ids the view is cut down to. Every change to what the files say is counted in notes.
    A relation's passages are added to its end nodes so that the State has the mentions the relation needs; a passage a node gets only
    this way is also listed in the node's relation_only_passage_ids, and the scorer does not count the node as a member of it
    (fixture_audit.view_membership): membership stays what the loader read, as in the audit CLI. A node's entity type, when the loader
    has one, is kept as `type`."""
    known = set(passages) if keep is None else set(passages) & keep
    node_p = {nid: set(n.passages) for nid, n in g.nodes.items()}
    own_p = {nid: set(ps) for nid, ps in node_p.items()}
    with_rel: set[tuple[str, str]] = set()
    edges, facts = {}, {}
    for e in g.edges:
        if e.s == e.o:
            notes["self_loops_left_out"] += 1
            continue
        notes["relation_passage_refs_not_in_passages_file"] += len(set(e.passages) - set(passages))
        pids = set(e.passages) & known
        if not pids:
            notes["relations_left_out_no_kept_passage"] += 1
            continue
        rel = (e.rel or "").strip()
        if not rel:
            rel = NO_REL
            notes["relations_without_a_name"] += 1
        for end in (e.s, e.o):
            notes["node_passage_pairs_added_from_relations"] += len(pids - node_p[end])
            node_p[end] |= pids
            with_rel.update((end, p) for p in pids)
        eid = _edge_id(e.s, rel, e.o)
        if eid in edges:
            edges[eid]["passage_ids"] = sorted(set(edges[eid]["passage_ids"]) | pids)
        else:
            edges[eid] = {"edge_id": eid, "s": e.s, "o": e.o, "rel": rel, "passage_ids": sorted(pids), "status": "MAIN"}
            facts[eid] = [e.s, e.rel, e.o]
    name_use = Counter(n.name for n in g.nodes.values())
    nodes = []
    for nid in sorted(g.nodes):
        n = g.nodes[nid]
        notes["node_passage_refs_not_in_passages_file"] += len(node_p[nid] - set(passages))
        pids = sorted(node_p[nid] & known)
        if not pids:
            notes["nodes_left_out_no_kept_passage"] += 1
            continue
        notes["node_passage_pairs_without_relation"] += sum(1 for p in pids if (nid, p) not in with_rel)
        name = n.name if _str(n.name) and name_use[n.name] == 1 else nid
        if name != n.name:
            notes["nodes_shown_by_id_name_not_unique"] += 1
        row = {"node_id": nid, "name": name, "aliases": [], "passage_ids": pids}
        relation_only = sorted(set(pids) - own_p[nid])
        if relation_only:
            row["relation_only_passage_ids"] = relation_only
        if _str(n.type):
            row["type"] = n.type          # the loader's entity type (LightRAG); the scorer's person rule reads it
        nodes.append(row)
    return nodes, [edges[k] for k in sorted(edges)], facts


def _find_node(name: str, nodes: list, passage: str | None):
    """The one node a name stands for: by id or exact name first, else by folded name. None when there is none, a list when several."""
    pool = [n for n in nodes if passage is None or passage in n["passage_ids"]]
    for test in (lambda n: n["node_id"] == name or n["name"] == name, lambda n: fold(n["name"]) == fold(name)):
        hit = [n for n in pool if test(n)]
        if len(hit) == 1:
            return hit[0]
        if hit:
            return hit
    return None


def read_proposals(path: Path, passages: dict, chains: list, nodes: list, state, run_id: str, base_hash: str, generator: dict) -> list[dict]:
    """The user's proposals as contract rows (the edits are derived here; nothing is proposed by this tool)."""
    name, out, seen = Path(path).name, [], set()
    hops_of = {c["qid"]: len(c["hops"]) for c in chains}
    assigned = state.current_assignments()
    gate = C.unevaluated_gate()
    for n, p in enumerate(_items(path, "proposals", "proposals"), 1):
        if not isinstance(p, dict) or not _str(p.get("id")):
            raise AnalyzeError(f"{name}: proposal number {n}: field 'id' is missing or not a non-empty string")
        where = f"{name}: proposal {p['id']!r}"
        if p["id"] in seen:
            raise AnalyzeError(f"{where}: the id is used by more than one proposal")
        seen.add(p["id"])
        kind = p.get("kind")
        if kind not in ("add_relation", "merge_nodes"):
            raise AnalyzeError(f"{where}: field 'kind' must be \"add_relation\" or \"merge_nodes\"")
        allowed = ADD_FIELDS if kind == "add_relation" else MERGE_FIELDS
        if set(p) - allowed:
            raise AnalyzeError(f"{where}: unknown field(s) {sorted(set(p) - allowed)} (allowed: {sorted(allowed)})")
        for f in sorted(allowed - {"id", "kind", "evidence", "targets"}):
            if not _str(p.get(f)):
                raise AnalyzeError(f"{where}: field {f!r} is missing or not a non-empty string")
        ev = p.get("evidence")
        if not isinstance(ev, dict) or set(ev) != {"passage", "text"} or not _str(ev["passage"]) or not _str(ev["text"]):
            raise AnalyzeError(f"{where}: field 'evidence' must be {{\"passage\": <passage id>, \"text\": <words of that passage>}}")
        pid = ev["passage"]
        if pid not in passages:
            raise AnalyzeError(f"{where}: evidence passage {pid!r} is not in the passages file")
        body = passages[pid][1]
        if ev["text"] not in body:
            raise AnalyzeError(f"{where}: the evidence text does not occur in passage {pid!r} (it must be copied from the passage exactly)")
        sents = D.sentences(body)
        sent = next((i for i, s in enumerate(sents) if ev["text"] in s), 0)
        targets = p.get("targets")
        if not isinstance(targets, list) or not targets:
            raise AnalyzeError(f"{where}: field 'targets' must be a non-empty list of {{\"chain\": <chain id>, \"hop\": <number from 1>}}")
        tg = []
        for t in targets:
            if not isinstance(t, dict) or set(t) != {"chain", "hop"} or isinstance(t["hop"], bool) or not isinstance(t["hop"], int):
                raise AnalyzeError(f"{where}: a target must be {{\"chain\": <chain id>, \"hop\": <number from 1>}}")
            if t["chain"] not in hops_of:
                raise AnalyzeError(f"{where}: target chain {t['chain']!r} is not in the chains file")
            if not 1 <= t["hop"] <= hops_of[t["chain"]]:
                raise AnalyzeError(f"{where}: target chain {t['chain']!r} has no hop {t['hop']} (it has {hops_of[t['chain']]})")
            tg.append({"qid": t["chain"], "hop_id": f"h{t['hop']}"})
        row = {"schema": C.SCHEMA_PROPOSAL, "run_id": run_id, "proposal_id": p["id"], "targets": tg,
               "evidence": [{"passage_id": pid, "sentence_index": sent, "text_span": ev["text"]}], "gate": gate, "generator": generator,
               "applies_to": {"run_id": run_id, "base_state_hash": base_hash}}
        if kind == "add_relation":
            ends = {}
            for f in ("subject", "object"):
                hit = _find_node(p[f], nodes, pid)
                if not isinstance(hit, dict):
                    here = sorted(x["name"] for x in nodes if pid in x["passage_ids"])
                    raise AnalyzeError(f"{where}: {f} {p[f]!r} is {'not a node' if hit is None else 'more than one node'} of the graph in passage {pid!r} "
                                       f"(nodes the graph has there: {here[:20]}). A relation can be added only between two nodes of the evidence passage")
                ends[f] = hit["name"]
            if ends["subject"] == ends["object"]:
                raise AnalyzeError(f"{where}: subject and object are the same node")
            eid = extracted_edge_id(ends["subject"], p["relation"], ends["object"], pid)
            if eid in state.edges:
                raise AnalyzeError(f"{where}: the graph already has that relation from passage {pid!r}")
            edge = {"edge_id": eid, "kind": "EXTRACTED", "s_mention": ends["subject"], "p_label": p["relation"], "o_mention": ends["object"], "passage_id": pid}
            row.update(kind="R2_ADD", fact={"s_mention": ends["subject"], "rel": p["relation"], "o_mention": ends["object"]}, merge=None,
                       edits=[{"op": "ADD", "edge": edge}])
        else:
            ids = {}
            for f in ("keep", "drop"):
                hit = _find_node(p[f], nodes, None)
                if not isinstance(hit, dict):
                    raise AnalyzeError(f"{where}: {f} {p[f]!r} is {'not a node' if hit is None else 'the name of more than one node'} of the graph (give the node id)")
                ids[f] = hit["node_id"]
            if ids["keep"] == ids["drop"]:
                raise AnalyzeError(f"{where}: keep and drop are the same node")
            mids = sorted(m for m, nid in assigned.items() if nid == ids["drop"])
            row.update(kind="R1_MERGE", fact=None, merge={"keep_node_id": ids["keep"], "drop_node_id": ids["drop"], "mention_ids": mids},
                       edits=[{"op": "RELINK", "mention_id": m, "node_id": ids["keep"]} for m in mids])
        out.append(row)
    return out


def _js(doc) -> str:
    return json.dumps(doc, sort_keys=True, ensure_ascii=False, indent=1) + "\n"


def _jl(rows) -> str:
    return "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows)


def _readme(summary: dict) -> str:
    lines = ["# HopMend sample made by `hopmend analyze`", "",
             "This sample was made from files its author named (a graph, its passages, chains and optional proposals). It is not a research",
             "sample and its figures are not results of the paper. " + SCORER_NOTE, "",
             "The workbench never writes to the graph files it was made from. Applied repairs are kept in the operator directory and can be",
             "taken out with the History screen's export or `hopmend export-repairs`.", "",
             f"- builder: {summary['builder']}", f"- judged on: {summary['judgment_scope']}",
             f"- nodes {summary['nodes']}, relations {summary['edges']}, passages {summary['passages']}, chains {summary['chains']}, proposals {summary['proposals']}",
             "", "How the graph files were read (counts; zero means nothing was changed):"]
    lines += [f"- {k}: {v}" for k, v in sorted(summary["notes"].items())]
    return "\n".join(lines) + "\n"


def build(graph: str | Path, builder: str, passages: str | Path, chains: str | Path, out: str | Path,
          proposals: str | Path | None = None, scope: str = "full") -> dict:
    """Write the sample directory `out` (which must not exist) and return a summary. Raises AnalyzeError; on any error nothing stays."""
    graph, out = Path(graph), Path(out)
    if scope not in ("full", "chain-passages"):
        raise AnalyzeError("--scope must be full or chain-passages")
    if out.exists() or out.is_symlink():
        raise AnalyzeError(f"the output directory {str(out)!r} already exists; give a new path")
    if not out.parent.is_dir():
        raise AnalyzeError(f"the parent of the output directory {str(out)!r} does not exist")
    psg = read_passages(Path(passages))
    gold = read_chains(Path(chains), psg)
    try:
        g = DG.load_graph(builder, graph, Path(passages))
    except DG.DiagnoseError as e:
        raise AnalyzeError(str(e))
    notes: Counter = Counter({k: 0 for k in (
        "self_loops_left_out", "relation_passage_refs_not_in_passages_file", "relations_left_out_no_kept_passage", "relations_without_a_name",
        "node_passage_pairs_added_from_relations", "node_passage_refs_not_in_passages_file", "nodes_left_out_no_kept_passage",
        "node_passage_pairs_without_relation", "nodes_shown_by_id_name_not_unique", "hop_passages_with_nothing_in_the_graph")})
    keep = None
    if scope == "chain-passages":
        keep = {p for c in gold for h in c["hops"] for p in h["passages"]}
        if proposals:   # only the passage ids are needed here; the full check of the file follows below
            keep |= {p["evidence"]["passage"] for p in _items(Path(proposals), "proposals", "proposals")
                     if isinstance(p, dict) and isinstance(p.get("evidence"), dict) and isinstance(p["evidence"].get("passage"), str)}
    nodes, edges, facts = graph_view(g, psg, keep, notes)
    used = {p for n in nodes for p in n["passage_ids"]}
    warnings = []
    for c in gold:
        for h in c["hops"]:
            for p in h["passages"]:
                if p not in used:
                    notes["hop_passages_with_nothing_in_the_graph"] += 1
                    warnings.append(f"chain {c['qid']!r}, hop {h['id'][1:]}: the graph holds no relation from passage {p!r}; the hop is judged with nothing there")
    shown = sorted(psg) if keep is None else sorted(set(psg) & keep)
    inputs = [{"path": "graph", "sha256": DG._input_hash(builder, graph)}, {"path": "passages", "sha256": C.sha256_hex(Path(passages).read_bytes())},
              {"path": "chains", "sha256": C.sha256_hex(Path(chains).read_bytes())}]
    if proposals:
        inputs.append({"path": "proposals", "sha256": C.sha256_hex(Path(proposals).read_bytes())})
    sgh = C.source_graph_hash(inputs)
    adapter = ADAPTER % builder + ("" if keep is None else "+chain-passages")
    run_id = C.compute_run_id(sgh, adapter, 0, TOOL)
    view = {"schema": C.SCHEMA_GRAPH, "run_id": run_id, "nodes": nodes, "edges": edges,
            "passages": [{"passage_id": p, "title": psg[p][0], "text": psg[p][1]} for p in shown]}
    try:
        state = state_from_graph(view)
    except AdapterError as e:
        raise AnalyzeError(f"the graph could not be turned into the workbench state: {e}")
    base_hash = state.state_hash()
    audit = AuditContext(view, state)                       # the scorer exactly as the workbench runs it on every later state
    rows = []
    for c in gold:
        res = audit.chain({"qid": c["qid"], "hops": c["hops"], "bridges": c["bridges"]})
        rows.append({"schema": C.SCHEMA_CHAIN, "run_id": run_id, "qid": c["qid"], "question": c["question"], "split": SPLIT, "status": "ok",
                     "excluded_reason": None, "connected": bool(res["connected"]), "need": res["need"], "primary": res["primary"],
                     "hops": [{"hop_id": h["id"], "a": h["a"], "b": h["b"], "a_status": h["a_status"], "b_status": h["b_status"],
                               "a_nodes": h["a_nodes"], "b_nodes": h["b_nodes"], "passage_ids": h["passages"], "fact": bool(h["fact"]),
                               "tags": h["tags"]} for h in res["hops"]],
                     "bridges": [{k: b[k] for k in ("left", "right", "entity", "state")} for b in res["bridges"]],
                     "reach": res["reach"], "reach_basis": "computed"})
    generators, props = [], []
    if proposals:
        gen = {"name": GENERATOR_NAME, "version": "1", "method": GENERATOR_NAME, "input_sha256": inputs[-1]["sha256"], "params_sha256": "0" * 64}
        gen["generator_id"] = C.generator_id(gen)
        generators = [gen]
        props = read_proposals(Path(proposals), psg, gold, nodes, state, run_id, base_hash, gen)
    names = {n["node_id"]: n["name"] for n in nodes}
    mapping = {"schema": C.SCHEMA_MAPPING, "run_id": run_id,
               "nodes": [{"source_id": n["node_id"], "view_id": n["node_id"], "state_node_id": n["node_id"]} for n in nodes],
               "edges": [{"source_fact_id": json.dumps(facts[e["edge_id"]], ensure_ascii=False), "view_edge_id": e["edge_id"], "passage_id": p,
                          "state_edge_id": s} for e in edges for p, s in state_edge_ids(view, e, names).items()]}
    summary_doc = {"schema": C.SCHEMA_SUMMARY, "run_id": run_id, "summary_revision": 1, "metrics": []}   # no research figure belongs to a user's sample
    texts = {"graph-view.json": _js(view), "chains.jsonl": _jl(rows), "proposals.jsonl": _jl(props), "mapping.json": _js(mapping),
             "research-summary.json": _js(summary_doc)}
    counts = {"graph-view.json": len(nodes) + len(edges) + len(shown), "chains.jsonl": len(rows), "proposals.jsonl": len(props),
              "mapping.json": len(mapping["nodes"]) + len(mapping["edges"]), "research-summary.json": 0}
    scope_value = "full-graph" if keep is None else "exported-subgraph"
    manifest = {"schema": C.SCHEMA_MANIFEST, "run_id": run_id, "source_graph_hash": sgh, "adapter_version": adapter, "base_state_hash": base_hash,
                "sample": True, "synthetic": False, "source": SOURCE, "judgment_scope": scope_value, "generators": generators,
                "provenance": {"inputs": inputs, "dev_qids_sha256": None, "tool_commit": TOOL, "selection_seed": 0},
                "files": {n: {"unit": C.CONTRACT_FILES[n][0], "count": counts[n], "sha256": C.sha256_hex(t.encode("utf-8"))} for n, t in texts.items()}}
    broken = [r for r in rows if not r["connected"]]
    summary = {"out": str(out), "run_id": run_id, "builder": builder, "judgment_scope": scope_value, "nodes": len(nodes), "edges": len(edges),
               "passages": len(shown), "chains": len(rows), "connected": len(rows) - len(broken), "broken": len(broken),
               "causes": dict(sorted(Counter(t for r in broken for t in r["need"]).items())), "proposals": len(props),
               "notes": dict(notes), "warnings": warnings}
    tmp = out.with_name(f".{out.name}.tmp-{uuid.uuid4().hex[:12]}")
    try:
        tmp.mkdir()
        for fname, text in texts.items():
            (tmp / fname).write_text(text, encoding="utf-8")
        (tmp / "manifest.json").write_text(_js(manifest), encoding="utf-8")
        (tmp / "README.md").write_text(_readme(summary), encoding="utf-8")
        try:
            C.load_sample(tmp)                                  # the finished copy must pass the loader the server uses
        except C.ContractError as e:
            hint = " (a large graph may need --scope chain-passages)" if e.code == "TOO_LARGE" else ""
            raise AnalyzeError(f"the sample did not pass the workbench's own check: {e}{hint}")
        os.rename(tmp, out)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="hopmend analyze", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--graph", required=True, help="a LightRAG working directory, or a jsonl with one row per passage")
    ap.add_argument("--builder", required=True, choices=list(DG.BUILDERS))
    ap.add_argument("--passages", required=True, help="jsonl: passage_id, text, optional title")
    ap.add_argument("--chains", required=True, help="the chains to judge (JSON or jsonl, format above)")
    ap.add_argument("--proposals", help="optional repairs to try (JSON, format above); this tool proposes none itself")
    ap.add_argument("--scope", default="full", choices=["full", "chain-passages"])
    ap.add_argument("--out", required=True, help="the sample directory to write; it must not exist")
    a = ap.parse_args(argv)
    try:
        s = build(a.graph, a.builder, a.passages, a.chains, a.out, a.proposals, a.scope)
    except AnalyzeError as e:
        print(f"hopmend analyze: error: {e}", file=sys.stderr)
        return 2
    for w in s["warnings"]:
        print(f"warning: {w}", file=sys.stderr)
    print(f"wrote {s['out']}: {s['chains']} chains ({s['connected']} connected, {s['broken']} broken), {s['proposals']} proposals, "
          f"{s['nodes']} nodes, {s['edges']} relations; judged on {s['judgment_scope']}")
    if s["causes"]:
        print("causes of the broken chains (unverified on this data): " + ", ".join(f"{CAUSE_NAMES.get(k, k)} {v}" for k, v in s["causes"].items()))
    changed = {k: v for k, v in s["notes"].items() if v}
    if changed:
        print("how the graph files were read: " + ", ".join(f"{k} {v}" for k, v in sorted(changed.items())))
    print(SCORER_NOTE)
    print(f"open it with: hopmend --sample {s['out']} --operator-out <new directory>")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
