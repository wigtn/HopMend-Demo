"""FR-01 acceptance: load the judgment A and B graphs and check their counts against the frozen-input manifest.

PRD r5 §3 FR-01 acceptance: node, edge and passage counts of each format agree with the source manifest.
Expected values come from the frozen-input manifest (recounted from the data, with hashes) and the run manifests it
carries; for the loop state they come from that state's own manifests. The manifest also names the data root and the
folder of the row-format graph files, so no study folder name is written here.

usage::

    PYTHONPATH=src python -m edgeprobation.hopmend.acceptance <data root> --manifest <frozen manifest.json> \
        [--loop-state <loop state directory>] [--out acceptance.json]

Prints one JSON object. ``valid`` is true only when every check passes and every load finished; a check whose
expected value is missing cannot pass. Exit code 0 when valid, 1 otherwise. No network, no paid calls.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import re
import resource
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable

from .graph import (
    GraphLoadError,
    _jsonl,
    hippo_normalize,
    hippo_normalize_relation,
    load_hippo,
    load_lightrag,
    load_loop,
    repo_relative,
)

HIPPO_BASE = "h2-base.jsonl"
HIPPO_VARIANTS = ("h2-c1", "h2-c2", "h2-d1", "h2-d3")


class Checks:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def add(self, cid: str, observed: Any, expected: Any, source: str, note: str | None = None) -> bool:
        ok = expected is not None and observed == expected
        item: dict[str, Any] = {"id": cid, "observed": observed, "expected": expected, "source": source, "ok": ok}
        if expected is None:
            item["note"] = "expected value not found in the source; the check cannot pass"
        elif note:
            item["note"] = note
        self.items.append(item)
        return ok

    def fail(self, cid: str, reason: str) -> None:
        self.items.append({"id": cid, "observed": None, "expected": None, "source": reason, "ok": False})

    def failures(self) -> list[dict[str, Any]]:
        return [{"id": i["id"], "observed": i["observed"], "expected": i["expected"]} for i in self.items if not i["ok"]]


def _get(d: Any, *keys: Any) -> Any:
    for k in keys:
        if isinstance(d, dict):
            d = d.get(k)
        elif isinstance(d, list) and isinstance(k, int) and -len(d) <= k < len(d):
            d = d[k]
        else:
            return None
    return d


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _peak_rss_mib() -> float:
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(r / (1 << 20) if sys.platform == "darwin" else r / (1 << 10), 1)


def _timed(fn: Callable[[], Any]) -> tuple[Any, dict[str, Any]]:
    gc.collect()
    t0 = time.perf_counter()
    out = fn()
    return out, {"seconds": round(time.perf_counter() - t0, 2), "process_peak_rss_mib_after": _peak_rss_mib()}


def _manifest_files(man: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Every file entry with a sha256 in the frozen manifest, by repo-relative path."""
    out: dict[str, dict[str, Any]] = {}
    for sec in ("judgment_a", "judgment_b"):
        for f in _get(man, sec, "files") or []:
            out[f["path"]] = f
    for f in man.get("other_files") or []:
        out[f["path"]] = f
    for f in _get(man, "judgment_a", "run_manifests") or []:
        out[f["path"]] = f
    for g in _get(man, "judgment_a", "graphs") or []:
        m = g.get("manifest") or {}
        if m.get("path"):
            out[m["path"]] = m
    return out


def _data_base(root: Path, man: dict[str, Any]) -> str:
    """The data root as the manifest's file entries spell it (the given root when the manifest does not say)."""
    return man.get("data_root") or root.as_posix()


def _row_graph_dir(root: Path, man: dict[str, Any]) -> Path:
    """Folder of the row-format graph files, taken from the manifest entry of the base graph."""
    base = _data_base(root, man) + "/"
    for g in _get(man, "judgment_a", "graphs") or []:
        path = g.get("graph") or ""
        if path.startswith(base) and path.endswith("/" + HIPPO_BASE):
            return root / Path(path[len(base):]).parent
    raise ValueError(f"the manifest names no {HIPPO_BASE} graph under its data root")


