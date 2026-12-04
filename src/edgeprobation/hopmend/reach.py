"""FR-03 reach by navigation mode, and reader (iii) the workflow query. $0, no LLM.

Built on the auditor's hop rows (audit.py), so every mode uses the same entity-to-node alignment.
Modes, from strict to lenient (PRD §2, the graph form of the wiki LINK / BACKLINK / SUMMARY / SEARCH modes):
  FORWARD    every hop has a directed edge (extraction direction) from an aligned A node to an aligned B node,
             and every bridge reuses a node
  BOTH       direction ignored: the auditor's connectivity (two-step paths for MuSiQue as in addendum 8)
  PASSAGE    no edge needed inside a hop: A and B are both aligned in the hop passage (a reader can go
             A -> passage -> B), and every bridge reuses a node across the two passages
  SEARCH     no edge and no shared node needed: every hop endpoint has an aligned node somewhere in the graph,
             so a reader that learns the next name from the text can find it by name
Reader (iii) the workflow query follows the gold path deterministically; its success is BOTH (addendum 8).
"""
from __future__ import annotations

MODES = ("FORWARD", "BOTH", "PASSAGE", "SEARCH")


def _bridges_ok(row: dict, key_left: str, key_right: str) -> bool:
    hops = {h["id"]: h for h in row["hops"]}
    for b in row["bridges"]:
        L, R = hops.get(b["left"]), hops.get(b["right"])
        if not L or not R or not (set(L.get(key_left) or ()) & set(R.get(key_right) or ())):
            return False
    return True


def forward_hop(graph, h: dict) -> tuple[bool, set, set]:
    if h["a_status"] != "ALIGNED" or h["b_status"] != "ALIGNED":
        return False, set(), set()
    sa, sb = set(h["a_nodes"]), set(h["b_nodes"])
    used_a, used_b = set(), set()
    for a in sa:
        hit = graph.out_neighbors(a) & sb
        if hit:
            used_a.add(a)
            used_b |= hit
    return bool(used_a), used_a, used_b


def chain_reach(graph, row: dict, global_aligned: dict | None = None) -> dict:
    if row["status"] != "ok" or not row["hops"]:
        return {m: None for m in MODES}
    hops = row["hops"]
    fwd = []
    for h in hops:
        ok, ua, ub = forward_hop(graph, h)
        h["fwd_a"], h["fwd_b"] = sorted(ua), sorted(ub)
        fwd.append(ok)
    out = {"FORWARD": all(fwd) and _bridges_ok(row, "fwd_b", "fwd_a"),
           "BOTH": bool(row["connected"]),
           "PASSAGE": all(h["a_status"] == "ALIGNED" and h["b_status"] == "ALIGNED" for h in hops)
                      and _bridges_ok(row, "b_nodes", "a_nodes")}
    if global_aligned is None:
        out["SEARCH"] = None
    else:
        out["SEARCH"] = all(global_aligned.get(name) for h in hops for name in (h["a"], h["b"]))
    return out


def summarize(results: list[dict]) -> dict:
    defined = [r for r in results if r["FORWARD"] is not None]
    return {"chains": len(results), "defined": len(defined),
            "reach": {m: sum(1 for r in defined if r[m]) for m in MODES if all(r[m] is not None for r in defined)},
            "workflow_query_success": sum(1 for r in defined if r["BOTH"])}


def global_name_keys(auditor) -> set[str]:
    """The folded names and forms of every node in the graph (the key set of global_alignment)."""
    keys = set()
    for nid in auditor.g.nodes:
        keys |= auditor.node_names(nid)
    return keys


def global_alignment(auditor, names: set[str], keys: set[str] | None = None) -> dict[str, bool]:
    """Whether some node anywhere in the graph names the entity (folded equality with a node name or form).
    `keys`: global_name_keys(auditor), when the caller already has it."""
    from edgeprobation.hopmend.audit import fold
    if keys is None:
        keys = global_name_keys(auditor)
    return {n: fold(n) in keys for n in names}
