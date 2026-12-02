"""The applied repairs of one operator directory as one JSON document, to take back to your own pipeline. $0, read-only.

    hopmend export-repairs --sample <sample dir> --operator-out <operator dir> [--out <new file.json>]
    GET /api/hopmend/export                                  (the History screen's "Export applied repairs" button)

The workbench never writes to the graph files a sample was made from: an approved repair lives only in the operator directory. This
document is the way out. It lists every applied repair, in the order of application, with what a pipeline needs to make the same
change in its own graph: for an added relation the subject, relation name, object and the passage with its evidence text; for a
merge the node kept, the node dropped and the mentions moved. A repair that was reverted stays in the list and is flagged
(`in_effect` false), so that a change already copied elsewhere can be taken out again.

Node ids: `*_node_id` is the id on the screens; `*_source_node_id` is the id in the graph files the sample was made from, through the
sample's mapping file (for a sample made by `hopmend analyze` it is the node id of your graph). Nothing here is recomputed from the
graph: the records come from the stored events and the sample's own proposal rows.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from ..loop.state import mention_id

FORMAT = "hopmend-applied-repairs"
VERSION = 1
KIND_NAME = {"R2_ADD": "add_relation", "R1_MERGE": "merge_nodes"}
NOTE = ("HopMend never writes to your graph files. This file lists the repairs approved in the workbench, so that you can apply them in your "
        "own pipeline. A record with in_effect false was reverted afterwards.")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build(svc, exported_at: str | None = None) -> dict:
    """The export document of a RepairService, from one snapshot of its events."""
    with svc.lock:
        events, entries = [dict(e) for e in svc.events], [dict(e) for e in svc.entries]
        current = svc.state_hash()
    sample = svc.sample
    source_of = {n["view_id"]: n["source_id"] for n in sample.mapping["nodes"]}
    base_assign = svc.initial.current_assignments()
    surface = svc._mention_info()

    def node(nid):
        return {"node_id": nid, "source_node_id": source_of.get(nid)}

    records = []
    for ev, en in zip(events, entries):
        if en["kind"] != "COMMIT":
            continue
        reverts = [(e2, n2) for e2, n2 in zip(events, entries) if n2["kind"] == "REVERT" and n2["reverts_event_id"] == ev["event_id"]]
        undone = sorted({i for _, n2 in reverts for i in n2["edit_ids"]})
        full = bool(en["edit_ids"]) and set(en["edit_ids"]) <= set(undone)
        p = svc.props.get(en["proposal_id"])
        rec = {"event_id": ev["event_id"], "at": en["at"], "actor": en["actor"], "proposal_id": en["proposal_id"],
               "generator_id": en["generator_id"], "kind": KIND_NAME.get(p["kind"]) if p else None,
               "in_effect": not undone, "reverted": full, "partly_reverted": bool(undone) and not full,
               "revert_event_ids": [e2["event_id"] for e2, _ in reverts], "reverted_edit_ids": undone, "edit_ids": list(en["edit_ids"]),
               "state_hash_before": en["state_hash_before"], "state_hash_after": en["state_hash_after"], "preview_hash": en["preview_hash"],
               "targets": [{"chain": t["qid"], "hop_id": t["hop_id"]} for t in p["targets"]] if p else [],
               "evidence": [dict(x) for x in p["evidence"]] if p else [], "relation": None, "merge": None}
        if p and p["kind"] == "R2_ADD":
            edge = next(e["edge"] for e in p["edits"] if e["op"] == "ADD")
            pid = edge["passage_id"]
            s, o = base_assign.get(mention_id(pid, edge["s_mention"])), base_assign.get(mention_id(pid, edge["o_mention"]))
            rec["relation"] = {"subject": edge["s_mention"], "relation": edge["p_label"], "object": edge["o_mention"], "passage_id": pid,
                               "subject_node_id": s, "subject_source_node_id": source_of.get(s),
                               "object_node_id": o, "object_source_node_id": source_of.get(o)}
        elif p and p["kind"] == "R1_MERGE":
            m = p["merge"]
            moved = []
            for e in p["edits"]:
                where = surface.get(e["mention_id"], (None, None))
                moved.append({"mention_id": e["mention_id"], "passage_id": where[0], "surface": where[1]})
            rec["merge"] = {"keep": node(m["keep_node_id"]), "drop": node(m["drop_node_id"]), "mentions": moved}
        records.append(rec)
    return {"format": FORMAT, "version": VERSION, "note": NOTE, "exported_at": exported_at or _now(),
            "sample": {"run_id": sample.run_id, "source": sample.manifest["source"], "base_state_hash": sample.manifest["base_state_hash"]},
            "current_state_hash": current,
            "count": {"applied": len(records), "in_effect": sum(r["in_effect"] for r in records),
                      "reverted": sum(r["reverted"] for r in records), "partly_reverted": sum(r["partly_reverted"] for r in records)},
            "repairs": records}


def main(argv=None) -> int:
    from . import contracts as C
    from .repair_service import RepairService, ServiceError
    ap = argparse.ArgumentParser(prog="hopmend export-repairs", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sample", required=True, help="the sample directory the repairs were applied to")
    ap.add_argument("--operator-out", required=True, help="the operator directory that holds the applied events")
    ap.add_argument("--out", help="a new file for the JSON (default: print it)")
    a = ap.parse_args(argv)
    if not Path(a.operator_out).is_dir():
        print("hopmend export-repairs: error: the operator directory does not exist", file=sys.stderr)
        return 2
    if a.out and Path(a.out).exists():
        print("hopmend export-repairs: error: the output file already exists; give a new path", file=sys.stderr)
        return 2
    try:
        doc = build(RepairService(C.load_sample(a.sample), a.operator_out))
    except C.ContractError as e:
        print(f"hopmend export-repairs: error: {e}", file=sys.stderr)
        return 2
    except ServiceError as e:
        print(f"hopmend export-repairs: error: the operator directory could not be read ({e.code})", file=sys.stderr)
        return 2
    text = json.dumps(doc, ensure_ascii=False, indent=1) + "\n"
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
        print(f"wrote {a.out}: {doc['count']['applied']} applied repairs, {doc['count']['in_effect']} in effect")
    else:
        sys.stdout.write(text)
    return 0