def _check_hashes(checks: Checks, prefix: str, root: Path, man: dict[str, Any], files: list[Path]) -> None:
    entries = _manifest_files(man)
    base = _data_base(root, man)
    for f in files:
        key = f"{base}/{f.relative_to(root).as_posix()}"
        exp = (entries.get(key) or {}).get("sha256")
        obs = _sha256(f) if f.is_file() else "missing"
        checks.add(f"{prefix}.sha256.{f.relative_to(root).as_posix()}", obs, exp, f"frozen manifest file entry {key}")


# ---------- judgment A ----------
def _hipporag_text_processing(text: Any) -> str:
    """HippoRAG d5c8329 ``src/hipporag/utils/misc_utils.py`` ``text_processing`` for one string."""
    return re.sub("[^A-Za-z0-9 ]", " ", str(text).lower()).strip()


def _collapse(text: str) -> str:
    return " ".join(text.split())


NORMALIZATION_HYPOTHESES: dict[str, tuple[Callable[[Any], str], Callable[[Any], str]]] = {
    "hipporag_text_processing_on_all_three": (_hipporag_text_processing, _hipporag_text_processing),
    "text_processing_on_endpoints_relation_raw": (_hipporag_text_processing, lambda r: str(r)),
    "text_processing_and_whitespace_collapse_on_endpoints_relation_raw":
        (lambda t: _collapse(_hipporag_text_processing(t)), lambda r: str(r)),
    "team_rule_hippo_normalize_endpoints_relation_strip": (hippo_normalize, hippo_normalize_relation),
}


def _normalization_check(openie: Path, h2: Path) -> dict[str, Any]:
    """Rebuild every h2 passage from the official OpenIE file under each hypothesis (normalize, drop self-loops,
    drop duplicates within the passage, keep order) and count passages reproduced exactly."""
    target = {r["passage_id"]: r["triples"] for _, r in _jsonl(h2)}
    official = [(r["passage_id"], r.get("triples") or []) for _, r in _jsonl(openie)]
    out: dict[str, Any] = {}
    for name, (fe, fr) in NORMALIZATION_HYPOTHESES.items():
        exact = dups = loops = 0
        loop_endpoints: set[str] = set()
        for p, triples in official:
            seen: set[tuple[str, str, str]] = set()
            rebuilt: list[list[str]] = []
            for t in triples:
                if len(t) != 3:
                    continue
                k = (fe(t[0]), fr(t[1]), fe(t[2]))
                if k[0] == k[2]:
                    loops += 1
                    loop_endpoints.add(k[0])
                    continue
                if k in seen:
                    dups += 1
                    continue
                seen.add(k)
                rebuilt.append([k[0], k[1], k[2]])
            if rebuilt == target.get(p):
                exact += 1
        out[name] = {"passages_reproduced_exactly": exact, "passages": len(official),
                     "self_loops_dropped": loops, "duplicates_dropped": dups,
                     "_self_loop_endpoints": loop_endpoints}
    return out


def judgment_a(root: Path, man: dict[str, Any], checks: Checks) -> dict[str, Any]:
    a = man.get("judgment_a") or {}
    mus = root / "musique"
    rows = _row_graph_dir(root, man)
    h2 = rows / HIPPO_BASE
    openie = mus / "hippo-official" / "openie.jsonl"
    passages = mus / "passages.jsonl"
    run_dir = "h2oai-all-a"
    run_path = rows / run_dir / "manifest.json"
    base = _data_base(root, man)
    h2_entry = next((g for g in a.get("graphs") or [] if g.get("graph", "").endswith("/h2-base.jsonl")), {})
    run_entry = next((r for r in a.get("run_manifests") or []
                      if r.get("path") == f"{base}/{run_path.relative_to(root).as_posix()}"), {})
    run = run_entry.get("content") or {}
    src_h2 = "frozen manifest judgment_a.graphs[h2-base]"
    src_run = f"frozen manifest judgment_a.run_manifests[{run_dir}] (HippoRAG d5c8329 graph info)"
    src_rec = "frozen manifest judgment_a.recount"

    _check_hashes(checks, "A", root, man, [h2, openie, passages, rows / (HIPPO_BASE + ".manifest.json"), run_path])
    g, load = _timed(lambda: load_hippo(h2, openie, passages))
    c = g.counts()
    m = g.meta
    off = m["official_openie"]
    pc = m["passages_check"]

    checks.add("A.passages", c["passages"], _get(a, "recount", "passages"), src_rec)
    checks.add("A.passage_ids_not_in_passages_jsonl", pc["h2_passages_not_in_passages_jsonl"], 0, "musique/passages.jsonl")
    checks.add("A.passages_jsonl_ids_not_in_graph", pc["passages_jsonl_not_in_h2"], 0, "musique/passages.jsonl")
    checks.add("A.passages_with_triples", c["passages_with_nodes"], _get(h2_entry, "recount", "passages_with_triples"), src_h2)
    checks.add("A.triple_rows", m["counts"]["triple_rows"], _get(h2_entry, "manifest", "content", "triples"),
               "h2-base.jsonl.manifest.json (in the frozen manifest)")
    checks.add("A.edge_passage_rows_equal_triple_rows", c["edge_passage_rows"], m["counts"]["triple_rows"],
               "every h2 row is one passage of one fact")
    checks.add("A.self_loops", m["counts"]["self_loops"], _get(h2_entry, "recount", "self_loops"), src_h2)
    checks.add("A.duplicate_rows_within_passage", m["counts"]["duplicate_rows_within_passage"],
               _get(h2_entry, "recount", "duplicate_triples_within_passage"), src_h2)
    checks.add("A.unique_facts_vs_graph_facts", c["edges"], run.get("graph_facts"), src_run)
    checks.add("A.unique_facts_vs_num_extracted_triples", c["edges"], _get(run, "graph", "num_extracted_triples"), src_run)
    checks.add("A.phrase_nodes", c["nodes"], _get(run, "graph", "num_phrase_nodes"), src_run)
    checks.add("A.passage_nodes", c["passages"], _get(run, "graph", "num_passage_nodes"), src_run)
    checks.add("A.node_passage_pairs", c["node_passage_pairs"], _get(run, "graph", "num_triples_with_passage_node"),
               src_run, "HippoRAG passage-entity edges: one per distinct endpoint of a passage's triples")
    total, with_p = _get(run, "graph", "num_total_triples"), _get(run, "graph", "num_triples_with_passage_node")
    checks.add("A.undirected_fact_node_pairs", c["undirected_node_pairs"],
               total - with_p if isinstance(total, int) and isinstance(with_p, int) else None,
               src_run + ": num_total_triples - num_triples_with_passage_node",
               "num_total_triples counts each unordered fact node pair once plus the passage-entity edges")
    checks.add("A.official.docs", off["docs"], _get(a, "recount", "openie_docs"), src_rec)
    checks.add("A.official.triples", off["triples"], _get(a, "recount", "openie_triples"), src_rec)
    checks.add("A.official.passages_not_in_graph", off["passages_not_in_h2"], 0, "official OpenIE vs h2-base")
    checks.add("A.official.graph_passages_not_in_official", off["h2_passages_not_in_official"], 0, "official OpenIE vs h2-base")
    checks.add("A.official.triples_matching_a_fact", off["triples_matching_a_fact_of_the_passage"],
               off["triples"] - off["triples_self_loop_after_normalization"],
               "official triples minus those that become self-loops")
    checks.add("A.official.node_passage_pairs_with_original_surface", off["node_passage_pairs_with_original_surface"],
               off["node_passage_pairs"], "every node of a passage has an original surface in that passage")

    norm = _normalization_check(openie, h2)
    team = norm["team_rule_hippo_normalize_endpoints_relation_strip"]
    checks.add("A.normalization.passages_reproduced_exactly", team["passages_reproduced_exactly"], c["passages"],
               "rebuild of h2-base from the official OpenIE file with hippo_normalize")
    checks.add("A.normalization.duplicates_dropped", team["duplicates_dropped"],
               _get(h2_entry, "manifest", "content", "duplicates_dropped"), "h2-base.jsonl.manifest.json")
    checks.add("A.normalization.self_loops_dropped", team["self_loops_dropped"],
               _get(h2_entry, "manifest", "content", "self_loops_dropped"), "h2-base.jsonl.manifest.json")
    problems = g.validate()
    checks.add("A.validate", problems, [], "Graph.validate()")

    # explanations (not checks): how the HippoRAG counts relate to the h2 rows
    per_fact = Counter(len(e.passages) for e in g.edges)
    tp_facts = {(_hipporag_text_processing(e.s[2:]), _hipporag_text_processing(e.rel), _hipporag_text_processing(e.o[2:]))
                for e in g.edges}
    nodes_json = rows / "nodes.json"
    nodes_json_info: dict[str, Any] = {"present": nodes_json.is_file()}
    if nodes_json.is_file():
        nj = set(json.loads(nodes_json.read_text(encoding="utf-8")))
        extra_nodes = sorted(nj - set(g.nodes))
        nodes_json_info.update({
            "path": repo_relative(nodes_json), "entries": len(nj), "not_graph_nodes": extra_nodes,
            "graph_nodes_not_in_nodes_json": len(set(g.nodes) - nj),
            "not_graph_nodes_are_self_loop_endpoints": all(x[2:] in team["_self_loop_endpoints"] for x in extra_nodes),
        })
    for v in norm.values():
        v.pop("_self_loop_endpoints", None)
    explanations = {
        "triple_rows_vs_graph_facts": {
            "triple_rows": m["counts"]["triple_rows"], "graph_facts": c["edges"],
            "difference": m["counts"]["triple_rows"] - c["edges"],
            "facts_in_2_or_more_passages": sum(v for k, v in per_fact.items() if k >= 2),
            "extra_rows_from_those_facts": sum((k - 1) * v for k, v in per_fact.items() if k >= 2),
            "why": "HippoRAG d5c8329 flatten_facts keeps set((s, rel, o)) over all passages; the h2 file keeps one "
                   "row per passage, so a fact extracted from n passages is n rows and one graph fact",
            "unique_facts_after_hipporag_text_processing_on_h2_strings": len(tp_facts),
        },
        "official_triples_vs_triple_rows": {
            "official_triples": off["triples"], "triple_rows": m["counts"]["triple_rows"],
            "self_loops_dropped": team["self_loops_dropped"], "duplicates_dropped": team["duplicates_dropped"],
            "why": "the team rule normalizes endpoints, then drops self-loops and repeated triples within a passage",
        },
        "num_total_triples": {
            "value": total, "undirected_fact_node_pairs": c["undirected_node_pairs"],
            "passage_entity_edges": c["node_passage_pairs"],
            "directed_fact_node_pairs": len({(e.s, e.o) for e in g.edges}),
        },
        "nodes_json": nodes_json_info,
        "normalization_hypotheses": norm,
        "ner_entities_outside_triples": {
            "ner_entities": off["ner_entities"],
            "on_a_node_of_the_passage": off["ner_entities_on_a_node_of_the_passage"],
            "without_node_in_passage": off["ner_entities_without_node_in_passage"],
            "where": "Graph.passage_extra_mentions (original surfaces)",
        },
    }

    variants: dict[str, Any] = {}
    for name in HIPPO_VARIANTS:
        path = rows / f"{name}.jsonl"
        entry = next((x for x in a.get("graphs") or [] if x.get("graph", "").endswith(f"/{name}.jsonl")), {})
        _check_hashes(checks, "A", root, man, [path])
        try:
            vg, vload = _timed(lambda: load_hippo(path))
        except (GraphLoadError, OSError) as exc:
            checks.fail(f"A.variant.{name}.load", f"{type(exc).__name__}: {exc}")
            continue
        vc = vg.meta["counts"]
        src = f"frozen manifest judgment_a.graphs[{name}].recount"
        checks.add(f"A.variant.{name}.passages", vc["passages"], _get(entry, "recount", "passages"), src)
        checks.add(f"A.variant.{name}.passages_with_triples", vc["passages_with_triples"],
                   _get(entry, "recount", "passages_with_triples"), src)
        checks.add(f"A.variant.{name}.triple_rows", vc["triple_rows"], _get(entry, "recount", "triples"), src)
        checks.add(f"A.variant.{name}.validate", vg.validate(), [], "Graph.validate()")
        variants[name] = {"counts": vg.counts(), "endpoints_not_normalized": vc["endpoints_not_normalized"],
                          "warnings": vg.meta["warnings"], "load": vload}
        del vg
    out = {"load": load, "counts": c, "meta": m, "validate": problems, "explanations": explanations,
           "variants": variants}
    del g
    return out


# ---------- judgment B ----------
def judgment_b(root: Path, man: dict[str, Any], checks: Checks) -> dict[str, Any]:
    b = man.get("judgment_b") or {}
    lr = root / "2wiki" / "lightrag-official"
    passages = root / "2wiki" / "passages.jsonl"
    _check_hashes(checks, "B", root, man, [lr / "graph_chunk_entity_relation.graphml",
                                           lr / "kv_store_entity_chunks.json", lr / "kv_store_doc_status.json",
                                           passages])
    g, load = _timed(lambda: load_lightrag(lr, passages))
    c = g.counts()
    m = g.meta
    mc = m["counts"]
    rec = m["file_path_recovery"]
    fpm = b.get("file_path_mapping") or {}
    src_g = "frozen manifest judgment_b.graphml (disk recount)"
    src_f = "frozen manifest judgment_b.file_path_mapping"
    src_s = "frozen manifest judgment_b.stores"
    disk_note = ("PRD r5 §4 and the build README say 38,838 / 50,201; that is the unfinished last write "
                 "(build.log line 192877). Addendum 8 uses the graphml on disk")
    checks.add("B.edgedefault", m["edgedefault"], _get(b, "graphml", "edgedefault"), src_g)
    checks.add("B.nodes", c["nodes"], _get(b, "graphml", "nodes"), src_g, disk_note)
    checks.add("B.edges", c["edges"], _get(b, "graphml", "edges"), src_g, disk_note)
    checks.add("B.passages", c["passages"], _get(b, "recount", "passages"), "frozen manifest judgment_b.recount")
    checks.add("B.unknown_passage_ids_nodes", mc["unknown_passage_ids_nodes"],
               fpm.get("nodes_with_unknown_file_path_token"), src_f)
    checks.add("B.unknown_passage_ids_edges", mc["unknown_passage_ids_edges"],
               fpm.get("edges_with_unknown_or_truncated_token"), src_f)
    checks.add("B.passages_with_nodes", c["passages_with_nodes"],
               fpm.get("distinct_known_passage_ids_in_node_file_paths"), src_f,
               "after hub recovery; the manifest value counts the kept file_path tokens")
    checks.add("B.passages_with_nodes_vs_source_id_prefixes", c["passages_with_nodes"],
               fpm.get("source_id_passage_prefixes_distinct"), src_f)
    checks.add("B.passages_in_edge_file_paths", mc["passages_in_edge_file_paths"],
               fpm.get("distinct_known_passage_ids_in_edge_file_paths"), src_f)
    checks.add("B.truncated_edges", mc["truncated_edges"], 0, src_f + ": edges_all_file_path_tokens_known = edges")
    checks.add("B.entity_id_equals_graphml_id", mc["entity_id_mismatch"], 0, "graphml")
    trunc = fpm.get("truncated_nodes") or []
    checks.add("B.truncated_nodes", rec["truncated_nodes"], sorted(t["entity"] for t in trunc) if trunc else None, src_f)
    for t in trunc:
        name = t["entity"]
        checks.add(f"B.recovered_passages.{name}", _get(rec, "per_node", name, "recovered_passages"),
                   t.get("entity_chunks_count"), src_f + " entity_chunks_count")
        checks.add(f"B.recovered_node_passages.{name}", len(g.nodes[name].passages) if name in g.nodes else None,
                   t.get("entity_chunks_count"), src_f + " entity_chunks_count")
    checks.add("B.recovery.unrecovered", rec["unrecovered"], [], "kv_store_entity_chunks.json")
    checks.add("B.recovery.store_entries_after_graphml_snapshot", rec["recovered_after_graphml_snapshot"], [],
               "kv_store_entity_chunks update_time vs newest graphml created_at")
    checks.add("B.recovery.kept_tokens_not_in_store",
               sum(v.get("kept_not_in_store", 0) for v in rec["per_node"].values()), 0, "kv_store_entity_chunks.json")
    checks.add("B.store_entities_not_in_graphml_ignored", rec["store_entities_not_in_graphml"],
               _get(b, "stores", "entity_chunks_not_in_graphml"), src_s)
    ds = m.get("doc_status") or {}
    checks.add("B.doc_status.by_status", ds.get("by_status"), _get(b, "stores", "doc_status", "by_status"), src_s)
    checks.add("B.doc_status.processed_without_nodes", ds.get("processed_without_nodes"),
               _get(b, "stores", "processed_docs_absent_from_graph_file_paths"), src_s)
    checks.add("B.doc_status.with_nodes_not_processed", ds.get("with_nodes_not_processed"),
               _get(b, "stores", "graph_file_path_docs_not_processed"), src_s)
    problems = g.validate()
    checks.add("B.validate", problems, [], "Graph.validate()")
    meta = dict(m)
    meta["doc_status"] = {k: (v if k != "not_processed" else {"count": len(v), "see": "frozen manifest"})
                          for k, v in ds.items()}
    out = {"load": load, "counts": c, "meta": meta, "validate": problems,
           "explanations": {
               "edge_passage_endpoint_pairs_not_in_node_passages": {
                   "before_hub_recovery": mc["edge_passage_endpoint_pairs_not_in_node_passages_before_recovery"],
                   "after_hub_recovery": mc["edge_passage_endpoint_pairs_not_in_node_passages"],
                   "sample_after": m["edge_passage_endpoint_pairs_not_in_node_passages_sample"],
                   "why": "an edge's file_path passage should also be in both endpoint nodes' file_path; the hub "
                          "truncation caused almost all misses. Counted, not repaired",
               }}}
    del g
    return out


# ---------- loop (development data) ----------
def loop_state(state: Path, checks: Checks) -> dict[str, Any]:
    g, load = _timed(lambda: load_loop(state))
    c = g.counts()
    mc = g.meta["counts"]
    rm = json.loads((state / "round-manifest.json").read_text(encoding="utf-8")) \
        if (state / "round-manifest.json").is_file() else {}
    mm = json.loads((state / "manifest.json").read_text(encoding="utf-8")) \
        if (state / "manifest.json").is_file() else {}
    src_r = f"{repo_relative(state)}/round-manifest.json"
    src_m = f"{repo_relative(state)}/manifest.json"
    status_counts = rm.get("status_counts")
    checks.add("L.edge_rows", mc["edge_rows"], sum(status_counts.values()) if isinstance(status_counts, dict) else None,
               src_r + " status_counts")
    checks.add("L.extracted_rows", mc["extracted_rows"], _get(rm, "merge", "extracted_edges"), src_r)
    checks.add("L.inferred_rows", mc["inferred_rows"], rm.get("inferred_new") if rm.get("round") == 1 else None,
               src_r + " inferred_new (round 1 only)")
    checks.add("L.passages", c["passages"], _get(mm, "cost", "paragraphs"), src_m + " cost.paragraphs")
    checks.add("L.failed_passages", g.meta["failed_passages"], rm.get("failures"), src_r + " failures")
    checks.add("L.nodes", c["nodes"], mc["assigned_node_ids"], "distinct node ids of the current assignments")
    checks.add("L.node_rows", c["nodes"], mc["node_rows"], "nodes.jsonl rows")
    problems = g.validate()
    checks.add("L.validate", problems, [], "Graph.validate()")
    out = {"load": load, "counts": c, "meta": g.meta, "validate": problems,
           "explanations": {"edges": {
               "graph_edges": c["edges"],
               "from": f"{mc['extracted_rows']} extracted - {mc['literal_object_rows']} literal objects - "
                       f"{mc['rows_skipped_unassigned_endpoint']} unassigned endpoints + {mc['inferred_rows']} inferred",
               "kg_cause_audit_v2_edges": mc["extracted_rows"] - mc["literal_object_rows"],
               "why": "kg_cause_audit_v2.py kept extracted rows with an entity object even when the object mention "
                      "had no node; here such a row is not an edge between nodes",
           }}}
    del g
    return out


_PROFILE_CODE = r"""
import json, resource, sys, time
from edgeprobation.hopmend.graph import load_hippo, load_lightrag, load_loop
kind, args = sys.argv[1], sys.argv[2:]
div = 2 ** 20 if sys.platform == "darwin" else 2 ** 10
base = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
t = time.perf_counter()
g = {"hippo": load_hippo, "lightrag": load_lightrag, "loop": load_loop}[kind](*args)
g.neighbors("")
print(json.dumps({"seconds_with_index": round(time.perf_counter() - t, 2),
                  "interpreter_rss_mib": round(base / div, 1),
                  "peak_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / div, 1)}))
"""


def _profile(kind: str, args: list[Path]) -> dict[str, Any]:
    """Load one graph alone in a fresh interpreter and report its time and peak RSS (informational)."""
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(Path(__file__).resolve().parents[2]), env.get("PYTHONPATH", "")])
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        r = subprocess.run([sys.executable, "-c", _PROFILE_CODE, kind, *map(str, args)], capture_output=True,
                           text=True, env=env, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
    if r.returncode != 0:
        return {"error": r.stderr.strip()[-500:]}
    return json.loads(r.stdout)


def run(root: Path, manifest: Path, loop: Path | None = None) -> dict[str, Any]:
    man = json.loads(manifest.read_text(encoding="utf-8"))
    checks = Checks()
    report: dict[str, Any] = {
        "what": "FR-01 loader acceptance (PRD r5 §3): counts of each format vs the frozen-input manifest",
        "data_root": repo_relative(root),
        "manifest": {"path": repo_relative(manifest), "sha256": _sha256(manifest)},
        "code": {repo_relative(p): _sha256(p) for p in (Path(__file__).with_name("graph.py"), Path(__file__))},
    }
    for key, fn in (("judgment_a", lambda: judgment_a(root, man, checks)),
                    ("judgment_b", lambda: judgment_b(root, man, checks))):
        try:
            report[key] = fn()
        except (GraphLoadError, OSError, KeyError, ValueError) as exc:
            checks.fail(f"{key}.load", f"{type(exc).__name__}: {exc}")
            report[key] = {"error": f"{type(exc).__name__}: {exc}"}
        gc.collect()
    if loop is not None:
        try:
            report["loop"] = loop_state(loop, checks)
        except (GraphLoadError, OSError, KeyError, ValueError) as exc:
            checks.fail("loop.load", f"{type(exc).__name__}: {exc}")
            report["loop"] = {"error": f"{type(exc).__name__}: {exc}"}
    report["process_peak_rss_mib"] = _peak_rss_mib()
    mus, lr = root / "musique", root / "2wiki"
    try:
        hippo_profile = _profile("hippo", [_row_graph_dir(root, man) / HIPPO_BASE,
                                           mus / "hippo-official" / "openie.jsonl", mus / "passages.jsonl"])
    except ValueError as exc:
        hippo_profile = {"error": f"{type(exc).__name__}: {exc}"}
    report["load_profile"] = {
        "note": "each loader alone in a fresh interpreter, neighbour index included; informational, not a check. "
                "The load times inside judgment_a/b run in one process, so their RSS values are cumulative",
        "hippo_h2_base_with_official": hippo_profile,
        "lightrag": _profile("lightrag", [lr / "lightrag-official", lr / "passages.jsonl"]),
    }
    if loop is not None:
        report["load_profile"]["loop"] = _profile("loop", [loop])
    report["checks"] = checks.items
    report["failures"] = checks.failures()
    report["valid"] = not report["failures"] and bool(checks.items)
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("data_root", help="the frozen data root that the manifest describes")
    ap.add_argument("--manifest", required=True, help="the frozen-input manifest (JSON) with the expected counts and hashes")
    ap.add_argument("--loop-state", default=None, help="loop state directory (development data), optional")
    ap.add_argument("--out", default=None, help="also write the JSON here")
    args = ap.parse_args(argv)
    report = run(Path(args.data_root), Path(args.manifest), Path(args.loop_state) if args.loop_state else None)
    text = json.dumps(report, ensure_ascii=False, indent=1)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
